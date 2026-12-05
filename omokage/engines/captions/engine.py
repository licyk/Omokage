"""Incremental vision-to-text generation using the checkpoint's processor and decoder."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, Any

import torch

from omokage.core.i18n import tr
from omokage.core.inference.request import Options
from omokage.core.models.catalog import Model
from omokage.engines.captions.decoding import TextOutput, generate
from omokage.engines.captions.processor import Processor
from omokage.engines.captions.session import Session
from omokage.engines.captions.weights import checkpoint, config
from omokage.runtime.compute import probe_attention
from omokage.runtime.engine import Engine
from omokage.runtime.memory.placement import Placement

if TYPE_CHECKING:
    from PIL import Image


class Captioner(Engine):
    chat = False

    def __init__(self, model: Model, path: Path, options: Options) -> None:
        self.model = model
        self.device = ("cuda" if torch.cuda.is_available() else "cpu") if options.device == "auto" else options.device
        dtype = options.dtype
        if dtype == "auto":
            dtype = "float32"
            if self.device.startswith("cuda"):
                with torch.cuda.device(self.device):
                    dtype = "bfloat16" if torch.cuda.is_bf16_supported() else "float16"
        if self.device == "cpu" and dtype == "float16":
            raise ValueError(tr("CPU captions require float32 or bfloat16"))
        self.attention = options.attention or "auto"
        select = None
        notes = []
        if options.attention_sites or self.attention in ("fast", "xformers", "sageattention"):
            from omokage.runtime.accel.attention import site_kernels

            select, notes = site_kernels(options)
            self.attention = "omokage"
        if self.attention not in ("auto", "omokage") and self.attention not in probe_attention(self.device):
            raise ValueError(tr("{attention} attention is unavailable on {device}", attention=self.attention, device=self.device))
        self.dtype = getattr(torch, dtype)
        self.cfg = config(path, "config.json")
        self.gen = config(path, "generation_config.json")
        self.processor = Processor(path, self.cfg)
        self.net = checkpoint(path, self.dtype).eval()
        if self.attention == "eager" or self.attention == "auto" and model.family in ("blip", "sd-blip", "git", "sd-git"):
            for module in self.net.modules():
                module.eager = True
        if self.attention == "flash_attention_2":
            from flash_attn import flash_attn_func

            for module in self.net.modules():
                module.flash_attention = flash_attn_func
        self.placement = Placement(self.net, self.device, options.weight_budget_mb, options._pinned_mb, options._prefetch, options._transfers)
        self.metadata = {
            "backend": "torch",
            "device": self.device,
            "dtype": dtype,
            "attention": self.attention,
            "total_weight_bytes": self.placement.total_bytes,
            "resident_weight_bytes": self.placement.resident,
            "pinned_weight_bytes": self.placement.pinned,
            "mapped_weight_bytes": self.placement.disk_bytes,
            "prefetch_enabled": self.placement.stream is not None,
        }
        if select:
            for name, module in self.net.named_modules():
                module.omokage_kernel = select(name)
            self.metadata.update(attention=options.attention, attention_fallbacks=notes)
        self.layer_graphs = None
        if options.cuda_graphs and self.placement.handles and self.device.startswith("cuda"):
            from omokage.runtime.accel.layer_graph import LayerGraphs

            self.layer_graphs = LayerGraphs(self.net)
            if not self.layer_graphs.layers:
                raise ValueError(tr("No graphable decoder projections"))
        self.tok = self.processor.tokenizer

    def render(self, text: str, params: dict[str, Any]) -> str:
        return text

    def close(self) -> None:
        if self.layer_graphs:
            self.layer_graphs.close()
        self.placement.close()

    def inputs(self, images: list[Image.Image], options: Options, params: dict[str, Any]) -> dict:
        kind = self.cfg["model_type"]
        text = self.cfg.get("text_config") or self.cfg
        script = self.model.family == "sd-blip"
        ids = []
        if script or self.model.prompt and options.prompt.strip():
            ids = self.tok.encode("a picture of " if script else options.prompt.strip())
        if kind == "blip":
            ids = [text["bos_token_id"], *ids[1:-1]]
        elif kind == "blip-2":
            ids = ids or [text.get("bos_token_id", 2)]
            image_id = self.cfg.get("image_token_index", self.cfg.get("image_token_id"))
            if image_id is not None:
                ids = [image_id] * self.cfg.get("num_query_tokens", 32) + ids
        else:
            ids = [self.gen.get("bos_token_id", text.get("bos_token_id", 101))]
        return {"pixel_values": self.processor.pixels(images, script), "input_ids": torch.tensor([ids] * len(images))}

    def generation_options(self, params: dict[str, Any]) -> dict[str, Any]:
        kwargs = {
            "max_new_tokens": params["maxNewTokens"],
            "num_beams": params["numBeams"],
            "do_sample": params["doSample"],
        }
        if kwargs["do_sample"]:
            kwargs.update(temperature=params["temperature"], top_p=params["topP"])
        if "repetitionPenalty" in params:
            kwargs["repetition_penalty"] = params["repetitionPenalty"]
        return kwargs

    @torch.inference_mode()
    def infer(self, images: list[Image.Image], options: Options, params: dict[str, Any], stop: Event) -> Iterator[tuple[int, str, dict[str, Any]]]:
        if stop.is_set():
            return
        transferred_before = self.placement.transferred
        inputs = self.inputs(images, options, params)
        text_cfg = self.cfg.get("text_config") or self.cfg
        kwargs = {k: v for k, v in text_cfg.items() if k in ("bos_token_id", "pad_token_id", "eos_token_id", "repetition_penalty", "length_penalty") and v is not None}
        kwargs.update(self.gen)
        kwargs.update(self.generation_options(params))
        if self.cfg["model_type"] == "blip":
            kwargs["eos_token_id"] = text_cfg.get("sep_token_id", 102)
        if options.cuda_graphs and not self.device.startswith("cuda"):
            raise ValueError(tr("CUDA Graph decoding requires CUDA"))
        graphs = options.cuda_graphs and self.layer_graphs is None
        static = options.static_cache or graphs
        if options.compile or options.cuda_graphs or static:
            if kwargs["num_beams"] != 1:
                raise ValueError(tr("Accelerated decoding requires a single beam"))
            self.metadata.update(
                compiled=options.compile and not self.layer_graphs, cuda_graphs_requested=options.cuda_graphs, cache_implementation="static" if static else "dynamic"
            )
        capacity = inputs["input_ids"].size(1) + kwargs.get("max_new_tokens", kwargs.get("max_length", 20)) if static else 0
        session = Session(self.net, self.cfg, inputs, self.dtype, self.device, capacity)
        prompt_length = session.skip or (inputs["input_ids"].size(1) if self.model.family == "sd-blip" else 0)
        per_item = [TextOutput(self.tok) for _ in images]
        buffered = [""] * len(images)
        rng = options._generator(self.device) if kwargs["do_sample"] else None
        for phase, ids in generate(session, kwargs, stop, rng, options.compile and not self.layer_graphs, graphs):
            if stop.is_set():
                return
            if phase == "final":
                sequences = ids
                break
            if kwargs["num_beams"] == 1 and (phase != "prompt" or not prompt_length):
                for index, (out, tokens) in enumerate(zip(per_item, ids.tolist())):
                    delta = out.push(tokens)
                    if phase == "prompt":
                        buffered[index] = delta
                    elif delta or buffered[index]:
                        yield index, "text.delta", {"delta": buffered[index] + delta}
                        buffered[index] = ""
        else:
            return
        if session.legacy and text_cfg["model_type"] != "t5":
            sequences = torch.cat((sequences.new_full((len(images), 1), session.bos), sequences), 1)
        texts = [self.tok.decode(row) for row in sequences[:, prompt_length:].tolist()]
        if self.layer_graphs:
            self.metadata.update(
                streamed_layer_replays=self.layer_graphs.streamed_replays, layer_graph_entries=len(self.layer_graphs.cache), layer_graph_replays=self.layer_graphs.replays
            )
        if graphs:
            self.metadata["cuda_graph_replays"] = session.graph_replays
        self.metadata["transferred_weight_bytes"] = self.placement.transferred - transferred_before
        for index, (output, text) in enumerate(zip(per_item, texts)):
            text = text.strip()
            if kwargs["num_beams"] == 1:
                if not text.startswith(output.emitted):
                    raise RuntimeError(tr("Incremental tokenizer output diverged from final decode"))
                tail = text[len(output.emitted) :]
                if tail:
                    yield index, "text.delta", {"delta": tail}
            post = options.postprocess
            final = post.separator.join(
                s
                for s in (
                    post.prefix.strip(),
                    self.render(text, params),
                    post.suffix.strip(),
                )
                if s
            )
            result: dict[str, Any] = {"text": final, "model_text": text, "tags": []}
            if options.raw:
                result["token_ids"] = sequences[index].tolist()
                result["raw"] = {"modelId": self.model.id, "repoId": self.model.repo}
                if self.chat:
                    result["raw"]["engine"] = "chat_vlm"
            yield index, "item.result", result
