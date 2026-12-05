"""Attention and vision encoder blocks shared by the caption architectures."""

from __future__ import annotations

from typing import Any

import torch
from torch.nn import functional as F

Tensor = torch.Tensor


def norm(x: Tensor, layer: Any, eps: float) -> Tensor:
    return F.layer_norm(x, (x.shape[-1],), layer.weight, layer.bias, eps)


def rms(x: Tensor, layer: Any, eps: float) -> Tensor:
    value = x.float()
    return (value * torch.rsqrt(value.square().mean(-1, keepdim=True) + eps)).to(layer.weight.dtype) * layer.weight


def activation(x: Tensor, name: str) -> Tensor:
    if name == "quick_gelu":
        return x * torch.sigmoid(1.702 * x)
    if name == "relu":
        return F.relu(x)
    if name == "silu":
        return F.silu(x)
    return F.gelu(x, approximate="tanh" if name in ("gelu_new", "gelu_pytorch_tanh", "gelu_fast") else "none")


def heads(x: Tensor, count: int) -> Tensor:
    return x.unflatten(-1, (count, -1)).transpose(1, 2)


def attend(site: Any, q: Tensor, k: Tensor, v: Tensor, mask: Tensor | None = None, scale: float | None = None, *, causal: bool = False, dropout: float = 0.0) -> Tensor:
    kernel = getattr(site, "omokage_kernel", None)
    flash = getattr(site, "flash_attention", None)
    if flash and mask is None:
        return flash(q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2), dropout_p=dropout, softmax_scale=scale, causal=causal).flatten(2)
    out = kernel.apply(q, k, v, mask, scale, causal) if kernel else None
    if out is None:
        if q.shape[1] != k.shape[1]:
            repeat = q.shape[1] // k.shape[1]
            k, v = k.repeat_interleave(repeat, dim=1), v.repeat_interleave(repeat, dim=1)
        if getattr(site, "eager", False):
            scores = (q @ k.transpose(-1, -2)) * (scale if scale is not None else q.size(-1) ** -0.5)
            if causal:
                mask = torch.ones(q.size(-2), k.size(-2), dtype=torch.bool, device=q.device).tril()
            if mask is not None:
                scores = scores.masked_fill(~mask, torch.finfo(scores.dtype).min) if mask.dtype == torch.bool else scores + mask
            out = F.dropout(scores.softmax(-1), dropout) @ v
        else:
            out = F.scaled_dot_product_attention(q, k, v, attn_mask=mask, scale=scale, is_causal=causal, dropout_p=dropout)
    return out.transpose(1, 2).flatten(2)


def vision_block(layer: Any, x: Tensor, count: int, eps: float, act: str) -> Tensor:
    a = layer.self_attn
    h = norm(x, layer.layer_norm1, eps)
    if hasattr(a, "qkv"):
        q, k, v = a.qkv(h).chunk(3, -1)
        project = a.projection
    else:
        q, k, v = a.q_proj(h), a.k_proj(h), a.v_proj(h)
        project = a.out_proj
    x = x + project(attend(a, heads(q, count), heads(k, count), heads(v, count)))
    return x + layer.mlp.fc2(activation(layer.mlp.fc1(norm(x, layer.layer_norm2, eps)), act))


def vision(model: Any, pixels: Tensor, cfg: dict, *, stop: int | None = None, smol: bool = False) -> Tensor:
    emb = model.embeddings
    patch = emb.patch_embedding
    x = F.conv2d(pixels, patch.weight, getattr(patch, "bias", None), stride=patch.weight.shape[-1]).flatten(2).transpose(1, 2)
    if hasattr(emb, "class_embedding"):
        x = torch.cat((emb.class_embedding.reshape(1, 1, -1).expand(x.shape[0], -1, -1), x), 1)
    pos = emb.position_embedding
    position = pos if isinstance(pos, Tensor) else pos.weight
    if smol:
        side = int(position.shape[0] ** 0.5)
        fraction = torch.arange(side, device=x.device, dtype=x.dtype) / side * (1 - 1e-6)
        ids = torch.bucketize(fraction, torch.arange(1 / side, 1.0, 1 / side, device=x.device), right=True)
        position = position[(ids[:, None] * side + ids).flatten()]
    x = x + position
    eps = cfg.get("layer_norm_eps", 1e-6)
    if hasattr(model, "pre_layrnorm"):
        x = norm(x, model.pre_layrnorm, eps)
    count = cfg.get("num_attention_heads", 16)
    act = cfg.get("hidden_act", "gelu_pytorch_tanh" if smol else "gelu")
    layers = model.encoder.layers
    end = len(layers) if stop is None else (len(layers) + 1 + stop if stop < 0 else stop)
    for i in range(end):
        x = layers[i](vision_block, x, count, eps, act)
    if stop is None:
        x = norm(x, model.post_layernorm, eps)
    return x
