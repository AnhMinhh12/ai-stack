"""Role-based trace visibility for Qwen chat.

Hides internal reasoning blocks and raw tool call INPUT/OUTPUT traces
(search_web / fetch_url JSON and red error icons) from non-admin users while
preserving the full trace for admins and keeping citations + final answers intact.

Set env QWEN_HIDE_TRACE_FOR_NON_ADMIN=0 to disable immediately.
"""

from __future__ import annotations

import os
from typing import Any

QWEN_MODEL_ID = "qwen4-35b-a3b"
_HIDDEN_ITEM_TYPES = frozenset({"reasoning", "function_call", "function_call_output"})


def should_hide_trace(model_id: str | None, user_role: str | None) -> bool:
    """Return True when detailed thinking/tool traces should be hidden from UI."""
    if os.environ.get("QWEN_HIDE_TRACE_FOR_NON_ADMIN", "1").strip().lower() in ("0", "false", "off", "no"):
        return False
    return model_id == QWEN_MODEL_ID and (user_role or "") != "admin"


def filter_output_for_user(items: list[dict[str, Any]] | None, *, hide_trace: bool) -> list[dict[str, Any]]:
    """Strip internal reasoning and tool call items when hide_trace is True."""
    if not items or not hide_trace:
        return items or []
    return [
        item
        for item in items
        if not (isinstance(item, dict) and item.get("type") in _HIDDEN_ITEM_TYPES)
    ]


def _is_hidden_delta(data: dict[str, Any]) -> bool:
    ev_type = data.get("type")
    if not isinstance(ev_type, str):
        return False
    if ev_type.startswith(("response.reasoning", "response.function_call")):
        return True
    if ev_type in ("response.output_item.added", "response.output_item.done"):
        item = data.get("item")
        if isinstance(item, dict) and item.get("type") in _HIDDEN_ITEM_TYPES:
            return True
    return False


def wrap_event_emitter_for_user(event_emitter, *, model_id: str | None, user_role: str | None):
    """Wrap Open WebUI's event_emitter so non-admin Qwen users see clean status + answer."""
    if not event_emitter or not should_hide_trace(model_id, user_role):
        return event_emitter

    status_active = False

    async def filtered_emitter(event: dict[str, Any]):
        nonlocal status_active
        if not isinstance(event, dict) or event.get("type") not in ("chat:completion", "response:completion"):
            return await event_emitter(event)

        data = event.get("data")
        if not isinstance(data, dict):
            return await event_emitter(event)

        if _is_hidden_delta(data):
            if not status_active:
                status_active = True
                await event_emitter(
                    {
                        "type": "status",
                        "data": {
                            "description": "Đang tra cứu và tổng hợp thông tin...",
                            "done": False,
                        },
                    }
                )
            return None

        if isinstance(data.get("output"), list):
            raw_items = data["output"]
            has_hidden = any(
                isinstance(item, dict) and item.get("type") in _HIDDEN_ITEM_TYPES
                for item in raw_items
            )
            cleaned = filter_output_for_user(raw_items, hide_trace=True)
            if has_hidden and not data.get("done") and not status_active:
                status_active = True
                await event_emitter(
                    {
                        "type": "status",
                        "data": {
                            "description": "Đang tra cứu và tổng hợp thông tin...",
                            "done": False,
                        },
                    }
                )
            if data.get("done") and status_active:
                status_active = False
                await event_emitter(
                    {
                        "type": "status",
                        "data": {"description": "", "done": True},
                    }
                )
            return await event_emitter({**event, "data": {**data, "output": cleaned}})

        ev_type = data.get("type")
        if isinstance(ev_type, str) and ev_type.startswith("response.output_text") and status_active:
            status_active = False
            await event_emitter(
                {
                    "type": "status",
                    "data": {"description": "", "done": True},
                }
            )

        return await event_emitter(event)

    return filtered_emitter
