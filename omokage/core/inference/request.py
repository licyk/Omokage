from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, BinaryIO, Literal

from pydantic import BaseModel, Field, PrivateAttr, TypeAdapter

from omokage.core.errors import DomainError
from omokage.core.i18n import tr
from omokage.core.models.catalog import Model, manifest

if TYPE_CHECKING:
    import torch

Device = Annotated[str, Field(pattern=r"^(auto|cpu|mps|(?:cuda|xpu)(:[0-9]+)?)$")]
Attention = Literal["auto", "eager", "sdpa", "flash_attention_2", "fast", "sageattention", "xformers"]
_attention_adapter = TypeAdapter(Attention)
Dtype = Literal["auto", "float32", "float16", "bfloat16"]
Backend = Literal["auto", "onnx", "torch"]


class AttentionSite(BaseModel):
    backend: Literal["sdpa", "fast", "xformers", "sageattention"] = "sdpa"
    approximate: bool = False
    backward: bool = False


class Postprocess(BaseModel):
    additionalTags: list[str] = Field(default_factory=list)
    excludeTags: list[str] = Field(default_factory=list)
    replaceUnderscore: bool = True
    replaceUnderscoreExcludes: list[str] = Field(default_factory=list)
    escapeTags: bool = False
    deduplicate: bool = True
    includeConfidence: bool = False
    separator: str = ", "
    prefix: str = ""
    suffix: str = ""


DEFAULT_PROMPT = "Describe this image accurately for image-generation training."


class Options(BaseModel):
    model: str = "wd-vit-v3"
    device: Device = "auto"
    dtype: Dtype = "auto"
    attention: Attention | None = None
    oom_retry: bool | None = None
    oom_fallback: bool = True
    timeout: float | None = Field(None, gt=0)
    priority: int = 0
    batch_size: int = Field(1, ge=1, le=64)
    params: dict = Field(default_factory=dict)
    prompt: str = DEFAULT_PROMPT
    language: str = "en"
    postprocess: Postprocess = Field(default_factory=Postprocess)
    backend: Backend = "auto"
    weight_budget_mb: int | None = Field(None, gt=0)
    raw: bool = False
    seed: int | None = None

    preset: str | None = None
    compile: bool = False
    cuda_graphs: bool = False
    static_cache: bool = False
    attention_sites: dict[str, AttentionSite] = Field(default_factory=dict)
    attention_self_test: bool = False
    attention_strict: bool = False
    _transfers = PrivateAttr(default=None)
    _pinned_mb: int = PrivateAttr(0)
    _prefetch: bool = PrivateAttr(False)
    _sources: list[tuple[str, Path | BinaryIO, str | None]] = PrivateAttr(default_factory=list)
    _remote: tuple[str, str | None, str | None] | None = PrivateAttr(None)
    _forwarded: bool = PrivateAttr(False)
    _rng = PrivateAttr(default=None)
    _local_path: Path | None = PrivateAttr(default=None)

    def _generator(self, device: str) -> torch.Generator:
        import torch

        if self._rng is None:
            self._rng = torch.Generator(device=device)
            if self.seed is None:
                self._rng.seed()
            else:
                self._rng.manual_seed(self.seed)
        return self._rng

    @property
    def retry_memory(self) -> bool:
        return self.oom_fallback if self.oom_retry is None else self.oom_retry

    def native_tagger(self, model: Model) -> bool:
        return model.native_vit and (self.backend == "torch" or (self.backend == "auto" and self.weight_budget_mb is not None))

    def resolve(self, model_attention: str | None = None) -> tuple[Model, dict]:
        models, groups = manifest()
        if self.model.startswith("user-") and self.model not in models:
            from omokage.core.models.catalog import load_catalog

            load_catalog.cache_clear()
            models, groups = manifest()
        if self.model not in models:
            raise DomainError("unknown_model", 422, tr("Unknown model: {model}", model=self.model))
        model = models[self.model]

        if self.attention_sites and ("fast" not in model.attention_modes() or (model.mode == "tags" and not self.native_tagger(model))):
            raise ValueError(tr("This model does not support attention site policies"))
        if self.attention is None:
            default = (model_attention or os.getenv("OMOKAGE_ATTENTION", "auto")) if model.mode == "caption" or self.native_tagger(model) else "auto"

            self.attention = _attention_adapter.validate_python(default) if default != "auto" else "auto"
            if self.attention not in model.attention_modes():
                self.attention = "auto"
        elif self.attention not in model.attention_modes():
            raise ValueError(tr("{model} does not support {attention} attention", model=model.title, attention=self.attention))
        if self.attention != "auto" and model.mode == "tags" and not self.native_tagger(model):
            raise ValueError(tr("Explicit tagger attention requires native WD ViT with eager or sdpa"))
        if model.family == "sd-blip" and self.seed is None:
            self.seed = 42
        if self.backend == "onnx" and model.mode != "tags":
            raise ValueError(tr("Caption models require the torch backend"))
        if model.prompt and self.language not in model.languages:
            raise ValueError(tr("{model} supports {languages}", model=model.title, languages=", ".join(model.languages)))
        values = {}
        types = {"integer": int, "number": (int, float), "boolean": bool, "choice": str}
        for field in groups[model.parameters]:
            key = field["name"]
            value = self.params.get(key, field.get("default"))
            kind = field["type"]
            if not isinstance(value, types.get(kind, str)) or (kind in ("number", "integer") and isinstance(value, bool)):
                raise ValueError(tr("{key} requires {kind}", key=key, kind=kind))
            if ("min" in field and not field["min"] <= value <= field["max"]) or (field.get("choices") and value not in field["choices"]):
                raise ValueError(tr("{key} out of range: {value}", key=key, value=value))
            values[key] = value
        if values.get("minPixels", 0) > values.get("maxPixels", float("inf")):
            raise ValueError(tr("minPixels exceeds maxPixels"))
        return model, values
