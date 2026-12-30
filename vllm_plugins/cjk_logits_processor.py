"""Conditional vLLM V2 LogitsProcessor to block accidental CJK/Cyrillic tokens.

Activated per-request only when the caller passes `vllm_xargs={"block_cjk": 1}`
(or true/yes/on). Requests that omit the flag (e.g. ERP, Docs, or user prompts
explicitly asking about Chinese/Japanese/Korean/Russian) incur zero GPU work.

Import-light by design: `vllm` imports custom logits processors in the frontend
process inside `guard_cuda_initialization()`, so `torch` is imported lazily
inside runtime methods only.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from vllm.v1.worker.gpu.sample.logits_processor.interface import (
    LogitsContext,
    LogitsProcessor,
    LogitsProcRequestState,
)

if TYPE_CHECKING:
    from vllm.config import VllmConfig
    from vllm.sampling_params import SamplingParams

# CJK Unified Ideographs + Extension A + Compatibility Ideographs + Cyrillic
_BANNED_SCRIPT_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u0400-\u04ff]")


def _parse_block_cjk_flag(extra_args: dict[str, Any] | None) -> bool:
    if not isinstance(extra_args, dict):
        return False
    val = extra_args.get("block_cjk")
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "on")
    return False


def _collect_banned_token_ids(tokenizer: Any, vocab_size: int) -> list[int]:
    special_ids = set(getattr(tokenizer, "all_special_ids", None) or ())
    limit = min(len(tokenizer), vocab_size)
    banned: list[int] = []
    for tid in range(limit):
        if tid in special_ids:
            continue
        piece = tokenizer.decode([tid], skip_special_tokens=False)
        if piece and _BANNED_SCRIPT_RE.search(piece):
            banned.append(tid)
    return banned


class ConditionalCJKBlockerLogitsProcessor(LogitsProcessor):
    """Mask CJK/Cyrillic token logits to -inf for requests with vllm_xargs.block_cjk=1."""

    def __init__(self, vllm_config: VllmConfig, req_states: LogitsProcRequestState):
        import torch
        from transformers import AutoTokenizer

        model_cfg = vllm_config.model_config
        tokenizer_name = getattr(model_cfg, "tokenizer", None) or model_cfg.model
        tokenizer_rev = getattr(model_cfg, "tokenizer_revision", None) or getattr(
            model_cfg, "revision", None
        )
        trust_remote_code = bool(getattr(model_cfg, "trust_remote_code", False))

        tokenizer = AutoTokenizer.from_pretrained(
            tokenizer_name,
            revision=tokenizer_rev,
            trust_remote_code=trust_remote_code,
            local_files_only=True,
        )
        banned_ids = _collect_banned_token_ids(tokenizer, req_states.vocab_size)

        self._device = req_states.device
        self._max_num_reqs = req_states.max_num_reqs
        self._active_slots_cpu: list[bool] = [False] * self._max_num_reqs
        self._dirty: bool = False
        self._active_slots = torch.zeros(
            self._max_num_reqs, dtype=torch.bool, device=self._device
        )
        self._banned_mask = torch.zeros(
            req_states.vocab_size, dtype=torch.bool, device=self._device
        )
        if banned_ids:
            self._banned_mask[torch.tensor(banned_ids, dtype=torch.long, device=self._device)] = True
        self._has_banned = bool(banned_ids)

    @classmethod
    def validate_params(cls, sampling_params: SamplingParams) -> None:
        extra_args = getattr(sampling_params, "extra_args", None)
        if not isinstance(extra_args, dict) or "block_cjk" not in extra_args:
            return
        val = extra_args["block_cjk"]
        if not isinstance(val, (bool, int, float, str)):
            raise ValueError("vllm_xargs.block_cjk must be a boolean, integer, or string")

    def add_request(self, req_idx: int, sampling_params: SamplingParams) -> bool:
        enabled = self._has_banned and _parse_block_cjk_flag(
            getattr(sampling_params, "extra_args", None)
        )
        if self._active_slots_cpu[req_idx] != enabled:
            self._active_slots_cpu[req_idx] = enabled
            self._dirty = True
        return enabled

    def apply_staged_writes(self) -> None:
        if not self._dirty:
            return
        import torch

        self._active_slots.copy_(
            torch.tensor(self._active_slots_cpu, dtype=torch.bool),
            non_blocking=True,
        )
        self._dirty = False

    def apply(self, logits: Any, ctx: LogitsContext) -> Any:
        if not self._has_banned:
            return logits
        slots = ctx.idx_mapping_np
        active_count = 0
        for s in slots:
            if self._active_slots_cpu[int(s)]:
                active_count += 1
        if active_count == 0:
            return logits
        if active_count == len(slots):
            logits.masked_fill_(self._banned_mask.unsqueeze(0), float("-inf"))
            return logits
        row_mask = self._active_slots[ctx.expanded_idx_mapping]
        logits.masked_fill_(
            row_mask.unsqueeze(1) & self._banned_mask.unsqueeze(0),
            float("-inf"),
        )
        return logits
