"""Load published checkpoint tensors directly into PyTorch modules."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import torch
from safetensors.torch import load_file, save_file
from torch import nn


def config(path: Path, name: str) -> dict:
    file = path / name
    return json.loads(file.read_text()) if file.is_file() else {}


class Block(nn.Module):
    """Run the architecture-specific operation through Module.__call__ so placement hooks fire."""

    def forward(self, operation: Any, *args: Any) -> Any:
        return operation(self, *args)


def checkpoint(path: Path, dtype: torch.dtype) -> Any:
    single = path / "model.safetensors"
    if single.is_file():
        files = [single.name]
    else:
        index = config(path, "model.safetensors.index.json") or config(path, "pytorch_model.bin.index.json")
        files = list(dict.fromkeys(index.get("weight_map", {}).values())) or [name for name in ("pytorch_model.bin", "model_large_caption.pth") if (path / name).is_file()]
    if not files:
        raise FileNotFoundError(path / "model.safetensors")
    tree: dict = {}
    for name in files:
        file = path / name
        if name.endswith(".safetensors"):
            state = load_file(file)
        else:
            with file.open("rb") as stream:
                mapped = stream.read(4) == b"PK\x03\x04"
            state = torch.load(file, weights_only=True, map_location="cpu", mmap=mapped)
            if name.endswith(".pth"):
                from omokage.engines.captions.sd import checkpoint_key

                state = {checkpoint_key(k): v for k, v in state["model"].items()}
        for key, tensor in state.items():
            if key.endswith(("position_ids", "inv_freq")):
                continue
            parts = key.split(".")
            node = tree
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            # Q-Former and gated T5 output projections need full range with FP16 checkpoints.
            full_precision = key.startswith("qformer.") or key == "query_tokens" or key.endswith(".DenseReluDense.wo.weight")
            target_dtype = torch.float32 if dtype == torch.float16 and full_precision else dtype
            node[parts[-1]] = tensor.to(target_dtype) if tensor.is_floating_point() else tensor
        del state
    return module_tree(tree, "")


def module_tree(node: dict, name: str) -> Any:
    """Keep checkpoint paths for training, attention selection and block offloading."""
    if all(k.isdecimal() for k in node):
        return nn.ModuleList([module_tree(node[str(i)], str(i)) if str(i) in node else nn.Identity() for i in range(max(map(int, node)) + 1)])
    weight = node.get("weight")
    if isinstance(weight, torch.Tensor) and weight.ndim == 2:
        with torch.device("meta"):
            if name in {"embed_tokens", "embed_positions", "word_embeddings", "position_embeddings", "position_embedding", "relative_attention_bias", "shared", "pos_embed"}:
                layer = nn.Embedding(*weight.shape)
            else:
                layer = nn.Linear(weight.shape[1], weight.shape[0], bias="bias" in node)
        layer.load_state_dict(node, assign=True)
        return layer
    block = Block()
    for key, child in node.items():
        if isinstance(child, dict):
            block.add_module(key, module_tree(child, key))
        else:
            block.register_parameter(key, nn.Parameter(child, requires_grad=False))
    return block


def save_model(model: nn.Module, source: Path, output: Path) -> None:
    from shutil import copy2

    for file in source.iterdir():
        if file.suffix in (".json", ".txt", ".model", ".jinja") and file.name not in ("omokage-lock.json", "pytorch_model.bin.index.json", "model.safetensors.index.json"):
            copy2(file, output / file.name)
    save_file({k: v.detach().cpu().contiguous() for k, v in model.state_dict().items()}, output / "model.safetensors", metadata={"format": "pt"})
