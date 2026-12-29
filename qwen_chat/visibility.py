"""Role-based trace visibility for Qwen chat.

Hides internal reasoning blocks and raw tool call INPUT/OUTPUT traces
(search_web / fetch_url JSON and red error icons) from non-admin users while
preserving the full trace for admins and keeping citations + final answers intact.

Set env QWEN_HIDE_TRACE_FOR_NON_ADMIN=0 to disable immediately.
"""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import urlsplit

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


def _status_for_tool_call(item: dict[str, Any], search_count: int) -> str:
    name = (item.get("name") or "").strip()
    if name == "search_web":
        return "Đang tìm thêm nguồn..." if search_count > 1 else "Đang tìm kiếm trên web..."
    if name == "fetch_url":
        raw_args = item.get("arguments")
        url = ""
        if isinstance(raw_args, str):
            try:
                url = (json.loads(raw_args).get("url") or "").strip()
            except ValueError:
                url = ""
        elif isinstance(raw_args, dict):
            url = (raw_args.get("url") or "").strip()
        if url:
            try:
                host = (urlsplit(url).hostname or "").removeprefix("www.")
                if host:
                    return f"Đang đọc {host}..."
            except ValueError:
                pass
        return "Đang đọc nội dung trang..."
    if name == "run_code":
        return "Đang chạy và kiểm thử mã..."
    if name == "edit_office_file":
        return "Đang xử lý phiên bản tài liệu..."
    if name in ("generate_report_file", "create_chart_image"):
        return "Đang tạo tệp kết quả..."
    return "Đang xử lý dữ liệu..."


def wrap_event_emitter_for_user(event_emitter, *, model_id: str | None, user_role: str | None):
    """Wrap Open WebUI's event_emitter so non-admin Qwen users see clean status + streaming answer.

    Remaps `output_index` of visible response events onto a dense 0-based sequence
    because `filter_output_for_user` removes hidden reasoning/tool items from `output`.
    Without remapping, the frontend ignores streamed deltas and dumps the whole message at `done`.
    """
    if not event_emitter or not should_hide_trace(model_id, user_role):
        return event_emitter

    status_active = False
    current_status = ""
    saw_tool = False
    search_count = 0
    seen_call_ids: set[str] = set()
    index_map: dict[int, int] = {}

    async def set_status(description: str):
        nonlocal status_active, current_status
        if status_active and current_status == description:
            return
        status_active = True
        current_status = description
        await event_emitter(
            {
                "type": "status",
                "data": {"description": description, "done": False},
            }
        )

    async def clear_status():
        nonlocal status_active, current_status
        if not status_active:
            return
        status_active = False
        current_status = ""
        await event_emitter(
            {
                "type": "status",
                "data": {"description": "", "done": True},
            }
        )

    def remap_index(data: dict[str, Any]) -> dict[str, Any]:
        raw_idx = data.get("output_index")
        if not isinstance(raw_idx, int):
            return data
        if raw_idx not in index_map:
            index_map[raw_idx] = len(index_map)
        mapped = index_map[raw_idx]
        if mapped == raw_idx:
            return data
        return {**data, "output_index": mapped}

    async def filtered_emitter(event: dict[str, Any]):
        nonlocal saw_tool, search_count
        if not isinstance(event, dict) or event.get("type") not in ("chat:completion", "response:completion"):
            return await event_emitter(event)

        data = event.get("data")
        if not isinstance(data, dict):
            return await event_emitter(event)

        if _is_hidden_delta(data):
            ev_type = data.get("type") or ""
            item = data.get("item") if isinstance(data.get("item"), dict) else None
            if item and item.get("type") == "function_call":
                saw_tool = True
                cid = str(item.get("call_id") or item.get("id") or "")
                if cid and cid not in seen_call_ids:
                    seen_call_ids.add(cid)
                    if item.get("name") == "search_web":
                        search_count += 1
                await set_status(_status_for_tool_call(item, search_count))
            elif ev_type.startswith("response.reasoning"):
                await set_status("Đang tổng hợp câu trả lời..." if saw_tool else "Đang phân tích câu hỏi...")
            elif not status_active:
                await set_status("Đang tra cứu và tổng hợp thông tin...")
            return None

        if isinstance(data.get("output"), list):
            raw_items = data["output"]
            latest_call = None
            has_hidden = False
            for item in raw_items:
                if isinstance(item, dict) and item.get("type") in _HIDDEN_ITEM_TYPES:
                    has_hidden = True
                    if item.get("type") == "function_call" and item.get("status") == "in_progress":
                        latest_call = item
            cleaned = filter_output_for_user(raw_items, hide_trace=True)
            if has_hidden and not data.get("done"):
                if latest_call is not None:
                    saw_tool = True
                    await set_status(_status_for_tool_call(latest_call, search_count))
                elif not status_active:
                    await set_status("Đang tra cứu và tổng hợp thông tin...")
            if data.get("done"):
                await clear_status()
            return await event_emitter({**event, "data": {**data, "output": cleaned}})

        ev_type = data.get("type")
        if isinstance(ev_type, str) and ev_type.startswith("response.output_text") and status_active:
            await clear_status()

        remapped = remap_index(data)
        if remapped is not data:
            return await event_emitter({**event, "data": remapped})
        return await event_emitter(event)

    return filtered_emitter
