"""Rotary language decoders and visual embeddings for the chat checkpoints."""

from __future__ import annotations

import math
from typing import Any

import torch
from torch.nn import functional as F

from omokage.engines.captions.language import Cache, causal_mask
from omokage.engines.captions.layers import Tensor, activation, attend, heads, norm, rms, vision


def frequencies(dim: int, theta: float, device: torch.device, rope: dict) -> Tensor:
    inv = theta ** (-torch.arange(0, dim, 2, device=device).float() / dim)
    if rope.get("rope_type") == "llama3":
        wave = 2 * math.pi / inv
        original, high, low = rope["original_max_position_embeddings"], rope["high_freq_factor"], rope["low_freq_factor"]
        smooth = ((original / wave - low) / (high - low)).clamp(0, 1)
        inv = inv * (smooth + (1 - smooth) / rope["factor"])
    return inv


def rotate(x: Tensor, cos: Tensor, sin: Tensor) -> Tensor:
    first, second = x.chunk(2, -1)
    return x * cos + torch.cat((-second, first), -1) * sin


def rotary(positions: Tensor, dim: int, cfg: dict, dtype: torch.dtype) -> tuple[Tensor, Tensor]:
    rope = cfg.get("rope_parameters") or cfg.get("rope_scaling") or {}
    inv = frequencies(dim, rope.get("rope_theta", cfg.get("rope_theta", 10000)), positions.device, rope)
    freq = positions.float().unsqueeze(-1) * inv
    if positions.ndim == 3:
        section = rope["mrope_section"]
        if rope.get("mrope_interleaved") or cfg.get("model_type") == "qwen3_vl_text":
            base = freq[0].clone()
            for i in (1, 2):
                sl = slice(i, section[i] * 3, 3)
                base[..., sl] = freq[i, ..., sl]
            freq = base
        else:
            freq = torch.cat([v[i] for i, v in enumerate(freq.split(section, -1))], -1)
    angle = torch.cat((freq, freq), -1).unsqueeze(1)
    return angle.cos().to(dtype), angle.sin().to(dtype)


def llama_block(layer: Any, x: Tensor, cfg: dict, trig: tuple[Tensor, Tensor], mask: Tensor | None, cache: Cache, i: int) -> Tensor:
    n = cfg["num_attention_heads"]
    a = layer.self_attn
    eps = cfg.get("rms_norm_eps", 1e-6)
    h = rms(x, layer.input_layernorm, eps)
    q = heads(a.q_proj(h), n)
    k, v = heads(a.k_proj(h), a.k_proj.weight.size(0) // q.size(-1)), heads(a.v_proj(h), a.v_proj.weight.size(0) // q.size(-1))
    if hasattr(a, "q_norm"):
        q, k = rms(q, a.q_norm, eps), rms(k, a.k_norm, eps)
    k, v = cache.append(i, rotate(k, *trig), v)
    x = x + a.o_proj(attend(a, rotate(q, *trig), k, v, mask, causal=mask is None and q.size(-2) > 1))
    h = rms(x, layer.post_attention_layernorm, eps)
    return x + layer.mlp.down_proj(F.silu(layer.mlp.gate_proj(h)) * layer.mlp.up_proj(h))


def llama_decode(model: Any, head: Any, x: Tensor, cfg: dict, pos: Tensor, mask: Tensor | None, cache: Cache, deep: list[Tensor], image_mask: Tensor | None) -> Tensor:
    causal = None
    if cache.cursor is not None:
        causal = cache.slots[None, :] <= cache.cursor
        if mask is not None:
            causal = causal & mask[:, None, None, :]
    elif mask is not None:
        causal = causal_mask(x, cache.offset)
        causal = mask[:, None, None, :] if causal is None else causal & mask[:, None, None, :]
    dim = model.layers[0].self_attn.q_proj.weight.shape[0] // cfg["num_attention_heads"]
    trig = rotary(pos, dim, cfg, x.dtype)
    for i, layer in enumerate(model.layers):
        x = layer(llama_block, x, cfg, trig, causal, cache, i)
        if i < len(deep):
            x[image_mask] += deep[i]
    if cache.cursor is None:
        cache.offset += x.size(1)
    return F.linear(rms(x[:, -1:], model.norm, cfg.get("rms_norm_eps", 1e-6)), head.weight)


def qvision_block(layer: Any, x: Tensor, cfg: dict, trig: tuple[Tensor, Tensor], windows: list[Tensor]) -> Tensor:
    eps = cfg.get("layer_norm_eps", 1e-6)
    normal = rms if not hasattr(layer.norm1, "bias") else norm
    h = normal(x, layer.norm1, eps)
    q, k, v = (heads(z, cfg.get("num_heads", 16)) for z in layer.attn.qkv(h).chunk(3, -1))
    q, k = rotate(q.float(), *trig).to(q.dtype), rotate(k.float(), *trig).to(k.dtype)
    if windows:
        out = torch.empty_like(h)
        for indices in windows:
            batch, length = indices.shape
            subset = [z[0, :, indices, :].permute(1, 0, 2, 3) for z in (q, k, v)]
            out[:, indices.reshape(-1)] = attend(layer.attn, subset[0], subset[1], subset[2]).reshape(1, batch * length, -1)
    else:
        out = attend(layer.attn, q, k, v)
    x = x + layer.attn.proj(out)
    h = normal(x, layer.norm2, eps)
    m = layer.mlp
    if hasattr(m, "gate_proj"):
        h = m.down_proj(F.silu(m.gate_proj(h)) * m.up_proj(h))
    elif hasattr(m, "fc1"):
        h = m.fc2(activation(m.fc1(h), cfg.get("hidden_act", "quick_gelu")))
    else:
        h = m.linear_fc2(activation(m.linear_fc1(h), cfg.get("hidden_act", "gelu_pytorch_tanh")))
    return x + h


def merge_visual(layer: Any, x: Tensor, merge: int, postshuffle: bool) -> Tensor:
    dim = x.size(-1) * merge**2
    if hasattr(layer, "ln_q"):
        normal = norm if hasattr(layer.ln_q, "bias") else rms
        h = normal(x, layer.ln_q, 1e-6).reshape(-1, dim)
        return layer.mlp[2](F.gelu(layer.mlp[0](h)))
    h = x.reshape(-1, dim) if postshuffle else x
    return layer.linear_fc2(F.gelu(layer.linear_fc1(norm(h, layer.norm, 1e-6).reshape(-1, dim))))


def qwen_vision(model: Any, pixels: Tensor, grid: tuple[int, int], cfg: dict) -> tuple[Tensor, list[Tensor]]:
    height, width = grid
    merge = cfg.get("spatial_merge_size", 2)
    patch = model.patch_embed.proj
    x = F.linear(pixels.reshape(height * width, -1), patch.weight.flatten(1), getattr(patch, "bias", None))[None]
    device = x.device

    def grouped(v: Tensor) -> Tensor:
        return v.reshape(height // merge, merge, width // merge, merge).transpose(1, 2).reshape(-1)

    row = grouped(torch.arange(height, device=device)[:, None].expand(height, width))
    col = grouped(torch.arange(width, device=device)[None, :].expand(height, width))
    dim = x.size(-1) // cfg.get("num_heads", 16)
    inv = frequencies(dim // 2, 10000, device, {})
    angle = torch.cat([row[:, None] * inv, col[:, None] * inv], -1).repeat(1, 2)[None, None]
    trig = angle.cos(), angle.sin()
    if hasattr(model, "pos_embed"):
        table = model.pos_embed.weight
        side = math.isqrt(table.size(0))
        # Checkpoint grid endpoints align with the learned corner embeddings.
        p = F.interpolate(table.T.reshape(1, -1, side, side).float(), size=grid, mode="bilinear", align_corners=True)
        x = x + p[0, :, row, col].T.to(x.dtype)
    windows = []
    if "window_size" in cfg:
        side = cfg["window_size"] // cfg["patch_size"]
        index = torch.arange(height * width).reshape(height // merge, width // merge, merge, merge).transpose(1, 2).reshape(height, width)
        sizes: dict[int, list[Tensor]] = {}
        for tile_row in index.split(side, 0):
            for tile in tile_row.split(side, 1):
                sizes.setdefault(tile.numel(), []).append(tile.flatten())
        windows = [torch.stack(tiles).to(device) for tiles in sizes.values()]
    deep = []
    taps = cfg.get("deepstack_visual_indexes", [])
    for i, block in enumerate(model.blocks):
        x = block(qvision_block, x, cfg, trig, [] if i in cfg.get("fullatt_block_indexes", []) else windows)
        if i in taps:
            deep.append(model.deepstack_merger_list[taps.index(i)](merge_visual, x, merge, True))
    return merge_visual(model.merger, x, merge, False), deep


def onevision_grid(h: int, w: int, gh: int, gw: int, side: int) -> tuple[int, int, int, int]:
    rows, cols = gh * side, gw * side
    if w / h > cols / rows:
        pad = (rows - int(round(h * cols / w, 7))) // 2
        return pad, 0, rows - 2 * pad, cols
    pad = (cols - int(round(w * rows / h, 7))) // 2
    return 0, pad, rows, cols - 2 * pad


def chat_visual(net: Any, pixels: Tensor, grid: tuple[int, int], size: tuple[int, int], cfg: dict) -> tuple[Tensor, list[Tensor]]:
    family = cfg["model_type"]
    base = net.model if hasattr(net, "model") and (hasattr(net.model, "visual") or hasattr(net.model, "vision_tower") or hasattr(net.model, "connector")) else net
    vc = cfg["vision_config"]
    if family.startswith("qwen"):
        return qwen_vision(base.visual, pixels, grid, vc)
    if family == "smolvlm":
        x = vision(base.vision_model, pixels, vc, smol=True)
        b, s, d = x.shape
        side = math.isqrt(s)
        m = cfg["scale_factor"]
        x = x.view(b, side, side // m, d * m).transpose(1, 2).reshape(b, side // m, side // m, d * m * m).transpose(1, 2)
        return base.connector.modality_projection.proj(x.flatten(0, 2)), []
    tower = getattr(base.vision_tower, "vision_model", base.vision_tower)
    x = vision(tower, pixels, vc, stop=cfg.get("vision_feature_layer", -2))
    if cfg.get("vision_feature_select_strategy", "default") == "default":
        x = x[:, 1:]
    proj = base.multi_modal_projector
    x = proj.linear_2(activation(proj.linear_1(x), cfg.get("projector_hidden_act", "gelu")))
    if family == "llava":
        return x.flatten(0, 1), []
    gh, gw = grid
    side = math.isqrt(x.shape[1])
    tiles = x[1:].reshape(gh, gw, side, side, -1).permute(4, 0, 2, 1, 3).reshape(-1, gh * side, gw * side)
    top, left, h, w = onevision_grid(*size, gh, gw, side)
    tiles = tiles[:, top : top + h, left : left + w]
    ratio = math.sqrt(h * w / (9 * side**2))
    if ratio > 1.1:
        tiles = F.interpolate(tiles[None], (int(h // ratio), int(w // ratio)), mode="bilinear")[0]
    tiles = torch.cat((tiles, base.image_newline[:, None, None].expand(-1, tiles.size(1), 1)), dim=2)
    return torch.cat((x[0], tiles.flatten(1).T)), []
