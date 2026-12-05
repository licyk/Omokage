"""Contract and lazy registry for the built-in inference engines."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from importlib import import_module
from typing import TYPE_CHECKING, Any

from omokage.core.i18n import tr

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path
    from threading import Event

    from PIL import Image

    from omokage.core.inference.request import Options
    from omokage.core.models.catalog import Model


class Engine(ABC):
    metadata: dict[str, Any]

    @abstractmethod
    def __init__(self, model: Model, path: Path, options: Options) -> None: ...

    @abstractmethod
    def infer(self, images: list[Image.Image], options: Options, params: dict[str, Any], stop: Event, /) -> Iterator[tuple[int, str, dict[str, Any]]]: ...

    def operation(self, name: str, payload: dict, context: OperationContext) -> Any:
        raise ValueError(tr("Unsupported operation: {name}", name=name))

    @abstractmethod
    def close(self) -> None: ...


ENGINES = {
    "wd-tagger": ("omokage.engines.taggers.engine", "Tagger"),
    "cl-tagger": ("omokage.engines.taggers.engine", "Tagger"),
    "sd-tags": ("omokage.engines.taggers.sd", "ScriptTagger"),
    "legacy_image_to_text": ("omokage.engines.captions.engine", "Captioner"),
    "sd-blip": ("omokage.engines.captions.sd", "ScriptCaptioner"),
    "sd-git": ("omokage.engines.captions.sd", "ScriptCaptioner"),
    "chat_vlm": ("omokage.engines.captions.chat", "ChatCaptioner"),
    "chat-pixels": ("omokage.engines.captions.chat", "ChatCaptioner"),
}


def engine_type(model: Model) -> type[Engine]:
    if model.parameters not in ENGINES:
        from omokage.core.models.plugins import plugins

        return plugins()[model.parameters].load()
    module, name = ENGINES[model.parameters]
    return getattr(import_module(module), name)


@dataclass
class OperationContext:
    stop: Event
    progress: Callable[[str, float], None]
    warnings: list[str] = field(default_factory=list)
