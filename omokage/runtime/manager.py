from __future__ import annotations

import os
from collections import OrderedDict
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Condition, Event, Lock
from time import monotonic
from typing import Any

from omokage.core.errors import DomainError
from omokage.core.events import ModelLoaded, ModelUnloaded
from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.jobs.scheduler import overcommit
from omokage.core.models.catalog import Model
from omokage.core.models.downloads import Downloads
from omokage.core.notifications import Events
from omokage.core.settings.service import Configuration
from omokage.runtime.compute import apply_fast, execution_device, release_cache
from omokage.runtime.engine import Engine, engine_type
from omokage.runtime.memory.transfer import Transfers, available_ram


@dataclass
class Resident:
    model: str
    engine: Engine
    budget_mib: int | None
    last_used: float = field(default_factory=monotonic)


class DeviceSlot:
    def __init__(self, device: str, events: Events) -> None:
        self.device = device
        self.events = events
        self.lock = Lock()
        self.entries: OrderedDict[tuple, Resident] = OrderedDict()
        self.active: str | None = None

    def discard(self, key: tuple) -> None:
        entry = self.entries.pop(key)
        entry.engine.close()
        self.events.publish(ModelUnloaded(model=entry.model, device=self.device))


class ModelManager:
    def __init__(self, config: Configuration | None = None) -> None:
        self.config = config
        self.events = config.events if config else Events()
        self.transfers: Transfers | None = None
        self.transfer_policy: tuple = ()
        if config:
            from omokage.runtime.cpu import apply

            apply_fast(config.value.fast)
            apply(config.value.cpu_allocator, config.value.cpu_threads)
            if config.value.cuda_allocator:
                os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:" + config.value.cuda_allocator)
        self.changed = Condition()
        self.working = 0
        self.slots: dict[tuple[str, int], DeviceSlot] = {}
        self.downloads = Downloads(config)
        self.fixed_batches: dict[tuple, int] = {}
        self.capacity = max(1, int(os.getenv("OMOKAGE_MAX_RESIDENT", "1")))
        self.idle_seconds = float(os.getenv("OMOKAGE_IDLE_MINUTES", "10")) * 60

    @contextmanager
    def lease(self, device: str, model: str, stop: Event) -> Generator[DeviceSlot | None]:
        slot = None
        with self.changed:
            while not stop.is_set():
                settings = self.config.value if self.config else None
                if self.working < (settings.inference_jobs if settings else 1) or overcommit.get():
                    for lane in range((settings.device_jobs if settings else 1) + (len(self.slots) + 1 if overcommit.get() else 0)):
                        key = (device, lane)
                        candidate = self.slots.get(key)
                        if candidate is None:
                            candidate = self.slots[key] = DeviceSlot(device, self.events)
                        if candidate.lock.acquire(blocking=False):
                            slot = candidate
                            slot.active = model
                            self.working += 1
                            break
                if slot is not None:
                    break
                self.changed.wait(0.2)
        try:
            yield slot
        finally:
            if slot is not None:
                with self.changed:
                    if slot.entries:
                        next(reversed(slot.entries.values())).last_used = monotonic()
                    slot.active = None
                    self.working -= 1
                    slot.lock.release()
                    self.changed.notify_all()

    def device(self, model: Model, options: Options) -> str:
        return execution_device(model, options, self.config.value.devices if self.config else ())

    def batch_limit(self, model: Model, options: Options, limit: int) -> int:
        if options._remote or options.native_tagger(model):
            return limit
        return min(limit, self.fixed_batches.get((model.id, model.revision, options._local_path), limit))

    def resident_policy(self, entry: Resident) -> dict:
        if not self.config:
            return {}
        from omokage.core.models.catalog import manifest

        model = manifest()[0].get(entry.model)
        return self.config.value.engines.get(model.parameters, {}) if model else {}

    def pinned(self, entry: Resident) -> bool:
        return entry.model in self.resident_policy(entry).get("pinned_models", ())

    def load(self, slot: DeviceSlot, model: Model, options: Options, device: str) -> Engine:
        key = (
            model.id,
            model.revision,
            options._local_path,
            options.device,
            options.dtype,
            options.backend,
            options.weight_budget_mb,
            options.attention,
            options.attention_strict,
            options.attention_self_test,
            tuple((site, rule.backend, rule.approximate, rule.backward) for site, rule in options.attention_sites.items()),
            options.compile,
            options.cuda_graphs,
            options.static_cache,
        )
        if self.config:
            policy = self.config.value
            transfer_key = (policy.pinned_mib, policy.transfer_streams, policy.host_storage, policy.ram_reserve_mib, policy.keep_host_copies)
            key += (
                policy.vram_limit_mb,
                policy.simulate_vram_mb,
                policy.vram_mode,
                policy.low_ratio,
                policy.working_mib,
                policy.os_reserve_mib,
                policy.reserve_mib,
                policy.prefetch,
                transfer_key,
            )
        remote = options._remote
        if remote:
            key += remote
        if key in slot.entries:
            slot.entries.move_to_end(key)
        else:
            if len(slot.entries) >= self.capacity:
                slot.discard(min(slot.entries, key=lambda k: self.pinned(slot.entries[k])))
                if device.startswith("cuda"):
                    release_cache(device)
            if remote:
                from omokage.runtime.remote import RemoteEngine

                engine = RemoteEngine(*remote)
                slot.entries[key] = Resident(model.id, engine, None)
                self.events.publish(ModelLoaded(model=model.id, device=device))
                return engine
            path = options._local_path or self.downloads.acquire(model)
            options = options.model_copy(update={"device": device}) if device != "accelerator" else options.model_copy()
            if self.config:
                self.place(slot, model, options, device)
            engine = engine_type(model)(model, path, options)
            if model.mode == "tags" and not options.native_tagger(model):
                batch_key = (model.id, model.revision, options._local_path)
                if fixed := getattr(engine, "fixed_batch", None):
                    self.fixed_batches[batch_key] = fixed
                else:
                    self.fixed_batches.pop(batch_key, None)
            slot.entries[key] = Resident(model.id, engine, options.weight_budget_mb)
            self.events.publish(ModelLoaded(model=model.id, device=device))
        return slot.entries[key].engine

    def place(self, slot: DeviceSlot, model: Model, options: Options, device: str) -> None:
        assert self.config is not None
        policy = self.config.value
        options._pinned_mb, options._prefetch = policy.pinned_mib, policy.prefetch
        transfer_key = (policy.pinned_mib, policy.transfer_streams, policy.host_storage, policy.ram_reserve_mib, policy.keep_host_copies)
        with self.changed:
            if self.transfer_policy != transfer_key:
                self.transfers = Transfers(
                    policy.pinned_mib, policy.transfer_streams, self.config.path.parent / "weights", policy.host_storage, policy.ram_reserve_mib, policy.keep_host_copies
                )
                self.transfer_policy = transfer_key
            options._transfers = self.transfers
        ram = available_ram() if policy.ram_reserve_mib else None
        if ram is not None and ram < policy.ram_reserve_mib << 20:
            self.reclaim_host(slot, policy.ram_reserve_mib << 20)
        reserve = policy.reserve_mib + policy.working_mib + policy.os_reserve_mib
        limit = policy.simulate_vram_mb if device == "cpu" else policy.vram_limit_mb if device.startswith(("cuda", "xpu")) else 0
        if limit:
            from omokage.core.models.library import checksums

            # Count installed weights on this device, including residents from non-Torch providers.
            accounted = external = 0
            for (slot_device, _), other in list(self.slots.items()):
                if slot_device != device:
                    continue
                for entry in list(other.entries.values()):
                    metadata = entry.engine.metadata
                    if "resident_weight_bytes" in metadata:
                        accounted += metadata["resident_weight_bytes"]
                    elif metadata.get("backend") != "onnx-partitioned":
                        external += sum(row["size"] for row in checksums(entry.model).values())
            if device.startswith(("cuda", "xpu")):
                import sys

                if torch_module := sys.modules.get("torch"):
                    allocator = torch_module.cuda if device.startswith("cuda") else torch_module.xpu
                    if allocator.is_initialized():
                        accounted = max(accounted, allocator.memory_allocated(device))
            available_mb = limit - reserve - ((accounted + external + (1 << 20) - 1) >> 20)
            if available_mb <= 0:
                raise RuntimeError(tr("Out of memory for a fully resident model"))
            estimate = sum(row["size"] for row in checksums(model.id).values())
            if model.family.endswith("savedmodel"):
                if estimate > available_mb << 20:
                    raise RuntimeError(tr("Out of memory for a fully resident model"))
            elif model.mode != "tags" or options.native_tagger(model) or options.weight_budget_mb is not None or not estimate or estimate > available_mb << 20:
                options.weight_budget_mb = min(options.weight_budget_mb, available_mb) if options.weight_budget_mb is not None else available_mb
        if device == "mps":
            options.weight_budget_mb = None
            return
        if device.startswith(("cuda", "xpu")) and (model.parameters in ("legacy_image_to_text", "sd-blip", "sd-git", "chat_vlm", "chat-pixels") or options.native_tagger(model)):
            import torch

            from omokage.core.models.library import checksums

            expected = (options.weight_budget_mb << 20) if options.weight_budget_mb else sum(row["size"] for row in checksums(model.id).values())
            accelerator = torch.cuda if device.startswith("cuda") else torch.xpu
            free, _ = accelerator.mem_get_info(device)
            need = expected + (reserve << 20) - free
            if need > 0:
                for pinned in (False, True):
                    for (other_device, _), other in list(self.slots.items()):
                        if other_device != device or (other is not slot and not other.lock.acquire(blocking=False)):
                            continue
                        try:
                            for key, resident in list(other.entries.items()):
                                if self.pinned(resident) != pinned:
                                    continue
                                placement = getattr(resident.engine, "placement", None) or getattr(getattr(resident.engine, "native", None), "placement", None)
                                if policy.vram_mode in ("high", "shared") or resident.engine.metadata.get("cuda_graphs_requested") or resident.engine.metadata.get("compiled"):
                                    other.discard(key)
                                    need -= resident.engine.metadata.get("resident_weight_bytes", 0)
                                elif placement:
                                    need -= placement.release(need)
                                    resident.engine.metadata.update(resident_weight_bytes=placement.resident, pinned_weight_bytes=placement.pinned)
                                if need <= 0:
                                    break
                        finally:
                            if other is not slot:
                                other.lock.release()
                        if need <= 0:
                            break
                    if need <= 0:
                        break
                accelerator.empty_cache()
                free, _ = accelerator.mem_get_info(device)
            available = max(1, (free >> 20) - reserve)
            if policy.vram_mode == "none":
                options.weight_budget_mb = 0
            elif policy.vram_mode == "low":
                options.weight_budget_mb = min(options.weight_budget_mb or available, available, max(1, int((expected >> 20) * policy.low_ratio)))
            elif policy.vram_mode in ("high", "shared"):
                options.weight_budget_mb = options.weight_budget_mb if limit else None
                if reserve and expected > available << 20:
                    raise RuntimeError(tr("Out of memory for a fully resident model"))
            elif expected > available << 20:
                options.weight_budget_mb = available

    def reclaim_host(self, slot: DeviceSlot, reserve: int) -> None:
        for evict in (False, True):
            for pinned in (False, True):
                for other in list(self.slots.values()):
                    if other is not slot and not other.lock.acquire(blocking=False):
                        continue
                    try:
                        for key, entry in list(other.entries.items()):
                            if self.pinned(entry) != pinned:
                                continue
                            if evict:
                                other.discard(key)
                            else:
                                placement = getattr(entry.engine, "placement", None) or getattr(getattr(entry.engine, "native", None), "placement", None)
                                if placement:
                                    placement.drop_host_copies()
                            remaining = available_ram()
                            if remaining is not None and remaining >= reserve:
                                return
                    finally:
                        if other is not slot:
                            other.lock.release()

    def status(self) -> list[dict[str, Any]]:
        """The models in memory, with what each one holds, so a sheet can say how much that is.

        An engine reports its own placement when it shares weights between the device and RAM; one
        that loads its weights whole (ONNX, TensorFlow) says nothing, so the installed weights stand
        in for what it occupies.
        """
        sizes: dict[str, int] = {}
        rows = []
        for (device, _lane), slot in list(self.slots.items()):
            for item in list(slot.entries.values()):
                row = {"model": item.model, "slot": device, "busy": slot.active == item.model, "weight_budget_mb": item.budget_mib, **item.engine.metadata}
                if "total_weight_bytes" not in row:
                    if item.model not in sizes:
                        from omokage.core.models.catalog import manifest
                        from omokage.core.models.library import checksums

                        sizes[item.model] = sum(file["size"] for file in checksums(item.model).values()) if item.model in manifest()[0] else 0
                    if size := sizes[item.model]:
                        row["total_weight_bytes"] = size
                rows.append(row)
        return rows

    def unload(self, model: str | None = None, *, expired: bool = False, target_device: str | None = None, default_idle: float | None = None) -> int:
        count = 0
        now = monotonic()
        for (device, _lane), slot in list(self.slots.items()):
            if target_device and target_device != device:
                continue
            if not slot.lock.acquire(blocking=False):
                if not expired and (model is None or model == slot.active or any(r.model == model for r in list(slot.entries.values()))):
                    raise DomainError("device_busy", 409, tr("Device is busy"))
                continue
            try:
                removed = False
                for key, entry in list(slot.entries.items()):
                    if expired:
                        minutes = self.resident_policy(entry).get("idle_minutes")
                        ttl = (self.idle_seconds if default_idle is None else default_idle) if minutes is None else minutes * 60
                        if minutes == 0 or self.pinned(entry) or now - entry.last_used < ttl:
                            continue
                    if model is None or model == entry.model:
                        slot.discard(key)
                        count += 1
                        removed = True
                if removed:
                    del entry
                    release_cache(device)
            finally:
                slot.lock.release()
        return count
