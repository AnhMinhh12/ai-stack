"""Context-aware builtin tool selection for Qwen chat.

Prunes irrelevant Open WebUI builtin tool schemas before sending them to
Qwen4-35B-A3B so each turn saves thousands of input tokens without losing
access to web, files, knowledge, history, code, image, or note tools when
actually needed.

Only filters tools already authorized by Open WebUI's permission checks.
Set env QWEN_TOOL_SELECTION_ENABLED=0 to bypass for instant rollback.
"""

from __future__ import annotations

import os
import re
from typing import Any

from qwen_chat.context import extract_latest_user_query

TOOL_GROUPS: dict[str, frozenset[str]] = {
    "web": frozenset({"search_web", "fetch_url"}),
    "time": frozenset({"get_current_timestamp", "calculate_timestamp"}),
    "files": frozenset({"list_chat_files", "grep_chat_files", "query_chat_files", "view_file"}),
    "knowledge": frozenset(
        {
            "list_knowledge",
            "list_knowledge_bases",
            "search_knowledge_bases",
            "search_knowledge_files",
            "grep_knowledge_files",
            "view_knowledge_file",
            "query_knowledge_files",
            "query_knowledge_bases",
            "view_skill",
        }
    ),
    "chats": frozenset({"search_chats", "view_chat"}),
    "memory": frozenset(
        {
            "list_memory_paths",
            "read_memory_path",
            "search_memories",
            "add_memory",
            "update_memory",
            "replace_memory_content",
            "delete_memory",
            "list_memories",
        }
    ),
    "code": frozenset({"execute_code"}),
    "image": frozenset({"generate_image", "edit_image"}),
    "notes": frozenset({"search_notes", "view_note", "write_note", "replace_note_content"}),
    "channels": frozenset(
        {"search_channels", "search_channel_messages", "view_channel_message", "view_channel_thread"}
    ),
    "calendar": frozenset(
        {"search_calendar_events", "create_calendar_event", "update_calendar_event", "delete_calendar_event"}
    ),
    "tasks": frozenset({"create_tasks", "update_task"}),
    "automations": frozenset(
        {"create_automation", "update_automation", "list_automations", "toggle_automation", "delete_automation"}
    ),
    "subagents": frozenset({"delegate_task", "timer"}),
    "notifications": frozenset({"notify"}),
    "user_input": frozenset({"ask_user"}),
}

_KNOWN_BUILTIN_TOOLS = frozenset().union(*TOOL_GROUPS.values())

_FILE_INTENT_RE = re.compile(
    r"\b(?:file|tệp|tài liệu đính kèm|excel|xlsx|csv|pdf|docx|word|pptx|attachment|đính kèm)\b",
    re.IGNORECASE,
)
_KNOWLEDGE_INTENT_RE = re.compile(
    r"\b(?:knowledge|kho tri thức|tài liệu công ty|quy trình|quy định|hướng dẫn nội bộ|chính sách công ty|sổ tay)\b",
    re.IGNORECASE,
)
_CHAT_HISTORY_INTENT_RE = re.compile(
    r"\b(?:hội thoại trước|cuộc trò chuyện trước|chat trước|đoạn chat cũ|lần trước mình|hôm qua mình hỏi|previous chat|earlier chat)\b",
    re.IGNORECASE,
)
_MEMORY_INTENT_RE = re.compile(
    r"\b(?:"
    r"ghi nhớ|nhớ giúp|nhớ nhé|lưu vào bộ nhớ|bộ nhớ của tôi|trí nhớ|quên đi|xóa nhớ|"
    r"bạn còn nhớ|có nhớ tôi|sở thích của tôi|lưu ý về tôi|lưu ý rằng tôi|từ nay hãy|lần sau hãy|"
    r"tôi làm ở|mình làm ở|tôi là nhân viên|tôi phụ trách|"
    r"memory|memories|remember that|don't forget|my preference"
    r")\b",
    re.IGNORECASE,
)
_NOTE_INTENT_RE = re.compile(r"\b(?:ghi chú|note|notes)\b", re.IGNORECASE)
_CALENDAR_INTENT_RE = re.compile(r"\b(?:lịch họp|lịch trình|calendar|sự kiện lịch)\b", re.IGNORECASE)
_CHANNEL_INTENT_RE = re.compile(r"\b(?:kênh chat|channel|tin nhắn kênh)\b", re.IGNORECASE)


_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".heic", ".heif", ".tiff", ".tif"})


def _is_image_file_entry(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    if str(item.get("type") or "").strip().lower() == "image":
        return True
    file_obj = item.get("file") if isinstance(item.get("file"), dict) else {}
    meta_obj = item.get("meta") if isinstance(item.get("meta"), dict) else {}
    file_meta = file_obj.get("meta") if isinstance(file_obj.get("meta"), dict) else {}
    content_type = str(
        item.get("content_type")
        or meta_obj.get("content_type")
        or file_obj.get("content_type")
        or file_meta.get("content_type")
        or ""
    ).strip().lower()
    if content_type:
        return content_type.startswith("image/")
    name = str(item.get("name") or file_obj.get("filename") or "").strip().lower()
    dot = name.rfind(".")
    return dot != -1 and name[dot:] in _IMAGE_EXTS


def has_attached_files(form_data: dict[str, Any] | None, metadata: dict[str, Any] | None) -> bool:
    """Detect files attached in the current turn or injected from earlier turns of the chat."""
    if metadata and metadata.get("files"):
        return True
    if form_data and form_data.get("files"):
        return True
    for msg in (form_data or {}).get("messages") or []:
        content = msg.get("content")
        if isinstance(content, str) and ("<file " in content or "<attached_file" in content):
            return True
    return False


def has_non_image_files(form_data: dict[str, Any] | None, metadata: dict[str, Any] | None) -> bool:
    """Detect non-image document/data files (skip image-only vision attachments)."""
    for container in (metadata, form_data):
        files = (container or {}).get("files") or []
        if any(not _is_image_file_entry(f) for f in files):
            return True
    for msg in (form_data or {}).get("messages") or []:
        content = msg.get("content")
        if isinstance(content, str) and ("<file " in content or "<attached_file" in content):
            return True
    return False


def select_qwen_builtin_tools(
    builtin_tools: dict[str, Any],
    *,
    query: str = "",
    features: dict[str, Any] | None = None,
    has_files: bool = False,
    has_data_files: bool | None = None,
    has_knowledge: bool = False,
    is_note_chat: bool = False,
) -> dict[str, Any]:
    """Return the subset of already-authorized builtin_tools relevant to this turn.

    Avoids regex-based hiding of web search so Qwen4 decides natively when external
    lookup is needed (including coding tasks that depend on external APIs or docs).
    """
    if os.environ.get("QWEN_TOOL_SELECTION_ENABLED", "1").strip().lower() in ("0", "false", "off", "no"):
        return builtin_tools

    features = features or {}
    text = (query or "").strip()
    use_data_files = has_files if has_data_files is None else has_data_files

    allowed_groups: set[str] = {"web"}

    if use_data_files or (_FILE_INTENT_RE.search(text) and not has_files):
        allowed_groups.add("files")
    if has_knowledge or _KNOWLEDGE_INTENT_RE.search(text):
        allowed_groups.add("knowledge")
    if _CHAT_HISTORY_INTENT_RE.search(text):
        allowed_groups.add("chats")
    if features.get("memory") and _MEMORY_INTENT_RE.search(text):
        allowed_groups.add("memory")
    if features.get("code_interpreter") or use_data_files:
        allowed_groups.add("code")
    if features.get("image_generation"):
        allowed_groups.add("image")
    if is_note_chat or _NOTE_INTENT_RE.search(text):
        allowed_groups.add("notes")
    if _CALENDAR_INTENT_RE.search(text):
        allowed_groups.add("calendar")
    if _CHANNEL_INTENT_RE.search(text):
        allowed_groups.add("channels")

    allowed_names = set().union(*(TOOL_GROUPS[g] for g in allowed_groups))

    selected: dict[str, Any] = {}
    for name, spec in builtin_tools.items():
        # Preserve any unknown/custom tools untouched; only prune known Open WebUI builtins.
        if name not in _KNOWN_BUILTIN_TOOLS or name in allowed_names:
            selected[name] = spec
    return selected


def configure_text_latency(body, *, has_files, has_knowledge):
    """Use Qwen4 direct decoding for text, respecting explicit inference options."""
    if has_files or has_knowledge or os.getenv("QWEN_FAST_TEXT", "1") != "1":
        return
    messages = body.get("messages") or []
    if any(isinstance(m.get("content"), list) for m in messages):
        return
    if "reasoning_effort" in body or "reasoning" in body or "thinking_token_budget" in body:
        return
    options = body.get("chat_template_kwargs") or {}
    if not isinstance(options, dict) or "enable_thinking" in options or "reasoning_effort" in options:
        return
    # Keep default reasoning on short multi-turn follow-ups that actually depend
    # on prior lookup/clarification (citations, tool turns, or an open question),
    # leaving casual short replies (e.g. "cảm ơn") on direct decoding.
    prev_assistant = next(
        (m for m in reversed(messages) if m.get("role") == "assistant"), None
    )
    if prev_assistant is not None:
        latest_user = ""
        for m in reversed(messages):
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                latest_user = m["content"].strip()
                break
        if latest_user and (len(latest_user) <= 80 or len(latest_user.split()) <= 10):
            prev_text = (prev_assistant.get("content") or "").strip() if isinstance(prev_assistant.get("content"), str) else ""
            has_tool_history = any(m.get("role") == "tool" or m.get("tool_calls") for m in messages)
            if has_tool_history or bool(re.search(r"\[\d+\]", prev_text)) or prev_text.endswith("?") or latest_user.endswith("?"):
                return
    body["chat_template_kwargs"] = {"reasoning_effort": "none", **options}
    return True


def restore_tool_reasoning(body):
    """Discard only the fast default injected for the initial text response."""
    options = dict(body.get("chat_template_kwargs") or {})
    if options.get("reasoning_effort") == "none":
        options.pop("reasoning_effort")
        if options:
            body["chat_template_kwargs"] = options
        else:
            body.pop("chat_template_kwargs", None)


_OUTPUT_INTENT_RE = re.compile(
    r"\b(?:(?<!đề )xuất|(?<!de )xuat|kết xuất|tải về|tải xuống|lưu (?:thành|ra|file|tệp)|"
    r"file\s+(?:word|excel|pdf|ppt|pptx|docx|xlsx|csv|python|py|zip)|"
    r"tệp\s+(?:word|excel|pdf|ppt|pptx|docx|xlsx|csv|python|py|zip)|"
    r"báo cáo|bao cao|bảng tính|(?:tạo|lập|soạn|viết)\s+(?:bản |bảng )?(?:excel|word)|"
    r"biểu đồ|bieu do|đồ thị|vẽ|trình chiếu|thuyết trình|slide[s]?|powerpoint|"
    r"pptx?|docx?|xlsx?|chart|graph|plot|report|export|download|spreadsheet|workbook)\b",
    re.IGNORECASE,
)


def offer_output_tools(messages, *, has_files=False):
    """Keep both output tools available for attachments and contextual requests."""
    if has_files or os.getenv("QWEN_TOOL_SELECTION_ENABLED", "1").lower() in ("0", "false", "off", "no"):
        return True
    recent = [m for m in messages if m.get("role") == "user"][-3:]
    for message in recent:
        text = extract_latest_user_query([message])
        if _OUTPUT_INTENT_RE.search(text):
            return True
    return False


def presentation_requested(messages):
    """Carry deck intent across short revision turns until another format wins."""
    recent = [m for m in messages if m.get("role") == "user"][-3:]
    for message in reversed(recent):
        query = extract_latest_user_query([message])
        if re.search(r"\b(slides?|pptx?|powerpoint|trình chiếu|thuyết trình)\b", query, re.I):
            return True
        if len(query) > 100 or re.search(r"\b(excel|xlsx|word|docx|pdf|csv|png)\b", query, re.I):
            break
    return False


def requested_slide_count(messages):
    """Look for an exact page count in a deck request or a short revision."""
    recent = [m for m in messages if m.get("role") == "user"][-3:]
    for message in reversed(recent):
        query = extract_latest_user_query([message])
        match = re.search(r"\b([1-9]\d{0,2})\s*(?:slides?|trang chiếu)\b", query, re.I)
        if match:
            if re.search(r"(?:[-–~]|khoảng|tầm|đến|tối đa|ít nhất|tối thiểu|từ)\s*$", query[:match.start()], re.I):
                return None
            return int(match[1])
        if not presentation_requested([message]) and (
            len(query) > 100 or re.search(r"\b(excel|xlsx|word|docx|pdf|csv|png)\b", query, re.I)
        ):
            break
        if presentation_requested([message]) and re.search(r"\b(tạo|lập|viết)\b", query, re.I):
            break
    return None


def deck_layout_hint(count):
    if not count:
        return ""
    charts = min(5, count // 4)
    kpi = int(count >= 5)
    sections = count - 1 - charts - kpi
    return (
        f" Tổng cộng đúng {count} slide KỂ CẢ bìa. Nếu phù hợp dữ liệu, dùng 1 bìa, "
        f"{kpi} trang KPI, chính xác {sections} phần tử sections, {charts} charts và 0 tables. "
        "Mỗi chart ghi after_section để xen giữa các mục liên quan. Nếu thêm bảng, bớt số mục tương ứng. "
        "Kế hoạch chưa nêu kỳ thì ưu tiên kỳ sắp tới. Tiêu đề ngắn, cụ thể, tránh khẩu hiệu. Đừng bịa dữ liệu thật."
    )
