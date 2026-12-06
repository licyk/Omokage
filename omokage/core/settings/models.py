"""Configuration schema for inference, training and deployment."""

from typing import Literal

from pydantic import Field, HttpUrl

from omokage.core.inference.request import Attention, Device
from omokage.core.record import PositiveInt, Record


class TrainingDefaults(Record):
    device: Device = "auto"
    precision: Literal["float32", "bfloat16", "float16"] = "float32"
    seed: int = Field(default=1234, ge=0, le=2**63 - 1)
    deterministic: bool = False
    memory: Literal["normal", "low", "lowest"] = "normal"
    attention: Literal["auto", "eager", "sdpa"] = "auto"
    batch_size: int = Field(default=1, ge=1)
    keep_checkpoints: int = Field(default=0, ge=0)
    checkpoint_interval: int = Field(default=10, ge=1)


class RemoteHost(Record):
    ca_file: str | None = None
    url: HttpUrl
    token_env: str | None = None


class EnginePolicy(Record):
    pinned_models: list[str] = Field(default_factory=list)
    idle_minutes: float | None = Field(default=None, ge=0)
    enabled: bool = True
    attention: Attention | None = None
    accepted_variants: dict[str, str] = Field(default_factory=dict)
    accepted_licence: str | None = None
    host: str | None = None
    remote: HttpUrl | None = None
    token_env: str | None = None
    defaults: dict = Field(default_factory=dict)


class Settings(Record):
    ssl_certfile: str | None = None
    ssl_keyfile: str | None = None
    storage_roots: list[str] = Field(default_factory=list)
    devices: list[str] = Field(default_factory=list)
    vram_limit_mb: int = Field(default=0, ge=0)
    simulate_vram_mb: int = Field(default=0, ge=0)
    fast: list[Literal["tf32", "fp16_accumulation", "cudnn_benchmark", "sdpa_reduced_precision"]] = Field(default_factory=list)
    training: TrainingDefaults = Field(default_factory=TrainingDefaults)
    allowed_origins: list[str] = Field(default_factory=list)
    defaults: dict = Field(default_factory=dict)
    resource_limits: dict[str, PositiveInt] = Field(default_factory=dict)
    inference_jobs: int = Field(default=2, ge=1, le=64)
    device_jobs: int = Field(default=1, ge=1, le=16)
    micro_batch: int = Field(default=1, ge=1, le=64)
    batch_wait_ms: float = Field(default=5, ge=0, le=1000)
    vram_mode: Literal["auto", "high", "normal", "low", "none", "shared"] = "auto"
    low_ratio: float = Field(default=0.35, gt=0, le=1)
    working_mib: int = Field(default=0, ge=0)
    os_reserve_mib: int = Field(default=0, ge=0)
    ram_reserve_mib: int = Field(default=0, ge=0)
    transfer_streams: int = Field(default=1, ge=1)
    host_storage: Literal["ram", "auto", "mmap"] = "ram"
    keep_host_copies: bool = False
    cpu_allocator: Literal["system", "tuned"] = "system"
    cpu_threads: Literal["off", "cores"] = "off"
    cuda_allocator: Literal["native", "cudaMallocAsync"] | None = None
    reserve_mib: int = Field(default=0, ge=0)
    pinned_mib: int = Field(default=0, ge=0)
    prefetch: bool = False
    download_sources: list[str] = Field(default_factory=lambda: ["huggingface"])
    engines: dict[str, dict] = Field(default_factory=dict)
    hosts: dict[str, RemoteHost] = Field(default_factory=dict)

    def destination(self, engine: str) -> tuple[str, str | None, str | None] | None:
        policy = self.engines.get(engine, {})
        if name := policy.get("host"):
            host = self.hosts[name]
            return str(host.url).rstrip("/"), host.token_env, host.ca_file
        if url := policy.get("remote"):
            return url, policy.get("token_env"), None
        return None
