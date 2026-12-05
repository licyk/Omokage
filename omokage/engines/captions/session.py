"""One multimodal prefill and a request-local KV cache for token decoding."""

from __future__ import annotations

from typing import Any

import torch

from omokage.engines.captions.language import Cache, bert_block, bert_decode, opt_decode, t5_stack
from omokage.engines.captions.layers import Tensor, norm, vision
from omokage.engines.captions.vlm import chat_visual, llama_decode


class Session:
    def __init__(self, net: Any, cfg: dict, inputs: dict, dtype: torch.dtype, device: str, capacity: int) -> None:
        self.net = net
        self.cfg = cfg
        self.kind = cfg["model_type"]
        self.text = dict(cfg.get("text_config") or cfg)
        if self.kind == "smolvlm":
            self.text.setdefault("num_attention_heads", 32)
        self.offset = 0
        self.visual: Tensor
        self.embeds: Tensor | None = None
        self.deep: list[Tensor] = []
        self.image_mask = None
        self.mask: Tensor | None = None
        self.pos: Tensor
        self.delta: Tensor
        self.skip = 0
        self.graph_replays = 0
        self.legacy = False
        self.cache = Cache(capacity)
        self.bos = self.text.get("bos_token_id", 2)
        self.ids = inputs["input_ids"].to(device)
        vc = cfg["vision_config"]
        if self.kind in ("blip", "blip-2", "git"):
            pixels = inputs["pixel_values"].to(device=device, dtype=dtype)
            tower = net.git.image_encoder.vision_model if self.kind == "git" else net.vision_model
            self.visual = vision(tower, pixels, vc)
            if self.kind == "git":
                projection = net.git.visual_projection.visual_projection
                self.visual = norm(projection[0](self.visual), projection[1], vc.get("layer_norm_eps", 1e-5))
                if capacity:
                    self.cache.capacity += self.visual.size(1)
            elif self.kind == "blip-2":
                self.blip2()
        else:
            self.chat(inputs, dtype, device)

    def blip2(self) -> None:
        net = self.net
        qcfg = self.cfg["qformer_config"]
        x = net.query_tokens.expand(self.ids.size(0), -1, -1)
        x = norm(x, net.qformer.layernorm, qcfg.get("layer_norm_eps", 1e-12))
        visual = self.visual.to(x.dtype)
        for i, layer in enumerate(net.qformer.encoder.layer):
            x = layer(bert_block, x, visual, qcfg, None, None, i, True)
        features = net.language_projection(x.to(net.language_projection.weight.dtype))
        model = net.language_model
        t5 = self.text["model_type"] == "t5"
        embedding = (getattr(model, "shared", None) or model.decoder.embed_tokens) if t5 else model.model.decoder.embed_tokens
        image_id = self.cfg.get("image_token_index", self.cfg.get("image_token_id"))
        text = embedding(self.ids)
        if image_id is None:
            self.legacy = True
            x = torch.cat((features, text), 1)
            if self.cache.capacity:
                self.cache.capacity += features.size(1)
        else:
            x = text.masked_scatter((self.ids == image_id).unsqueeze(-1), features)
        if t5:
            self.visual = t5_stack(model.encoder, x, self.text)
            self.ids = self.ids.new_full((x.size(0), 1), self.text.get("decoder_start_token_id", 0))
        else:
            self.embeds = x
            if self.legacy:
                self.ids = self.ids[:, :0]

    def chat(self, inputs: dict, dtype: torch.dtype, device: str) -> None:
        net = self.net
        base = getattr(net, "model", net)
        if hasattr(base, "text_model"):
            lang = base.text_model
        elif hasattr(base, "language_model"):
            lang = base.language_model
        elif hasattr(net, "language_model"):
            lang = net.language_model
        else:
            lang = base
        self.lang = getattr(lang, "model", lang)
        self.head = getattr(net, "lm_head", None) or getattr(lang, "lm_head", self.lang.embed_tokens)
        self.mask = inputs["attention_mask"].to(device)
        self.skip = self.ids.size(1)
        image_id = self.cfg.get("image_token_id", self.cfg.get("image_token_index"))
        self.image_mask = self.ids == image_id
        self.embeds = self.lang.embed_tokens(self.ids)
        deep_rows = []
        rows = []
        for pixels, grid, size in zip(inputs["pixels"], inputs["grids"], inputs["sizes"], strict=True):
            visual, deep = chat_visual(net, pixels.to(device=device, dtype=dtype), grid, size, self.cfg)
            rows.append(visual)
            deep_rows.append(deep)
        self.embeds = self.embeds.masked_scatter(self.image_mask[:, :, None], torch.cat(rows))
        self.deep = [torch.cat(level) for level in zip(*deep_rows, strict=True)]
        position = self.mask.long().cumsum(-1) - 1
        if self.kind.startswith("qwen"):
            position = position.unsqueeze(0).expand(3, -1, -1).clone()
            merge = self.cfg["vision_config"].get("spatial_merge_size", 2)
            for i, (h, w) in enumerate(inputs["grids"]):
                h, w = h // merge, w // merge
                start = inputs["input_ids"][i].tolist().index(image_id)
                end = start + h * w
                prior = position[0, i, start].clone()
                index = torch.arange(h * w, device=device)
                position[:, i, start:end] = prior + torch.stack((torch.zeros_like(index), index // w, index % w))
                position[:, i, end:] -= h * w - max(h, w)
        self.pos = position.masked_fill(~self.mask, 1)
        if inputs["attention_mask"].all().item():
            self.mask = None
        self.delta = position.amax(-1, keepdim=True) + 1 - self.ids.size(1)

    def start_static_decode(self) -> None:
        self.cache.cursor = self.ids.new_tensor([self.cache.offset])
        self.cache.slots = torch.arange(self.cache.capacity, device=self.ids.device)
        if self.mask is not None:
            self.mask = torch.nn.functional.pad(self.mask, (0, self.cache.capacity - self.mask.size(1)), value=True)

    def forward(self, ids: Tensor) -> Tensor:
        net = self.net
        if self.kind in ("blip", "git"):
            logits = bert_decode(net, ids, self.visual, self.text, self.cache, self.offset, self.kind == "git")
        elif self.kind == "blip-2":
            lang = net.language_model
            if self.text["model_type"] == "t5":
                embedding = getattr(lang, "shared", None) or lang.decoder.embed_tokens
                x = t5_stack(lang.decoder, embedding(ids), self.text, self.visual, self.cache)
                if self.text.get("tie_word_embeddings", True):
                    x = x * (self.text["d_model"] ** -0.5)
                logits = torch.nn.functional.linear(x, getattr(lang, "lm_head", embedding).weight)
            else:
                x = self.embeds if self.embeds is not None else lang.model.decoder.embed_tokens(ids)
                logits = opt_decode(net, x, self.text, self.cache)
        else:
            if self.embeds is None:
                if self.mask is not None and self.cache.cursor is None:
                    self.mask = torch.cat((self.mask, self.mask.new_ones((ids.size(0), 1))), 1)
                pos = self.delta + (self.cache.cursor if self.cache.cursor is not None else self.cache.offset)
                x = self.lang.embed_tokens(ids)
            else:
                x, pos = self.embeds, self.pos
            logits = llama_decode(self.lang, self.head, x, self.text, pos, self.mask, self.cache, self.deep, self.image_mask)
            self.deep = []
        self.embeds = None
        if self.cache.cursor is None:
            self.offset += ids.size(1)
        return logits[:, -1]

    def reorder(self, order: Tensor) -> None:
        self.cache.reorder(order)
        if self.kind in ("blip", "git", "blip-2"):
            self.visual = self.visual.index_select(0, order)
        else:
            if self.mask is not None:
                self.mask = self.mask.index_select(0, order)
            self.delta = self.delta.index_select(-2, order)
