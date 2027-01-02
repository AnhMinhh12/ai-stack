"""Per-turn safeguards and context budget management for direct Qwen chat."""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Awaitable, Callable

from qwen_chat.context import extract_latest_user_query, select_relevant_excerpt

log = logging.getLogger(__name__)

_DEFAULT_MAX_MODEL_LEN = 32768
_RESERVED_OVERHEAD = 512
_TARGET_OUTPUT_TOKENS = 8192
_MIN_OUTPUT_TOKENS = 1024
_IMAGE_ESTIMATE_TOKENS = 4200


def max_model_len() -> int:
    raw = os.getenv("QWEN_MAX_MODEL_LEN", str(_DEFAULT_MAX_MODEL_LEN)).strip()
    if raw.isdecimal() and len(raw) <= 6:
        return max(8192, min(131072, int(raw)))
    return _DEFAULT_MAX_MODEL_LEN


def prompt_limit() -> int:
    limit = max_model_len()
    default_prompt = min(24000, max(12000, limit - _TARGET_OUTPUT_TOKENS - _RESERVED_OVERHEAD))
    raw = os.getenv("QWEN_MAX_TOOL_PROMPT_TOKENS", str(default_prompt)).strip()
    upper = max(12000, limit - 2048)
    return max(12000, min(upper, int(raw))) if raw.isdecimal() and len(raw) <= 6 else default_prompt


def max_output_tokens() -> int:
    raw = os.getenv("QWEN_MAX_OUTPUT_TOKENS", str(_TARGET_OUTPUT_TOKENS)).strip()
    if raw.isdecimal() and len(raw) <= 5:
        return max(2048, min(16384, int(raw)))
    return _TARGET_OUTPUT_TOKENS


def max_tool_iterations() -> int:
    raw = os.getenv("QWEN_MAX_TOOL_CALL_ITERATIONS", "6").strip()
    return max(1, min(12, int(raw))) if raw.isdecimal() and len(raw) <= 2 else 6


_OUTPUT_TOOL_NAMES = frozenset({"generate_report_file", "create_chart_image", "edit_office_file"})
_WEB_TOOL_NAMES = frozenset({"search_web", "fetch_url"})


def _tool_name(spec: Any) -> str:
    if not isinstance(spec, dict):
        return ""
    fn = spec.get("function")
    if isinstance(fn, dict) and fn.get("name"):
        return str(fn["name"])
    return str(spec.get("name") or "")


def prune_web_tools_keep_outputs(body: dict[str, Any]) -> bool:
    """Drop web-search tools while keeping report/chart/office output tools when present."""
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools:
        return False
    kept = [t for t in tools if _tool_name(t) in _OUTPUT_TOOL_NAMES]
    if not kept:
        return False
    body["tools"] = kept
    if isinstance(body.get("tool_choice"), dict):
        body["tool_choice"] = "auto"
    return True


def stop_tools(
    body: dict[str, Any],
    iteration: int,
    limit: int | None,
    web_rounds: int,
    repeated: bool,
    *,
    preserve_output_tools: bool = False,
) -> str | None:
    reason = None
    if repeated:
        reason = "repeat"
    elif limit is not None and iteration >= limit:
        reason = "rounds"
    elif web_rounds >= 3:
        reason = "web"
    if reason:
        if preserve_output_tools and reason in ("web", "repeat") and prune_web_tools_keep_outputs(body):
            return f"{reason}_web_only"
        body.pop("tools", None)
        body.pop("tool_choice", None)
    return reason


class ToolGuard:
    """Suppress duplicate independent reads and stalled error loops without cutting valid progress."""

    _TRACKED_TOOLS = frozenset(
        {
            "search_web",
            "fetch_url",
            "analyze_attached_files",
            "execute_code",
            "run_code",
            "query_chat_files",
            "view_file",
            "generate_report_file",
            "edit_office_file",
        }
    )

    def __init__(self) -> None:
        self.seen: set[tuple[str, str]] = set()
        self.repeated: bool = False
        self.failures: set[tuple[str, str]] = set()
        self.error_counts: dict[str, int] = {}
        self.code_runs: int = 0
        self.data_ready = False
        self.output_failed: bool = False

    def observe(self, name: str, result: Any, params: Any = None) -> None:
        parsed = result
        if isinstance(result, str):
            try:
                parsed = json.loads(result)
            except (ValueError, RecursionError):
                return
        if name in ("run_code", "analyze_attached_files"):
            self.code_runs += 1
            if isinstance(parsed, dict) and parsed.get("ok") is True and parsed.get("data_refs"):
                self.data_ready = True
            if isinstance(parsed, dict) and parsed.get("ok") and not parsed.get("data_refs") and any(
                isinstance(f, dict) and str(f.get("filename")).lower().endswith((".pptx", ".docx", ".xlsx", ".pdf", ".csv"))
                for f in parsed.get("outputs") or []
            ):
                # File already generated & saved successfully; present download link instead of rewriting.
                self.repeated = True
            elif self.code_runs >= 3:
                self.repeated = True
        if isinstance(parsed, dict) and parsed.get("error"):
            err_text = str(parsed["error"]).strip()
            self.error_counts[name] = self.error_counts.get(name, 0) + 1
            if name == "fetch_url":
                # Independent URLs may fail with timeout/403; only stop after 3 failed fetches
                # or a repeated identical URL error.
                params_key = json.dumps(params, sort_keys=True, ensure_ascii=False, default=str) if params else ""
                key = (name, f"{params_key}:{err_text}")
                if (params_key and key in self.failures) or self.error_counts[name] >= 3:
                    self.repeated = True
                self.failures.add(key)
            else:
                key = (name, err_text)
                if key in self.failures or self.error_counts[name] >= 3:
                    self.repeated = True
                    if name in _OUTPUT_TOOL_NAMES:
                        self.output_failed = True
                self.failures.add(key)

    def duplicate(self, name: str, params: Any) -> bool:
        if name not in self._TRACKED_TOOLS:
            return False
        key = (name, json.dumps(params, sort_keys=True, ensure_ascii=False, default=str))
        if key in self.seen:
            self.repeated = True
            return True
        self.seen.add(key)
        return False


_BINARY_OFFICE_EXT_RE = re.compile(r"\.(?:xlsx|xlsm|xls|docx|pptx|pdf|zip)$", re.I)


def _looks_like_corrupted_binary(text: str) -> bool:
    if not text:
        return False
    head = text[:2048]
    if head.startswith("PK\x03\x04") or "\x00" in head:
        return True
    if head.count("\ufffd") >= 8 and (head.count("\ufffd") / max(1, len(head))) >= 0.02:
        return True
    return False


def compact_sources(sources: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Preserve citation metadata, cap chunk sprawl, guard temp-chat binary blobs & raw STEP geometry."""
    max_chunks = 24
    total_budget = 24000
    raw_count = sum(len(s.get("document") or []) for s in sources)
    effective_count = max(1, min(raw_count, max_chunks))
    share = max(1000, total_budget // effective_count)
    remaining_chunks = max_chunks
    remaining_chars = total_budget
    result: list[dict[str, Any]] = []
    for source in sources:
        name = str((source.get("source") or {}).get("name") or "")
        docs: list[Any] = []
        for doc in (source.get("document") or [])[:remaining_chunks]:
            if remaining_chars <= 0:
                break
            remaining_chunks -= 1
            if re.search(r"\.(?:step|stp)$", name, re.I) or str(doc).lstrip().startswith("ISO-10303-21;"):
                doc = (
                    f"Tệp CAD STEP '{name or 'model.step'}' đã được lược bỏ dữ liệu hình học thô khỏi prompt. "
                    "KHÔNG suy đoán kích thước hay thể tích; hãy gọi run_code(mode='analyze', "
                    "code='import json; print(json.dumps(inspect_step(0), ensure_ascii=False, indent=2))') "
                    "để phân tích hình học chính xác bằng OpenCASCADE và dựng hình chiếu 4 góc."
                )
            elif isinstance(doc, str) and _BINARY_OFFICE_EXT_RE.search(name) and _looks_like_corrupted_binary(doc):
                doc = (
                    f"Tệp nhị phân '{name}' bị trình duyệt giải mã sai thành văn bản (thường xảy ra ở chế độ Chat tạm) "
                    "nên không thể đọc chính xác. KHÔNG suy đoán dữ liệu; hãy hướng dẫn người dùng tắt 'Chat tạm' "
                    "(dùng phiên chat thường) rồi đính kèm lại tệp để hệ thống phân tích chính xác."
                )
            elif isinstance(doc, str):
                chunk_cap = min(share, remaining_chars)
                doc = select_relevant_excerpt(doc, chunk_cap, query)
            if isinstance(doc, str):
                remaining_chars -= len(doc)
            docs.append(doc)
        if docs:
            item = {**source, "document": docs}
            if source.get("metadata"):
                item["metadata"] = source["metadata"][: len(docs)]
            result.append(item)
        if remaining_chunks <= 0 or remaining_chars <= 0:
            break
    return result


def estimate_payload_tokens(body: dict[str, Any]) -> int:
    """Fast conservative local token estimate for Vietnamese + code + multimodal + tools."""
    tokens = 64
    for msg in body.get("messages") or []:
        tokens += 8
        content = msg.get("content")
        if isinstance(content, str):
            tokens += max(1, len(content) // 2)
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = part.get("type")
                if ptype in ("image_url", "input_image"):
                    tokens += _IMAGE_ESTIMATE_TOKENS
                elif isinstance(part.get("text"), str):
                    tokens += max(1, len(part["text"]) // 2)
        if msg.get("tool_calls"):
            tokens += max(16, len(json.dumps(msg["tool_calls"], ensure_ascii=False, default=str)) // 3)
    if body.get("tools"):
        tokens += max(64, len(json.dumps(body["tools"], ensure_ascii=False, default=str)) // 3)
    return tokens


def _drop_oldest_turn(messages: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Drop the oldest complete conversation turn while preserving system prompts and the active turn."""
    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    # Synthetic user messages can follow tool results; keep their initiating turn intact.
    while len(users) > 1 and users[-1] > 0 and messages[users[-1] - 1].get("role") == "tool":
        users.pop()
    if len(users) <= 1:
        return None
    # Drop from users[0] up to users[1], keeping any system/developer messages before users[1].
    drop_end = users[1]
    prefix = [m for m in messages[:drop_end] if m.get("role") in ("system", "developer")]
    return prefix + messages[drop_end:]


def default_thinking_budget() -> int:
    raw = os.getenv("QWEN_DEFAULT_THINKING_BUDGET", "768").strip()
    if raw == "0":
        return 0
    return max(64, min(4096, int(raw))) if raw.isdecimal() and len(raw) <= 4 else 768


def output_tool_thinking_budget() -> int:
    raw = os.getenv("QWEN_OUTPUT_TOOL_THINKING_BUDGET", "128").strip()
    if raw == "0":
        return 0
    return max(64, min(1024, int(raw))) if raw.isdecimal() and len(raw) <= 4 else 128


def apply_output_tool_thinking_budget(
    body: dict[str, Any],
    *,
    after_tool_round: bool = False,
    last_round_ok: bool = True,
) -> bool:
    """Lower silent thinking budget when verified data is ready and only report/office generation remains."""
    if not after_tool_round or not last_round_ok:
        return False
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools:
        return False
    names = {_tool_name(t) for t in tools}
    if not (names & _OUTPUT_TOOL_NAMES):
        return False
    # Respect explicit caller reasoning_effort="none".
    opts = dict(body.get("chat_template_kwargs") or {})
    if opts.get("reasoning_effort") == "none":
        return False
    budget = output_tool_thinking_budget()
    if budget <= 0:
        opts["reasoning_effort"] = "none"
        body["chat_template_kwargs"] = opts
        body.pop("thinking_token_budget", None)
    else:
        existing = body.get("thinking_token_budget")
        body["thinking_token_budget"] = min(existing, budget) if isinstance(existing, int) and existing > 0 else budget
    return True


def apply_default_thinking_budget(body: dict[str, Any]) -> None:
    """Bound excessive silent reasoning on Qwen4 while respecting OpenAI-standard reasoning_effort."""
    if body.get("thinking_token_budget") is not None:
        return
    top_effort = body.get("reasoning_effort")
    if isinstance(top_effort, str) and top_effort.strip():
        norm = top_effort.strip().lower()
        mapped = "none" if norm in ("none", "off", "minimal") else norm
        opts = dict(body.get("chat_template_kwargs") or {})
        opts.setdefault("reasoning_effort", mapped)
        body["chat_template_kwargs"] = opts
        return
    opts = body.get("chat_template_kwargs")
    if isinstance(opts, dict) and opts.get("reasoning_effort") == "none":
        return
    budget = default_thinking_budget()
    if budget > 0:
        body["thinking_token_budget"] = budget


class ContextTooLong(ValueError):
    pass


async def fit_payload(
    body: dict[str, Any],
    measure: Callable[[dict[str, Any]], Awaitable[int]],
    *,
    fast_threshold: int = 0,
) -> tuple[int, bool]:
    """Ensure the final chat payload fits the model window with 2-tier measurement and FIFO compaction."""
    limit = max_model_len()
    messages = body["messages"] = [dict(m) for m in body["messages"]]
    query = extract_latest_user_query(messages)

    async def safe_measure(payload: dict[str, Any]) -> int:
        est = estimate_payload_tokens(payload)
        if fast_threshold > 0 and est < fast_threshold:
            return est
        try:
            return await measure(payload)
        except Exception as exc:
            log.warning("qwen_tokenize_fallback type=%s est=%s", type(exc).__name__, est)
            return est

    count = await safe_measure(body)
    stopped = False
    if body.get("tools") and count >= prompt_limit():
        body.pop("tools", None)
        body.pop("tool_choice", None)
        stopped = True
        count = await safe_measure(body)

    target = limit - _TARGET_OUTPUT_TOKENS - _RESERVED_OVERHEAD
    if count > target:
        results = [m for m in body["messages"] if m.get("role") == "tool" and isinstance(m.get("content"), str)]
        if results:
            share = min(2500, 12000 // len(results))
            for m in results:
                m["content"] = select_relevant_excerpt(m["content"], share, query)
            count = await safe_measure(body)

    # Drop oldest complete turns one by one (FIFO) instead of nuking the entire history at once.
    while count > target:
        trimmed = _drop_oldest_turn(body["messages"])
        if trimmed is None:
            break
        body["messages"] = trimmed
        count = await safe_measure(body)

    available = limit - count - _RESERVED_OVERHEAD
    if available < _MIN_OUTPUT_TOKENS:
        raise ContextTooLong("Nội dung còn quá dài sau khi rút gọn. Hãy chia nhỏ tài liệu hoặc gửi ít ảnh hơn.")
    field = "max_completion_tokens" if body.get("max_completion_tokens") else "max_tokens"
    cap = min(available, max_output_tokens())
    body[field] = min(body.get(field) or cap, cap)
    return count, stopped
