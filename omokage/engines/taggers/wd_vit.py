"""Native WD ViT v3 from the original ONNX initializers."""

import re
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from omokage.runtime.memory.placement import Placement
from omokage.runtime.memory.transfer import Transfers


def eager_attention(q: torch.Tensor, k: torch.Tensor, v: torch.Tensor) -> torch.Tensor:
    return ((q @ k.transpose(-1, -2)) * (q.size(-1) ** -0.5)).softmax(-1) @ v


class Block(nn.Module):
    def __init__(self, width: int, inner: int, attention: str) -> None:
        super().__init__()
        self.attention = eager_attention if attention == "eager" else F.scaled_dot_product_attention
        self.norm1 = nn.LayerNorm(width, eps=1e-6)
        self.norm2 = nn.LayerNorm(width, eps=1e-6)
        self.qkv = nn.Linear(width, width * 3)
        self.proj = nn.Linear(width, width)
        self.fc1 = nn.Linear(width, inner)
        self.fc2 = nn.Linear(inner, width)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        n, t, d = x.shape
        q, k, v = self.qkv(self.norm1(x)).reshape(n, t, 3, d // 64, 64).permute(2, 0, 3, 1, 4).unbind(0)
        attn = self.attention(q, k, v).transpose(1, 2).reshape(n, t, d)
        x = x + self.proj(attn)
        return x + self.fc2(F.gelu(self.fc1(self.norm2(x)), approximate="tanh"))


class Network(nn.Module):
    def __init__(self, state: dict[str, torch.Tensor], count: int, attention: str) -> None:
        super().__init__()
        width, _, patch, _ = state["patch.weight"].shape
        self.patch = nn.Conv2d(3, width, patch, patch)
        self.position = nn.Parameter(torch.empty_like(state["position"], device="meta"))
        self.blocks = nn.ModuleList(Block(width, state[f"blocks.{i}.fc1.bias"].numel(), attention) for i in range(count))
        self.norm = nn.LayerNorm(width, eps=1e-6)
        self.head = nn.Linear(width, state["head.bias"].numel())

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # Non-overlapping patch projection uses FP32 matmul, avoiding cuDNN's TF32 convolution.
        n, h, w, c = x.shape
        patch = self.patch.kernel_size[0]
        tiles = (x / 127.5 - 1).reshape(n, h // patch, patch, w // patch, patch, c)
        tiles = tiles.permute(0, 1, 3, 5, 2, 4).reshape(n, -1, c * patch * patch)
        x = F.linear(tiles, self.patch.weight.flatten(1), self.patch.bias) + self.position
        for block in self.blocks:
            x = block(x)
        return self.head(self.norm(x).mean(1)).sigmoid()


def read_network(path: Path, attention: str = "auto", mapped: bool = False) -> Network:
    from omokage.engines.taggers.onnx_weights import weights_and_nodes

    weights, nodes = weights_and_nodes(path)
    state = {}
    for name, tensor in weights.items():
        if name.startswith("core_model."):
            key = name.removeprefix("core_model.").replace("patch_embed.proj.", "patch.").replace("pos_embed", "position").replace(".attn.", ".").replace(".mlp.", ".")
            state[key] = torch.from_numpy(tensor if mapped or tensor.flags.aligned else tensor.copy())
    for node in nodes:
        match = re.search(r"/blocks\.(\d+)/(?:attn|mlp)/(qkv|proj|fc1|fc2)/MatMul$", node.name)
        if match:
            state[f"blocks.{match[1]}.{match[2]}.weight"] = torch.from_numpy(weights[node.input[1]].T if mapped else weights[node.input[1]].T.copy())
    count = sum(k.endswith(".norm1.weight") for k in state)
    with torch.device("meta"):
        network = Network(state, count, attention)
    network.load_state_dict(state, assign=True)
    return network.eval()


class NativeViT:
    def __init__(
        self, path: Path, device: str, budget: int | None, attention: str = "auto", pinned_mb: int = 0, prefetch: bool = False, transfers: Transfers | None = None
    ) -> None:
        self.device = device
        self.net = read_network(path, attention, mapped=device != "cpu" and budget is None)
        self.placement = Placement(self.net, device, budget, pinned_mb, prefetch, transfers)
        if device != "cpu" and budget is None:
            for weight in self.net.parameters():
                weight.data = weight.data.contiguous()

    @torch.inference_mode()
    def __call__(self, inputs: np.ndarray) -> np.ndarray:
        return self.net(torch.from_numpy(inputs).to(self.device)).cpu().numpy()
