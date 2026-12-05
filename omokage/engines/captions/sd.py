"""Salesforce BLIP original checkpoint and Microsoft GIT TextCaps script profiles."""

from __future__ import annotations

import re
from typing import Any

from omokage.engines.captions.engine import Captioner

WORD_PATTERNS = tuple(
    map(
        re.compile,
        (
            r'(has|with|and) the (words?|letters?|name) (" ?[^"]*"|\w+)( ?(is )?(on|in) (the |her |their |him )?\w+)?',
            r'(with a sign )?that says ?(" ?[^"]*"|\w+)( ?on it)?',
            r"(with a sign )?that says ?(' ?(i'm)?[^']*'|\w+)( ?on it)?",
            r"with the number \d+ on (it|\w+ \w+)",
            r'with the words "',
            r"word \w+ on it",
            r"that says the word \w+ on it",
            """that says'the word "( on it)?""",
        ),
    )
)


class ScriptCaptioner(Captioner):
    def generation_options(self, params: dict[str, Any]) -> dict[str, Any]:
        kwargs = {"max_length": params["maxLength"], "num_beams": 1, "do_sample": False}
        if self.model.family == "sd-blip":
            sample = params["doSample"]
            kwargs.update(
                min_length=params["minLength"],
                do_sample=sample,
                num_beams=1 if sample else params["numBeams"],
                repetition_penalty=1.1 if sample else 1.0,
            )
            if sample:
                kwargs["top_p"] = params["topP"]
        return kwargs

    def render(self, text: str, params: dict[str, Any]) -> str:
        if params.get("removeWords"):
            for pattern in WORD_PATTERNS:
                text = pattern.sub("", text)
        return text


def checkpoint_key(name: str) -> str:
    if not name.startswith("visual_encoder."):
        return name
    name = name.replace("visual_encoder.", "vision_model.").replace("vision_model.norm.", "vision_model.post_layernorm.")
    for original, target in (
        ("cls_token", "embeddings.class_embedding"),
        ("pos_embed", "embeddings.position_embedding"),
        ("patch_embed.proj", "embeddings.patch_embedding"),
        ("blocks.", "encoder.layers."),
        (".norm1.", ".layer_norm1."),
        (".norm2.", ".layer_norm2."),
        (".attn.qkv.", ".self_attn.qkv."),
        (".attn.proj.", ".self_attn.projection."),
    ):
        name = name.replace(original, target)
    return name
