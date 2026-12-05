"""Replay single-token decoder projections while block hooks change weight addresses."""

from functools import partial

import torch
from torch import nn
from torch.nn import functional as F


class Projection:
    def __init__(self, layer: nn.Linear, value: torch.Tensor, streamed: bool) -> None:
        self.input = torch.empty_like(value)
        self.streamed = streamed
        self.weight = torch.empty_like(layer.weight) if streamed else layer.weight
        self.bias = torch.empty_like(layer.bias) if streamed and layer.bias is not None else layer.bias
        self.graph = torch.cuda.CUDAGraph()
        with torch.cuda.device(value.device):
            stream = torch.cuda.Stream()
            stream.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(stream):
                F.linear(self.input, self.weight, self.bias)
            torch.cuda.current_stream().wait_stream(stream)
            with torch.cuda.graph(self.graph, stream=stream):
                self.output = F.linear(self.input, self.weight, self.bias)

    def replay(self, layer: nn.Linear, value: torch.Tensor) -> torch.Tensor:
        self.input.copy_(value)
        if self.streamed:
            self.weight.copy_(layer.weight)
            if self.bias is not None and layer.bias is not None:
                self.bias.copy_(layer.bias)
        self.graph.replay()
        return self.output.clone()


class LayerGraphs:
    def __init__(self, network: nn.Module) -> None:
        self.cache: dict[tuple, Projection] = {}
        self.replays = 0
        self.streamed_replays = 0
        self.layers = []
        for name, layer in network.named_modules():
            if type(layer) is nn.Linear and name.endswith((".mlp.down_proj", ".output.dense", ".mlp.fc2")) and not any(word in name for word in ("vision", "visual")):
                layer.forward = partial(self.forward, layer, layer.weight.device.type == "cpu")
                self.layers.append(layer)

    def forward(self, layer: nn.Linear, streamed: bool, value: torch.Tensor) -> torch.Tensor:
        if value.ndim != 3 or value.shape[1] != 1 or torch.is_grad_enabled():
            return F.linear(value, layer.weight, layer.bias)
        key = (None if streamed else id(layer), value.shape, value.dtype, layer.weight.shape, layer.weight.dtype, layer.bias is None)
        projection = self.cache.get(key)
        if projection is None:
            if len(self.cache) >= 2 * len(self.layers) + 4:
                self.cache.pop(next(iter(self.cache)))
            projection = self.cache[key] = Projection(layer, value, streamed)
        self.replays += 1
        self.streamed_replays += streamed
        return projection.replay(layer, value)

    def close(self) -> None:
        for layer in self.layers:
            del layer.forward
        self.cache.clear()
        self.layers.clear()
