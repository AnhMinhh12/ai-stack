"""Non-blocking Langfuse v2 HTTP ingestion tracer for the HTMP ERP/MES agent.

No external SDK required; uses httpx Basic Auth against /api/public/ingestion.
Never logs secrets, never exports raw ERP data rows, and never raises into user turns.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import os
from typing import Any
import uuid

_LOGGER = logging.getLogger(__name__)
_PENDING_TASKS: set[asyncio.Task] = set()
_REDACT_KEYS = frozenset({"password", "secret", "token", "dsn", "api_key", "authorization"})


def _iso_utc(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(tz=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _sanitize_args(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:25]:
            if str(k).lower() in _REDACT_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = _sanitize_args(v, depth + 1)
        return out
    if isinstance(value, list):
        return [_sanitize_args(item, depth + 1) for item in value[:20]]
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "..."
    return value


def _summarize_tool_result(res: Any) -> dict[str, Any]:
    if not isinstance(res, dict):
        return {"type": type(res).__name__}
    rows = res.get("rows")
    summary: dict[str, Any] = {
        "status": res.get("status"),
        "error": res.get("error"),
        "contract_id": res.get("contract_id"),
        "row_count": len(rows) if isinstance(rows, list) else None,
        "total_rows": res.get("total_rows"),
        "has_more": res.get("has_more"),
    }
    return {k: v for k, v in summary.items() if v is not None}


def langfuse_config() -> tuple[str, str, str] | None:
    """Return (host, public_key, secret_key) when Langfuse tracing is configured, else None."""
    pub = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    sec = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not (pub and sec):
        return None
    host = (os.getenv("LANGFUSE_HOST") or os.getenv("LANGFUSE_BASE_URL") or "http://langfuse-web:3000").strip().rstrip("/")
    return (host, pub, sec) if host else None


def build_langfuse_batch(
    *,
    question: str,
    result: dict[str, Any],
    user: dict[str, Any] | None,
    chat_id: str,
    model: str,
    started_epoch: float,
    ended_epoch: float,
    history_turns: int = 0,
    profile: str = "htmp-erp-agent-staging",
) -> dict[str, Any]:
    """Build a Langfuse v2 /api/public/ingestion batch payload without PII rows or secrets."""
    trace_id = str(uuid.uuid4())
    start_iso = _iso_utc(started_epoch)
    end_iso = _iso_utc(ended_epoch)
    latency_ms = max(0, int((ended_epoch - started_epoch) * 1000))

    user_id = None
    if isinstance(user, dict):
        user_id = str(user.get("email") or user.get("id") or "").strip() or None
    session_id = str(chat_id or "").strip() or None

    status = str(result.get("status") or "unknown")
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    verified = result.get("verified_results") if isinstance(result.get("verified_results"), list) else []

    tools = [str(v.get("tool") or "") for v in verified if isinstance(v, dict) and v.get("tool")]
    datasets = sorted({
        str((v.get("result") or {}).get("contract_id"))
        for v in verified
        if isinstance(v, dict) and isinstance(v.get("result"), dict) and (v.get("result") or {}).get("contract_id")
    })

    batch: list[dict[str, Any]] = [
        {
            "id": str(uuid.uuid4()),
            "type": "trace-create",
            "timestamp": start_iso,
            "body": {
                "id": trace_id,
                "name": "htmp-erp-agent",
                "timestamp": start_iso,
                "userId": user_id,
                "sessionId": session_id,
                "input": {
                    "question": str(question or "")[:1000],
                    "history_turns": int(history_turns),
                },
                "output": {
                    "status": status,
                    "answer": str(result.get("answer") or "")[:1000],
                },
                "tags": [profile, f"status:{status}"],
                "metadata": {
                    "model": model,
                    "latency_ms": latency_ms,
                    "rounds": metrics.get("rounds"),
                    "tool_errors": metrics.get("tool_errors"),
                    "tools": tools,
                    "datasets": datasets,
                },
            },
        },
        {
            "id": str(uuid.uuid4()),
            "type": "generation-create",
            "timestamp": end_iso,
            "body": {
                "id": str(uuid.uuid4()),
                "traceId": trace_id,
                "name": "erp-agent-loop",
                "model": model,
                "startTime": start_iso,
                "endTime": end_iso,
                "input": str(question or "")[:1000],
                "output": str(result.get("answer") or "")[:1000],
                "level": "ERROR" if status in ("error", "timeout", "configuration_error") else "DEFAULT",
                "metadata": {
                    "status": status,
                    "latency_ms": latency_ms,
                    "rounds": metrics.get("rounds"),
                    "tool_errors": metrics.get("tool_errors"),
                },
            },
        },
    ]

    for idx, item in enumerate(verified):
        if not isinstance(item, dict):
            continue
        res = item.get("result")
        is_err = isinstance(res, dict) and bool(res.get("error"))
        batch.append({
            "id": str(uuid.uuid4()),
            "type": "span-create",
            "timestamp": end_iso,
            "body": {
                "id": str(uuid.uuid4()),
                "traceId": trace_id,
                "name": f"tool:{item.get('tool') or f'step_{idx}'}",
                "startTime": start_iso,
                "endTime": end_iso,
                "input": _sanitize_args(item.get("arguments")),
                "output": _summarize_tool_result(res),
                "level": "ERROR" if is_err else "DEFAULT",
            },
        })

    return {"batch": batch}


async def emit_erp_trace(
    *,
    question: str,
    result: dict[str, Any],
    user: dict[str, Any] | None,
    chat_id: str,
    model: str,
    started_epoch: float,
    ended_epoch: float,
    history_turns: int = 0,
    transport: Any = None,
) -> bool:
    """Send a best-effort trace batch to Langfuse. Never raises."""
    cfg = langfuse_config()
    if not cfg:
        return False
    host, pub, sec = cfg
    payload = build_langfuse_batch(
        question=question,
        result=result,
        user=user,
        chat_id=chat_id,
        model=model,
        started_epoch=started_epoch,
        ended_epoch=ended_epoch,
        history_turns=history_turns,
    )
    try:
        import httpx
        client_kwargs: dict[str, Any] = {
            "base_url": host,
            "auth": (pub, sec),
            "timeout": 2.0,
            "follow_redirects": False,
            "trust_env": False,
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.post("/api/public/ingestion", json=payload)
            return 200 <= resp.status_code < 300
    except Exception as exc:
        _LOGGER.debug("Langfuse trace skipped: %s", exc.__class__.__name__)
        return False


def schedule_erp_trace(**kwargs: Any) -> asyncio.Task | None:
    """Fire-and-forget trace emission onto the running event loop (0 ms added to user reply)."""
    if not langfuse_config():
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    task = loop.create_task(emit_erp_trace(**kwargs))
    _PENDING_TASKS.add(task)
    task.add_done_callback(_PENDING_TASKS.discard)
    return task
