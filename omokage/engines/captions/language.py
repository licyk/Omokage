"""Cached BERT, Q-Former, OPT and T5 blocks for image-to-text checkpoints."""

from __future__ import annotations

import math
from typing import Any

import torch
from torch.nn import functional as F

from omokage.engines.captions.layers import Tensor, activation, attend, heads, norm, rms


class Cache:
    def __init__(self, capacity: int = 0) -> None:
        self.capacity = capacity
        self.offset = 0
        self.cursor: Tensor | None = None
        self.slots: Tensor
        self.layers: dict[int, tuple[Tensor, Tensor]] = {}
        self.cross: dict[int, tuple[Tensor, Tensor]] = {}

    def append(self, layer: int, k: Tensor, v: Tensor) -> tuple[Tensor, Tensor]:
        if self.capacity:
            if layer not in self.layers:
                shape = (*k.shape[:2], self.capacity, k.size(-1))
                self.layers[layer] = (k.new_zeros(shape), v.new_zeros(shape))
            keys, values = self.layers[layer]
            if self.cursor is not None:
                keys.index_copy_(2, self.cursor, k)
                values.index_copy_(2, self.cursor, v)
                return keys, values
            end = self.offset + k.shape[2]
            keys[:, :, self.offset : end] = k
            values[:, :, self.offset : end] = v
            return keys[:, :, :end], values[:, :, :end]
        if layer in self.layers:
            old_k, old_v = self.layers[layer]
            k, v = torch.cat((old_k, k), 2), torch.cat((old_v, v), 2)
        self.layers[layer] = (k, v)
        return k, v

    def reorder(self, order: Tensor) -> None:
        for tables in (self.layers, self.cross):
            for i, (k, v) in tables.items():
                tables[i] = k.index_select(0, order), v.index_select(0, order)


def causal_mask(x: Tensor, offset: int, prefix: int = 0) -> Tensor | None:
    length = x.size(1)
    if length == 1:
        return None
    pos = torch.arange(offset + length, device=x.device)
    return (pos <= pos[offset:, None]) | (pos < prefix)


def bert_attention(
    module: Any, x: Tensor, kv: Tensor, n: int, eps: float, mask: Tensor | None, cache: Cache | None, i: int, cross: bool, dropout: float, attention_dropout: float
) -> Tensor:
    a = getattr(module, "self", None) or module.attention
    q = heads(a.query(x), n)
    if cross and cache and i in cache.cross:
        k, v = cache.cross[i]
    else:
        k, v = heads(a.key(kv), n), heads(a.value(kv), n)
        if cache:
            if cross:
                cache.cross[i] = (k, v)
            else:
                k, v = cache.append(i, k, v)
    h = module.output.dense(attend(a, q, k, v, mask, dropout=attention_dropout))
    return norm(x + F.dropout(h, dropout, module.training), module.output.LayerNorm, eps)


def bert_block(layer: Any, x: Tensor, visual: Tensor | None, cfg: dict, mask: Tensor | None, cache: Cache | None, index: int, query: bool) -> Tensor:
    eps, n = cfg.get("layer_norm_eps", 1e-12), cfg.get("num_attention_heads", 12)
    dropout = cfg.get("hidden_dropout_prob", 0.0)
    attention_dropout = cfg.get("attention_probs_dropout_prob", 0.0) if layer.training else 0.0
    x = bert_attention(layer.attention, x, x, n, eps, mask, cache, index, False, dropout, attention_dropout)
    if visual is not None and hasattr(layer, "crossattention"):
        x = bert_attention(layer.crossattention, x, visual, n, eps, None, cache, index, True, dropout, attention_dropout)
    inner, output = (layer.intermediate_query, layer.output_query) if query else (layer.intermediate, layer.output)
    h = output.dense(activation(inner.dense(x), cfg.get("hidden_act", "gelu")))
    return norm(x + F.dropout(h, dropout, layer.training), output.LayerNorm, eps)


def bert_decode(net: Any, ids: Tensor, visual: Tensor, cfg: dict, cache: Cache | None, offset: int, git: bool, padding: Tensor | None = None) -> Tensor:
    model = net.git if git else net.text_decoder.bert
    emb = model.embeddings
    pos = cache.cursor - (visual.size(1) if git else 0) if cache and cache.cursor is not None else torch.arange(offset, offset + ids.shape[1], device=ids.device)
    x = norm(emb.word_embeddings(ids) + emb.position_embeddings(pos), emb.LayerNorm, cfg.get("layer_norm_eps", 1e-12))
    prefix = 0
    if git and offset == 0:
        prefix = visual.size(1)
        x = torch.cat((visual, x), 1)
    mask = cache.slots[None, :] <= cache.cursor if cache and cache.cursor is not None else causal_mask(x, cache.offset if cache else 0, prefix)
    if padding is not None:
        mask = padding[:, None, None, :].bool() & (mask if mask is not None else True)
    for i, layer in enumerate(model.encoder.layer):
        x = layer(bert_block, x, None if git else visual, cfg, mask, cache, i, False)
    if cache and cache.cursor is None:
        cache.offset += x.size(1)
    if git:
        return net.output(x[:, prefix:])
    head = net.text_decoder.cls.predictions
    x = norm(activation(head.transform.dense(x), cfg.get("hidden_act", "gelu")), head.transform.LayerNorm, cfg.get("layer_norm_eps", 1e-12))
    weight = head.decoder.weight if hasattr(head, "decoder") and hasattr(head.decoder, "weight") else emb.word_embeddings.weight
    bias = getattr(head, "bias", None)
    if bias is None:
        bias = head.decoder.bias
    return F.linear(x, weight, bias)


def opt_block(layer: Any, x: Tensor, cfg: dict, mask: Tensor | None, cache: Cache, i: int) -> Tensor:
    eps, n = cfg.get("layer_norm_eps", 1e-5), cfg["num_attention_heads"]
    pre = cfg.get("do_layer_norm_before", True)
    h = norm(x, layer.self_attn_layer_norm, eps) if pre else x
    a = layer.self_attn
    k, v = cache.append(i, heads(a.k_proj(h), n), heads(a.v_proj(h), n))
    x = x + a.out_proj(attend(a, heads(a.q_proj(h), n), k, v, mask))
    if not pre:
        x = norm(x, layer.self_attn_layer_norm, eps)
    h = norm(x, layer.final_layer_norm, eps) if pre else x
    x = x + layer.fc2(activation(layer.fc1(h), cfg.get("activation_function", "relu")))
    return x if pre else norm(x, layer.final_layer_norm, eps)


def opt_decode(net: Any, x: Tensor, cfg: dict, cache: Cache) -> Tensor:
    model = net.language_model.model.decoder
    pos = cache.cursor + 2 if cache.cursor is not None else torch.arange(cache.offset + 2, cache.offset + x.size(1) + 2, device=x.device)
    mask = cache.slots[None, :] <= cache.cursor if cache.cursor is not None else causal_mask(x, cache.offset)
    if hasattr(model, "project_in"):
        x = model.project_in(x)
    x = x + model.embed_positions(pos)
    for i, layer in enumerate(model.layers):
        x = layer(opt_block, x, cfg, mask, cache, i)
    if cache.cursor is None:
        cache.offset += x.size(1)
    if hasattr(model, "final_layer_norm"):
        x = norm(x, model.final_layer_norm, cfg.get("layer_norm_eps", 1e-5))
    if hasattr(model, "project_out"):
        x = model.project_out(x)
    return F.linear(x, getattr(net.language_model, "lm_head", model.embed_tokens).weight)


def relative_bias(table: Any, query: Tensor, key: Tensor, cfg: dict, decoder: bool) -> Tensor:
    dist = key[None, :] - query[:, None]
    buckets = cfg.get("relative_attention_num_buckets", 32)
    if decoder:
        base, dist = 0, (-dist).clamp_min(0)
    else:
        buckets //= 2
        base, dist = (dist > 0).long() * buckets, dist.abs()
    exact = buckets // 2
    scaled = exact + (torch.log(dist.clamp_min(exact).float() / exact) / math.log(cfg.get("relative_attention_max_distance", 128) / exact) * (buckets - exact)).long()
    return F.embedding(base + torch.where(dist < exact, dist, scaled.clamp_max(buckets - 1)), table.weight.to(query.device)).permute(2, 0, 1).unsqueeze(0)


def t5_residual(x: Tensor, update: Tensor) -> Tensor:
    value = x + update
    if value.dtype == torch.float16:
        limit = torch.finfo(value.dtype).max
        bound = torch.where(value.isinf().any(), limit - 1000, limit)
        value = value.clamp(-bound, bound)
    return value


def t5_block(block: Any, x: Tensor, cfg: dict, bias: Tensor, visual: Tensor | None, cache: Cache | None, i: int) -> Tensor:
    eps, n = cfg.get("layer_norm_epsilon", 1e-6), cfg["num_heads"]
    layers = block.layer
    for j in range(len(layers) - 1):
        layer = layers[j]
        h = rms(x, layer.layer_norm, eps)
        a = layer.SelfAttention if j == 0 else layer.EncDecAttention
        source = h if j == 0 else visual
        if cache and j and i in cache.cross:
            k, v = cache.cross[i]
        else:
            k, v = heads(a.k(source), n), heads(a.v(source), n)
            if cache:
                if j:
                    cache.cross[i] = k, v
                else:
                    k, v = cache.append(i, k, v)
        x = t5_residual(x, a.o(attend(a, heads(a.q(h), n), k, v, bias if j == 0 else None, scale=1.0)))
    layer = layers[-1]
    h = rms(x, layer.layer_norm, eps)
    ff = layer.DenseReluDense
    h = activation(ff.wi_0(h), cfg.get("dense_act_fn", "gelu_new")) * ff.wi_1(h) if hasattr(ff, "wi_0") else F.relu(ff.wi(h))
    return t5_residual(x, ff.wo(h.to(ff.wo.weight.dtype)))


def t5_stack(stack: Any, x: Tensor, cfg: dict, memory: Tensor | None = None, cache: Cache | None = None) -> Tensor:
    offset = cache.offset if cache else 0
    static = cache is not None and cache.cursor is not None
    pos = cache.slots if static else torch.arange(offset + x.size(1), device=x.device)
    query = cache.cursor if static else pos[offset:]
    bias = relative_bias(stack.block[0].layer[0].SelfAttention.relative_attention_bias, query, pos, cfg, memory is not None)
    if memory is not None:
        bias = bias.masked_fill(pos > query[:, None], torch.finfo(x.dtype).min)
    for i, block in enumerate(stack.block):
        x = block(t5_block, x, cfg, bias, memory, cache, i)
    if cache and cache.cursor is None:
        cache.offset += x.size(1)
    return rms(x, stack.final_layer_norm, cfg.get("layer_norm_epsilon", 1e-6))
