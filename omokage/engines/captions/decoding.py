"""Streaming token selection and finalized beam hypotheses."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from threading import Event
from typing import TYPE_CHECKING

import torch
from tokenizers.decoders import DecodeStream

from omokage.core.i18n import tr

if TYPE_CHECKING:
    from tokenizers import Tokenizer

    from omokage.engines.captions.processor import Tokens
    from omokage.engines.captions.session import Session


class TextOutput:
    def __init__(self, tokenizer: Tokens) -> None:
        self.tokenizer = tokenizer
        stream = DecodeStream(skip_special_tokens=True)
        # Older tokenizers wheels omit this native method from their stubs.
        self.decode_step: Callable[[Tokenizer, int], str | None] = getattr(stream, "step")  # noqa: B009
        self.emitted = ""
        self.tail = ""

    def push(self, ids: int | list[int]) -> str:
        tokenizer = self.tokenizer.backend_tokenizer
        piece = "".join(self.decode_step(tokenizer, i) or "" for i in ids) if isinstance(ids, list) else self.decode_step(tokenizer, ids) or ""
        self.tail += piece
        if not self.emitted:
            self.tail = self.tail.lstrip()
        if self.tokenizer.clean_up_tokenization_spaces:
            self.tail = self.tokenizer.clean_up_tokenization(self.tail)
        # Hold the last word for tokenizer punctuation cleanup, including trailing whitespace.
        cut = self.tail.rfind(" ")
        if cut < 1:
            if self.tail and "\u4e00" <= self.tail[-1] <= "\u9fff":
                cut = len(self.tail)
            else:
                return ""
        delta, self.tail = self.tail[:cut], self.tail[cut:]
        self.emitted += delta
        return delta


def scores_for(logits: torch.Tensor, ids: torch.Tensor, cfg: dict, eos: list[int], step: int) -> torch.Tensor:
    scores = logits.float()
    if suppress := cfg.get("suppress_tokens"):
        scores[:, suppress] = -float("inf")
    if ids.size(1) < cfg.get("min_length", 0) or step < cfg.get("min_new_tokens", 0):
        scores[:, eos] = -float("inf")
    penalty = cfg.get("repetition_penalty", 1.0)
    if penalty != 1.0 and ids.numel():
        seen = scores.gather(1, ids)
        scores.scatter_(1, ids, torch.where(seen < 0, seen * penalty, seen / penalty))
    if cfg.get("do_sample"):
        scores = scores / cfg.get("temperature", 1.0)
        keep = len(eos) + 1 if cfg["num_beams"] > 1 else 1
        k = cfg.get("top_k", 50)
        if k:
            scores = scores.masked_fill(scores < scores.topk(min(max(k, keep), scores.size(1))).values[:, -1:], -float("inf"))
        p = cfg.get("top_p", 1.0)
        if p < 1.0:
            values, order = scores.sort(descending=False)
            remove = values.softmax(-1).cumsum(-1) <= 1 - p
            remove[:, -keep:] = False
            scores.masked_fill_(remove.scatter(1, order, remove), -float("inf"))
    return scores


def generate(session: Session, cfg: dict, stop: Event, rng: torch.Generator | None, compiled: bool, graphs: bool) -> Iterator[tuple[str, torch.Tensor]]:
    ids = session.ids
    yield "prompt", ids
    if stop.is_set():
        return
    eos = cfg.get("eos_token_id")
    eos = [] if eos is None else [eos] if isinstance(eos, int) else eos
    pad = cfg.get("pad_token_id")
    pad = pad if pad is not None else eos[0] if eos else 0
    steps = cfg.get("max_new_tokens", cfg.get("max_length", 20) - ids.size(1))
    if steps < 1:
        raise ValueError(tr("Maximum caption length must exceed the prompt length"))
    logits = session.forward(ids)
    forward = session.forward
    if session.cache.capacity:
        session.start_static_decode()
    if compiled:
        forward = torch.compile(forward, dynamic=not session.cache.capacity)
    graph = None
    if cfg["num_beams"] > 1:
        yield from beam_search(session, cfg, ids, logits, stop, rng, eos, pad, steps)
        return
    live = torch.ones(ids.size(0), device=ids.device, dtype=torch.bool)
    endings = torch.tensor(eos, device=ids.device, dtype=torch.long)
    for i in range(steps):
        if stop.is_set():
            return
        scores = scores_for(logits, ids, cfg, eos, i)
        token = torch.multinomial(scores.softmax(-1), 1, generator=rng).flatten() if cfg["do_sample"] else scores.argmax(-1)
        token = torch.where(live, token, pad)
        ids = torch.cat((ids, token[:, None]), 1)
        yield "token", token
        live = live & ~torch.isin(token, endings)
        if i + 1 == steps or not live.any().item() or stop.is_set():
            break
        if graphs:
            if graph is None:
                with torch.cuda.device(token.device):
                    graph = torch.cuda.CUDAGraph()
                    graph_input = token[:, None].clone()
                    stream = torch.cuda.Stream()
                    stream.wait_stream(torch.cuda.current_stream())
                    with torch.cuda.stream(stream):
                        forward(graph_input)
                    torch.cuda.current_stream().wait_stream(stream)
                    with torch.cuda.graph(graph, stream=stream):
                        graph_output = forward(graph_input)
            graph_input.copy_(token[:, None])
            graph.replay()
            session.graph_replays += 1
            logits = graph_output
        else:
            logits = forward(token[:, None])
        if session.cache.cursor is not None:
            session.cache.cursor.add_(1)
    yield "final", ids


def beam_search(
    session: Session, cfg: dict, ids: torch.Tensor, logits: torch.Tensor, stop: Event, rng: torch.Generator | None, eos: list[int], pad: int, steps: int
) -> Iterator[tuple[str, torch.Tensor]]:
    beams = cfg["num_beams"]
    batch, width = ids.shape
    vocab = logits.size(1)
    device = ids.device
    rows = torch.arange(batch, device=device)[:, None]
    starts = rows * beams
    ids = ids.repeat_interleave(beams, 0)
    logits = logits.repeat_interleave(beams, 0)
    beam_scores = logits.new_full((batch, beams), -1e9, dtype=torch.float32)
    beam_scores[:, 0] = 0
    final_scores = torch.full_like(beam_scores, -float("inf"))
    final_ids = ids.new_full((batch, beams, width + steps), pad or (eos[0] if eos else pad))
    lengths = ids.new_zeros(batch, beams)
    done = torch.zeros(batch, 1, device=device, dtype=torch.bool)
    endings = ids.new_tensor(eos)
    penalty = cfg.get("length_penalty", 1.0)
    for i in range(steps):
        if stop.is_set():
            return
        scores = scores_for(logits.float().log_softmax(-1), ids, cfg, eos, i).reshape(batch, beams, vocab)
        scores = (scores + beam_scores[:, :, None]).flatten(1)
        count = min(scores.size(1), max(2, len(eos) + 1) * beams)
        if cfg["do_sample"]:
            candidates = torch.multinomial(scores.softmax(-1), count, generator=rng)
            best = scores.gather(1, candidates)
        else:
            best, candidates = scores.topk(count)
        parent = candidates // vocab + starts
        tokens = candidates % vocab
        finished = torch.isin(tokens, endings)
        if i + 1 == steps:
            finished = torch.ones_like(finished)
        eligible = finished[:, :beams] & ~done
        new_scores = (best[:, :beams] / (i + 1) ** penalty).masked_fill(~eligible, -float("inf"))
        final_scores, choice = torch.cat((final_scores, new_scores), 1).topk(beams)
        chosen_parent = parent[:, :beams]
        candidates_ids = torch.cat((ids[chosen_parent], tokens[:, :beams, None]), -1)
        length = width + i + 1
        old = final_ids[rows, choice.clamp_max(beams - 1)]
        new = choice >= beams
        src = (choice - beams).clamp_min(0)
        old[:, :, :length] = torch.where(new[:, :, None], candidates_ids[rows, src], old[:, :, :length])
        final_ids = old
        lengths = torch.where(new, length, lengths[rows, choice.clamp_max(beams - 1)])
        if i + 1 == steps:
            break
        beam_scores, order = best.masked_fill(finished, -1e9).topk(beams)
        selected = parent.gather(1, order).flatten()
        token = tokens.gather(1, order).reshape(-1, 1)
        ids = torch.cat((ids.index_select(0, selected), token), 1)
        done |= final_scores[:, -1:].isfinite() & ((cfg.get("early_stopping") is True) | (final_scores[:, -1:] >= beam_scores[:, :1] / (i + 1) ** penalty))
        if done.all().item():
            break
        # The image and prompt were evaluated once per item before expanding the beam.
        session.reorder(selected // beams if i == 0 else selected)
        logits = session.forward(token)
    yield "final", final_ids[:, 0, : lengths[:, 0].max().item()]
