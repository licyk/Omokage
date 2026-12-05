"""Checkpoint tokenizers, image transforms and single-image chat templates."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import torch
from jinja2.sandbox import ImmutableSandboxedEnvironment
from PIL import Image
from tokenizers import AddedToken, Tokenizer
from torchvision.transforms import InterpolationMode
from torchvision.transforms import functional as tv
from torchvision.transforms.v2 import functional as v2

from omokage.engines.captions.vlm import onevision_grid
from omokage.engines.captions.weights import config

Tensor = torch.Tensor


class Tokens:
    def __init__(self, path: Path) -> None:
        self.backend_tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.meta = config(path, "tokenizer_config.json")
        self.clean_up_tokenization_spaces = self.meta.get("clean_up_tokenization_spaces", False)
        for value in self.meta.get("added_tokens_decoder", {}).values():
            token = AddedToken(**{k: v for k, v in value.items() if k in ("content", "single_word", "lstrip", "rstrip", "normalized", "special")})
            if value.get("special"):
                self.backend_tokenizer.add_special_tokens([token])
            else:
                self.backend_tokenizer.add_tokens([token])
        self.backend_tokenizer.no_padding()
        self.backend_tokenizer.no_truncation()

    def encode(self, text: str, special: bool = True) -> list[int]:
        return self.backend_tokenizer.encode(text, add_special_tokens=special).ids

    def clean_up_tokenization(self, text: str) -> str:
        for old, new in ((" .", "."), (" ?", "?"), (" !", "!"), (" ,", ","), (" ' ", "'"), (" n't", "n't"), (" 'm", "'m"), (" 's", "'s"), (" 've", "'ve"), (" 're", "'re")):
            text = text.replace(old, new)
        return text

    def decode(self, ids: list[int]) -> str:
        text = self.backend_tokenizer.decode(ids, skip_special_tokens=True)
        return self.clean_up_tokenization(text) if self.clean_up_tokenization_spaces else text


class Processor:
    def __init__(self, path: Path, cfg: dict) -> None:
        self.cfg = cfg
        self.tokenizer = Tokens(path)
        self.proc = config(path, "processor_config.json")
        self.image = self.proc.get("image_processor") or config(path, "preprocessor_config.json")
        self.mean = torch.tensor(self.image["image_mean"])[:, None, None]
        self.std = torch.tensor(self.image["image_std"])[:, None, None]
        # The torchvision tensor backend uses bicubic for PIL's Lanczos filter.
        self.mode = {1: InterpolationMode.BICUBIC, 2: InterpolationMode.BILINEAR, 3: InterpolationMode.BICUBIC, 0: InterpolationMode.NEAREST}[self.image.get("resample", 3)]
        file = path / "chat_template.jinja"
        template = file.read_text() if file.exists() else config(path, "chat_template.json").get("chat_template", self.tokenizer.meta.get("chat_template"))
        self.template = (
            ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=["jinja2.ext.loopcontrols"]).from_string(
                re.sub(r"{%(-?)\s*(?:end)?generation\s*(-?)%}", r"{%\1 set _generation = true \2%}", template)
            )
            if template
            else None
        )

    def normalize(self, x: Tensor) -> Tensor:
        scale = self.image.get("rescale_factor", 1 / 255)
        return (x.float() - self.mean * (1.0 / scale)) / (self.std * (1.0 / scale))

    def resize(self, x: Tensor, h: int, w: int) -> Tensor:
        return v2.resize(x, [h, w], interpolation=self.mode, antialias=True)

    def pixels(self, images: list[Image.Image], script: bool = False) -> Tensor:
        size = self.image["size"]
        output = []
        for image in images:
            if script:
                x = tv.to_tensor(image.resize((384, 384), Image.Resampling.BICUBIC))
                output.append((x - self.mean) / self.std)
                continue
            x = tv.pil_to_tensor(image.convert("RGB"))
            if isinstance(size, int):
                size = {"height": size, "width": size}
            if "shortest_edge" in size:
                x = v2.resize(x, [size["shortest_edge"]], interpolation=self.mode, antialias=True)
                crop = self.image["crop_size"]
                x = tv.center_crop(x, [crop["height"], crop["width"]])
            else:
                x = self.resize(x, size["height"], size["width"])
            output.append(self.normalize(x))
        return torch.stack(output)

    def chat_image(self, image: Image.Image, params: dict) -> tuple[Tensor, tuple[int, int], str, str]:
        kind = self.cfg["model_type"]
        x = tv.pil_to_tensor(image.convert("RGB"))
        h, w = x.shape[-2:]
        vc = self.cfg["vision_config"]
        if kind.startswith("qwen"):
            patch = self.image.get("patch_size", 14)
            merge = self.image.get("merge_size", 2)
            size = self.image.get("size", {})
            lo = params.get("minPixels") or self.image.get("min_pixels", size.get("shortest_edge", 56**2))
            hi = params.get("maxPixels") or self.image.get("max_pixels", size.get("longest_edge", 1280 * 28**2))
            factor = patch * merge
            rh, rw = [max(factor, round(v / factor) * factor) for v in (h, w)]
            if rh * rw > hi or rh * rw < lo:
                limit, rounder = (hi, math.floor) if rh * rw > hi else (lo, math.ceil)
                scale = math.sqrt(limit / (h * w))
                rh, rw = [max(factor, rounder(v * scale / factor) * factor) for v in (h, w)]
            grid = (rh // patch, rw // patch)
            x = self.normalize(self.resize(x, rh, rw))
            temporal = self.image.get("temporal_patch_size", 2)
            x = x.view(3, grid[0] // merge, merge, patch, grid[1] // merge, merge, patch).permute(1, 4, 2, 5, 0, 3, 6)
            x = x.unsqueeze(-3).expand(-1, -1, -1, -1, -1, temporal, -1, -1).reshape(grid[0] * grid[1], -1)
            token = "<|image_pad|>"
            return x, grid, token, token * (grid[0] * grid[1] // merge**2)
        side = vc["image_size"]
        patches = side // vc["patch_size"]
        token = self.proc.get("image_token", "<image>")
        if kind == "llava":
            count = patches**2 + self.proc.get("num_additional_image_tokens", 0) - (self.proc.get("vision_feature_select_strategy", "default") == "default")
            return self.pixels([image]), (1, 1), token, token * count
        if kind == "smolvlm":
            longest = self.image["size"]["longest_edge"]
            rh, rw = [max(1, int(v * longest / max(h, w))) for v in (h, w)]
            rh += rh % 2
            rw += rw % 2
            x = self.resize(x, rh, rw)
            gh, gw = math.ceil(rh / side), math.ceil(rw / side)
            x = self.resize(x, gh * side, gw * side)
            global_image = self.resize(x, side, side)[None]
            n = self.proc["image_seq_len"]
            fake = "<fake_token_around_image>"
            expanded = fake + "<global-img>" + token * n + fake
            if gh * gw > 1:
                tiles = x.reshape(3, gh, side, gw, side).permute(1, 3, 0, 2, 4).reshape(-1, 3, side, side)
                global_image = torch.cat((tiles, global_image))
                expanded = "\n".join("".join(fake + f"<row_{r + 1}_col_{c + 1}>" + token * n for c in range(gw)) for r in range(gh)) + "\n\n" + expanded
            return self.normalize(global_image), (gh, gw), token, expanded

        def resolution(target: list[int]) -> tuple[int, int]:
            th, tw = target
            scale = min(th / h, tw / w)
            used = min(int(h * scale) * int(w * scale), h * w)
            return used, used - th * tw

        th, tw = max(self.image.get("image_grid_pinpoints") or self.cfg["image_grid_pinpoints"], key=resolution)
        scale = min(th / h, tw / w)
        rh, rw = min(th, math.ceil(h * scale)), min(tw, math.ceil(w * scale))
        top, left = (th - rh) // 2, (tw - rw) // 2
        padded = tv.pad(self.resize(x, rh, rw), [left, top, tw - rw - left, th - rh - top])
        gh, gw = th // side, tw // side
        tiles = padded.reshape(3, gh, side, gw, side).permute(1, 3, 0, 2, 4).reshape(-1, 3, side, side)
        _, _, rows, cols = onevision_grid(h, w, gh, gw, patches)
        ratio = math.sqrt(rows * cols / (9 * patches**2))
        if ratio > 1.1:
            rows, cols = int(rows // ratio), int(cols // ratio)
        return self.normalize(torch.cat((self.resize(x, side, side)[None], tiles))), (gh, gw), token, token * (patches**2 + rows * (cols + 1))

    def chat(self, images: list[Image.Image], messages: list[dict], params: dict) -> dict[str, Any]:
        assert self.template is not None
        special = {k: (v.get("content", "") if isinstance(v, dict) else v) for k, v in self.tokenizer.meta.items() if k.endswith("_token")}
        text = self.template.render(messages=messages, add_generation_prompt=True, **special)
        pixels, grids, rows = [], [], []
        for image in images:
            x, g, token, expanded = self.chat_image(image, params)
            pixels.append(x)
            grids.append(g)
            rows.append(self.tokenizer.encode(text.replace(token, expanded), not (special.get("bos_token") and text.startswith(special["bos_token"]))))
        width = max(map(len, rows))
        pad = self.tokenizer.backend_tokenizer.token_to_id(special.get("pad_token") or special.get("eos_token") or "[PAD]") or 0
        return dict(
            input_ids=torch.tensor([[pad] * (width - len(row)) + row for row in rows]),
            attention_mask=torch.tensor([[False] * (width - len(row)) + [True] * len(row) for row in rows]),
            pixels=pixels,
            grids=grids,
            sizes=[(im.height, im.width) for im in images],
        )
