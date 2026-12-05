"""Chat-template image captioning on the shared cached decoder."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from omokage.core.inference.request import Options
from omokage.engines.captions.engine import Captioner

if TYPE_CHECKING:
    from PIL import Image

PRESETS = {
    "straightforward": "Write a concise, literal caption describing the image. Do not speculate.",
    "descriptive": ("Describe the image in detail, including the subject, appearance, action, composition, lighting, background, and visual style. Avoid unsupported claims."),
    "training_prompt": (
        "Write a high-quality image-generation training caption. Describe visible subjects, attributes, pose, composition, lighting, background, and style using concrete wording."
    ),
    "booru": ("Return only a comma-separated list of concise booru-style tags for visible content. Do not add explanations or confidence scores."),
}


class ChatCaptioner(Captioner):
    chat = True

    def inputs(self, images: list[Image.Image], options: Options, params: dict[str, Any]) -> dict:
        preset = params["promptPreset"]
        instruction = options.prompt.strip() or PRESETS["training_prompt"] if preset == "custom" else PRESETS[preset]
        if options.language == "zh":
            instruction += "\nWrite the final caption in Simplified Chinese."
        if self.model.family == "joycaption":
            messages = [
                {"role": "system", "content": "You are a helpful image captioner."},
                {"role": "user", "content": instruction},
            ]
            return self.processor.chat(images, messages, params)
        messages = []
        if self.model.parameters == "chat-pixels":
            messages.append({"role": "system", "content": [{"type": "text", "text": "You are an accurate image-captioning expert."}]})
        messages.append({"role": "user", "content": [{"type": "image"}, {"type": "text", "text": instruction}]})
        return self.processor.chat(images, messages, params)
