"""Place dense model blocks in a weight budget, retaining host copies of streamed weights.

Adapted from Mizuoto's ModelHandle and unit placement. Embeddings, buffers and shared
weights always stay on the execution device. The budget covers weights and the largest
in-flight block; activations and attention caches require additional device memory.
"""

from __future__ import annotations

import weakref
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import torch
from torch import nn

from omokage.core.i18n import tr
from omokage.runtime.compute import WeightBudgetError
from omokage.runtime.memory import filemap, pinning, rows
from omokage.runtime.memory.transfer import Transfers, available_ram


class Placement:
    def __init__(self, network: nn.Module, device: str, budget_mb: int | None, pinned_mb: int = 0, prefetch: bool = False, transfers: Transfers | None = None) -> None:
        self.handles = []
        self.network = network
        self.device = device
        self.transferred = 0
        self.total_bytes = self.resident = sum(p.nbytes for p in network.parameters()) + sum(b.nbytes for b in network.buffers())
        self.block_bytes: dict[nn.Module, int] = {}
        self.pinned = 0
        self.peak_block = 0
        self.transfers = transfers or Transfers(pinned_mb, 1, Path("."))
        self.prefetch = prefetch and self.transfers.pin.limit > 0 and device.startswith("cuda")
        self.host: dict[int, torch.Tensor] = {}
        self.row_modules: set[nn.Module] = set()
        self.disk_bytes = 0
        if self.transfers.keep_host and device != "cpu":
            self.host = {id(p): p.detach() for p in network.parameters() if p.device.type == "cpu"}
        self.stream: torch.cuda.Stream | None = None
        self.blocks: dict[nn.Module, list[tuple[nn.Parameter, torch.Tensor]]] = {}
        self.next_block: dict[nn.Module, nn.Module] = {}
        self.pending: dict[nn.Module, tuple[list[torch.Tensor], torch.cuda.Event]] = {}
        if budget_mb is None or self.resident <= budget_mb << 20:
            network.to(device)
            return
        budget = budget_mb << 20
        self.release(self.resident - budget, budget)
        if budget and self.resident + self.peak_block > budget:
            raise WeightBudgetError(tr("Weight budget is too small; minimum {size} MiB", size=(self.resident + self.peak_block + 2**20 - 1) >> 20))
        ids = {id(p) for slots in self.blocks.values() for p, _ in slots} | {id(p) for m in self.row_modules for p in m.parameters(recurse=False)}
        with torch.no_grad():
            for p in network.parameters():
                if id(p) not in ids:
                    p.data = p.data.to(device)
            for mod in network.modules():
                for name, buf in mod.named_buffers(recurse=False):
                    mod._buffers[name] = buf.to(device)
        if self.prefetch and self.resident + 2 * self.peak_block <= budget:
            self._plan_prefetch()

    def release(self, amount: int, budget: int | None = None) -> int:
        before = self.resident
        blocks = sorted(reversed(list(_blocks(self.network))), key=lambda item: not item[0])
        owners = Counter(id(p) for _, p in self.network.named_parameters(remove_duplicate=False))
        for _, block in blocks:
            if block in self.blocks:
                continue
            row_params = {}
            row_peak = 0
            for module in block.modules():
                if rows.streams_rows(module):
                    params = list(module.parameters(recurse=False))
                    if any(owners[id(p)] != 1 for p in params):
                        continue
                    row_params.update((id(p), module) for p in params)
                    module.__dict__[rows.ATTRIBUTE] = self
                    self.row_modules.add(module)
                    row_peak += rows.row_reserve(module)
            slots = []
            size = 0
            for p in block.parameters():
                if owners[id(p)] != 1:
                    continue
                host = self.host.pop(id(p), None)
                t = self.host_weight(host if host is not None else p.detach().to("cpu"))
                p.data = t
                size += t.nbytes
                if id(p) not in row_params:
                    slots.append((p, t))
            if not size:
                continue
            self.blocks[block] = slots
            self.block_bytes[block] = sum(t.nbytes for _, t in slots)
            self.handles.extend((block.register_forward_pre_hook(self._enter), block.register_forward_hook(self._leave, always_call=True)))
            self.resident -= size
            self.peak_block = max(self.peak_block, self.block_bytes[block] + row_peak)
            if before - self.resident >= amount and (budget is None or self.resident + (2 if self.prefetch else 1) * self.peak_block <= budget):
                break
        return before - self.resident

    def host_weight(self, tensor: torch.Tensor) -> torch.Tensor:
        policy = self.transfers
        ram = available_ram() if policy.storage == "auto" and policy.reserve else None
        if filemap.available() and (policy.storage == "mmap" or (ram is not None and ram < policy.reserve + tensor.nbytes)):
            mapped = filemap.scratch(policy.folder, tuple(tensor.shape), tensor.dtype)
            self.disk_bytes += tensor.nbytes
            return mapped.copy_(tensor)
        if policy.pin.limit and self.device.startswith("cuda"):
            if pinning.pin(tensor, policy.pin, self.device):
                self.pinned += tensor.nbytes
            elif tensor.nbytes < pinning.MIN_BYTES and policy.pin.take(tensor.nbytes):
                try:
                    tensor = tensor.pin_memory()
                except RuntimeError:
                    policy.pin.give(tensor.nbytes)
                else:
                    weakref.finalize(tensor.untyped_storage(), policy.pin.give, tensor.nbytes)
                    self.pinned += tensor.nbytes
        return tensor

    def drop_host_copies(self) -> int:
        released = sum(t.nbytes for t in self.host.values())
        self.host.clear()
        return released

    def take(self, module: nn.Module, name: str, row: int) -> torch.Tensor:
        weight = module.get_parameter(name)[row]
        self.transferred += weight.nbytes
        return weight.to(self.device, non_blocking=True)

    def _plan_prefetch(self) -> None:
        blocks = [
            block
            for vision, block in _blocks(self.network)
            if (vision or hasattr(self.network, "patch")) and block in self.blocks and all(t.is_pinned() for _, t in self.blocks[block])
        ]
        if len(blocks) > 1:
            self.stream = self.transfers.stream(self.device)
            self.next_block.update(zip(blocks[:-1], blocks[1:], strict=True))

    def _copy(self, block: nn.Module) -> list[torch.Tensor]:
        slots = self.blocks[block]
        self.transferred += self.block_bytes[block]
        return [t.to(self.device, non_blocking=True) for _, t in slots]

    def _enter(self, block: nn.Module, _args: tuple) -> None:
        ready = self.pending.pop(block, None)
        if ready:
            tensors, event = ready
            current = torch.cuda.current_stream(self.device)
            current.wait_event(event)
            for t in tensors:
                t.record_stream(current)
        else:
            tensors = self._copy(block)
        for (p, _), t in zip(self.blocks[block], tensors, strict=True):
            p.data = t
        successor = self.next_block.get(block)
        if self.stream and successor is not None and successor not in self.pending:
            with torch.cuda.stream(self.stream):
                tensors = self._copy(successor)
                self.pending[successor] = tensors, self.stream.record_event()

    def _leave(self, block: nn.Module, _args: tuple, _out: object) -> None:
        for p, t in self.blocks[block]:
            p.data = t

    def close(self) -> None:
        for hook in self.handles:
            hook.remove()
        for module in self.row_modules:
            module.__dict__.pop(rows.ATTRIBUTE, None)
        self.row_modules.clear()
        self.host.clear()
        self.handles.clear()
        self.pending.clear()
        self.blocks.clear()


def _blocks(module: nn.Module, path: str = "") -> Iterator[tuple[bool, nn.Module]]:
    for name, child in module.named_children():
        full_name = f"{path}.{name}" if path else name
        if isinstance(child, nn.ModuleList):
            prefill_only = full_name.startswith("language_model.encoder.") or not {"vision_model", "vision_tower", "visual", "qformer"}.isdisjoint(full_name.split("."))
            for block in child:
                yield prefill_only, block
        else:
            yield from _blocks(child, full_name)
