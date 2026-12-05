"""Optional image-model attention kernels. Use the model's SDPA adapter for masks and GQA."""

from collections.abc import Callable
from fnmatch import fnmatchcase
from typing import Any

import torch
from torch.nn import functional as F

from omokage.core.i18n import tr
from omokage.core.inference.request import Options


class AttentionKernel:
    def __init__(self, name: str, strict: bool, approximate: bool = True, backward: bool = False, self_test: bool = False) -> None:
        self.backward = backward
        self.self_test = self_test
        self.verified: set[tuple] = set()
        self.rejected: dict[tuple, str] = {}
        self.name = name
        self.strict = strict
        self.failures: dict[tuple, str] = {}
        self.notes: list[str] = []
        self.kernels: list[tuple[str, Any]] = []
        for candidate in ("sageattention", "xformers") if name == "fast" else (name,):
            try:
                if candidate == "sageattention" and approximate and not backward:
                    from sageattention import sageattn

                    self.kernels.append((candidate, sageattn))
                elif candidate == "xformers":
                    from xformers.ops import memory_efficient_attention

                    self.kernels.append((candidate, memory_efficient_attention))
            except (ImportError, OSError) as exc:
                self.notes.append(str(exc))

    def apply(self, q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, mask: torch.Tensor | None, scale: float | None, causal: bool) -> torch.Tensor | None:
        if self.name == "sdpa":
            return None
        backward = self.backward or (torch.is_grad_enabled() and (q.requires_grad or k.requires_grad or v.requires_grad))
        key = (backward, q.device, q.dtype, q.shape[-1], q.shape[1], k.shape[1], mask is None, causal, q.shape[-2] == k.shape[-2])
        if key not in self.failures:
            reason = tr("no compatible kernel for this device, dtype, mask or head layout")
            if q.is_cuda and q.dtype in (torch.float16, torch.bfloat16, torch.float32) and mask is None and q.shape[1] == k.shape[1] and (not causal or q.shape[-2] == k.shape[-2]):
                for name, kernel in self.kernels:
                    try:
                        if name == "sageattention" and backward:
                            continue
                        if self.self_test:
                            signature = (name, q.device, q.dtype, q.shape[-1], backward, causal)
                            if signature in self.rejected:
                                reason = self.rejected[signature]
                                continue
                            if signature not in self.verified:
                                try:
                                    self.check(name, kernel, q, backward, causal)
                                except AssertionError as exc:
                                    self.rejected[signature] = str(exc)
                                    raise
                                self.verified.add(signature)
                        return invoke(name, kernel, q, k, v, causal, scale)
                    except (AssertionError, ValueError, NotImplementedError, RuntimeError) as exc:
                        from omokage.runtime.compute import is_oom

                        if is_oom(exc):
                            raise
                        reason = str(exc)
            self.failures[key] = reason
            if reason not in self.notes:
                self.notes.append(reason)
        if self.strict:
            raise ValueError(f"{self.name}: {self.failures[key]}")
        return None

    def check(self, name: str, kernel: Any, query: torch.Tensor, backward: bool, causal: bool) -> None:
        with torch.inference_mode(False), torch.set_grad_enabled(backward):
            generator = torch.Generator(device=query.device).manual_seed(71)
            inputs = [torch.randn((1, 2, 32, query.shape[-1]), generator=generator, device=query.device, dtype=query.dtype).requires_grad_(backward) for _ in range(3)]
            output = invoke(name, kernel, *inputs, causal, None)
            from torch.nn.attention import SDPBackend, sdpa_kernel

            with sdpa_kernel(SDPBackend.MATH):
                reference = F.scaled_dot_product_attention(inputs[0], inputs[1], inputs[2], is_causal=causal)
            tolerance = 0.06 if name == "sageattention" else 0.015
            torch.testing.assert_close(output, reference, atol=tolerance, rtol=tolerance)
            if backward:
                actual = torch.autograd.grad(output.sum(), inputs)
                expected = torch.autograd.grad(reference.sum(), inputs)
                torch.testing.assert_close(actual, expected, atol=tolerance, rtol=tolerance)

    def native(self, q: torch.Tensor, k: torch.Tensor, v: torch.Tensor) -> torch.Tensor:
        output = self.apply(q, k, v, None, None, False)
        return F.scaled_dot_product_attention(q, k, v) if output is None else output


def invoke(name: str, kernel: Any, q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, causal: bool, scale: float | None) -> torch.Tensor:
    if name == "sageattention":
        return kernel(q, k, v, tensor_layout="HND", is_causal=causal, sm_scale=scale)
    from xformers.ops import LowerTriangularMask

    return kernel(q.transpose(1, 2), k.transpose(1, 2), v.transpose(1, 2), attn_bias=LowerTriangularMask() if causal else None, scale=scale).transpose(1, 2)


def site_kernels(options: Options) -> tuple[Callable[[str], AttentionKernel], list[str]]:
    default = options.attention if options.attention in ("fast", "xformers", "sageattention") else "sdpa"
    base = AttentionKernel(default, options.attention_strict, self_test=options.attention_self_test)
    rules = [
        (pattern, AttentionKernel(rule.backend, options.attention_strict, rule.approximate, rule.backward, options.attention_self_test))
        for pattern, rule in options.attention_sites.items()
    ]
    notes = base.notes
    for _, kernel in rules:
        notes.extend(kernel.notes)
        kernel.notes = notes

    def select(path: str) -> AttentionKernel:
        return next((kernel for pattern, kernel in reversed(rules) if fnmatchcase(path, pattern)), base)

    return select, notes
