"""Training process entry point. The parent owns the scheduler, SQLite and device lease."""

import json
import os
import sys
import traceback
from collections.abc import Callable
from contextlib import ExitStack, nullcontext
from importlib import import_module
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from typing import Any

from omokage.core.training.service import TrainOptions


def main() -> None:
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1) as protocol:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        spec = json.loads(sys.stdin.buffer.readline())
        stop, done, lock = Event(), Event(), Lock()

        def send(**message: Any) -> None:
            with lock:
                protocol.write(json.dumps(message) + "\n")

        def heartbeat() -> None:
            while not done.wait(2):
                send(type="heartbeat")

        def cancel() -> None:
            os.read(sys.stdin.fileno(), 1)
            stop.set()

        def progress(step: int, loss: float, metrics: dict | None = None, stage: str = spec["stage"]) -> None:
            send(type="metric", step=step, loss=loss, metrics=metrics, stage=stage)

        send(type="ready")
        beat = Thread(target=heartbeat, daemon=True)
        beat.start()
        Thread(target=cancel, daemon=True).start()
        try:
            options = TrainOptions.model_validate(spec["options"])
            seed_training(options, spec.get("fast", []))
            device = spec["device"]
            gpu = None
            if device.startswith("cuda"):
                import torch

                gpu = torch.cuda
                gpu.set_device(device)
                gpu.reset_peak_memory_stats(device)
            trainer = fit
            if spec["entry"]:
                module, name = spec["entry"].split(":")
                trainer = getattr(import_module(module), name)
            extra = {"artifacts": {k: Path(v) for k, v in spec["artifacts"].items()}} if spec["pipeline"] else {}
            trainer(
                path=Path(spec["path"]),
                device=device,
                options=options,
                samples=[row | {"path": Path(row["path"])} for row in spec["samples"]],
                output=Path(spec["output"]),
                stop=stop,
                progress=progress,
                **extra,
            )
            send(type="done", peak_bytes=gpu.max_memory_allocated(device) if gpu else 0, hardware=gpu.get_device_name(device) if gpu else None)
        except Exception as exc:
            traceback.print_exc()
            send(type="error", message=str(exc))
        finally:
            done.set()
            beat.join()
            sys.stdout.flush()
            sys.stderr.flush()


def seed_training(options: TrainOptions, fast: list[str]) -> None:
    import random
    from importlib.util import find_spec

    import numpy as np

    random.seed(options.seed)
    np.random.seed(options.seed % 2**32)
    if not find_spec("torch"):
        return
    if options.deterministic:
        os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    import torch

    from omokage.runtime.compute import apply_fast

    apply_fast(fast)
    torch.manual_seed(options.seed)
    if options.deterministic:
        torch.use_deterministic_algorithms(True)
        torch.backends.cudnn.benchmark = False


def place_training_model(model: Any, device: str, offload: bool) -> None:
    if not offload:
        model.to(device)
        return
    import torch

    # Leave frozen vision blocks on the host; only the current block visits the accelerator.
    encoder = model.vision_model.encoder
    blocks = encoder.layers
    encoder.layers = torch.nn.ModuleList()
    model.to(device)
    encoder.layers = blocks

    def load(block: Any, args: tuple) -> None:
        block.to(device)

    def unload(block: Any, args: tuple, result: Any) -> None:
        block.to("cpu")

    for block in blocks:
        block.register_forward_pre_hook(load)
        block.register_forward_hook(unload)


def fit(path: Path, device: str, options: TrainOptions, samples: list[dict], output: Path, stop: Event, progress: Callable) -> None:
    import torch
    from PIL import Image

    from omokage.engines.captions.language import bert_decode
    from omokage.engines.captions.layers import vision
    from omokage.engines.captions.processor import Processor
    from omokage.engines.captions.weights import checkpoint as load_checkpoint
    from omokage.engines.captions.weights import config, save_model

    cfg = config(path, "config.json")
    processor = Processor(path, cfg)
    dtype = getattr(torch, options.precision)
    model = load_checkpoint(path, dtype)
    for module in model.modules():
        module.eager = True
    host_optimizer = options.memory == "lowest" and device != "cpu"
    place_training_model(model, device, host_optimizer)
    model.requires_grad_(False).eval()
    layer = model.text_decoder.bert.encoder.layer[-1]
    layer.float().requires_grad_(True).train()
    if options.memory != "normal":
        from functools import partial

        from torch.utils.checkpoint import checkpoint

        layer.forward = partial(checkpoint, layer.forward, use_reentrant=False)
    parameters = list(layer.parameters())
    masters = [p.detach().cpu().requires_grad_() for p in parameters] if host_optimizer else parameters
    optimizer = torch.optim.AdamW(masters, lr=options.learning_rate, weight_decay=options.hyperparams.get("weight_decay", 0.01))
    device_type = device.split(":")[0]
    scaler = torch.amp.GradScaler(device_type, enabled=dtype == torch.float16)
    text_config = cfg["text_config"]
    max_length = text_config.get("max_position_embeddings", 512)
    for index in range(options.steps):
        if stop.is_set():
            return
        started = monotonic()
        batch = [samples[(index * options.batch_size + j) % len(samples)] for j in range(options.batch_size)]
        with ExitStack() as images:
            pixels = [images.enter_context(Image.open(row["path"])).convert("RGB") for row in batch]
            pixel_values = processor.pixels(pixels).to(device)
        encoded = [processor.tokenizer.encode(row["caption"]) for row in batch]
        for ids in encoded:
            if len(ids) > max_length:
                ids[max_length - 1 :] = ids[-1:]
            ids[0] = text_config["bos_token_id"]
        input_ids = torch.nn.utils.rnn.pad_sequence([torch.tensor(ids) for ids in encoded], batch_first=True, padding_value=text_config.get("pad_token_id", 0)).to(device)
        mask = input_ids != text_config.get("pad_token_id", 0)
        labels = input_ids.masked_fill(~mask, -100)
        optimizer.zero_grad(set_to_none=True)
        if host_optimizer:
            layer.zero_grad(set_to_none=True)
        offload = torch.autograd.graph.save_on_cpu(pin_memory=device_type == "cuda") if options.memory != "normal" and device_type != "cpu" else nullcontext()
        with offload, torch.autocast(device_type, dtype=dtype, enabled=dtype != torch.float32):
            visual = vision(model.vision_model, pixel_values, cfg["vision_config"])
            logits = bert_decode(model, input_ids, visual, text_config, None, 0, False, mask)
            loss = torch.nn.functional.cross_entropy(
                logits[:, :-1].reshape(-1, logits.size(-1)), labels[:, 1:].reshape(-1), label_smoothing=text_config.get("label_smoothing") or 0.0
            )
        scaler.scale(loss).backward()
        if host_optimizer:
            for master, param in zip(masters, parameters, strict=True):
                master.grad = param.grad.to("cpu") if param.grad is not None else None
        scaler.step(optimizer)
        if host_optimizer:
            with torch.no_grad():
                for param, master in zip(parameters, masters, strict=True):
                    param.copy_(master)
        scaler.update()
        value = loss.item()
        progress(index + 1, value, {"step_seconds": monotonic() - started, "learning_rate": options.learning_rate})
        if options.keep_checkpoints and ((index + 1) % options.checkpoint_interval == 0 or index + 1 == options.steps):
            output.mkdir(exist_ok=True, parents=True)
            torch.save(layer.state_dict(), output / f"step-{index + 1:09d}.pt")
            for old in sorted(output.glob("step-*.pt"))[: -options.keep_checkpoints]:
                old.unlink()
    if not stop.is_set():
        save_model(model, path, output)


if __name__ == "__main__":
    main()
