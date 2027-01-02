"""Scope numeric verification and presentation guidance to the current Qwen request."""
import re
from dataclasses import dataclass

_LIMIT = re.compile(
    r"\b(?:đúng|chính xác)\s+([1-9]|1\d)\s+câu\s*[,;.]?\s*mỗi câu\s+"
    r"(?:không quá|tối đa)\s+([1-9]\d?)\s+từ\b", re.I
)
_WORD_CAP = re.compile(
    r"\b(?:dưới|không quá|tối đa|ngắn gọn dưới)\s+([1-9]\d{1,3})\s+(?:từ|chữ)\b", re.I
)
_EXACT_LINE_WORDS = re.compile(
    r"\b(?:đúng|chính xác)\s+([1-9]\d?)\s+(?:từ|chữ)\b", re.I
)
_STICKY_SCOPE = re.compile(
    r"\b(?:mọi câu trả lời|mỗi câu trả lời|mọi phản hồi|mỗi phản hồi|từ giờ|từ nay|"
    r"luôn kết thúc|kết thúc mọi|cuối mỗi|cuối mọi|áp dụng cho mọi|cho tất cả các câu trả lời)\b",
    re.I,
)
_STICKY_RESET = re.compile(
    r"\b(?:bỏ quy tắc|hủy quy tắc|huỷ quy tắc|không cần kết thúc bằng|không áp dụng quy tắc|"
    r"bỏ giới hạn số từ|bỏ giới hạn số câu|trả lời bình thường|viết bình thường|ngừng áp dụng quy tắc)\b",
    re.I,
)


@dataclass(frozen=True)
class Constraints:
    hint: str = ""
    reason: bool = False


def _extract_sticky_format_hint(messages: list[dict] | None) -> str:
    """Carry forward conversation-wide word-count/sentence rules set in earlier user turns."""
    if not isinstance(messages, list) or len(messages) < 2:
        return ""
    user_texts: list[str] = []
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            user_texts.append(content.strip())
        elif isinstance(content, list):
            joined = " ".join(
                str(p.get("text") or "").strip()
                for p in content
                if isinstance(p, dict) and p.get("type") in ("text", "input_text")
            ).strip()
            if joined:
                user_texts.append(joined)
    # If the latest user turn explicitly resets/cancels prior rules, do not carry them forward.
    if user_texts and _STICKY_RESET.search(user_texts[-1]):
        return ""
    # Exclude the latest user turn (handled directly by constraints(query)).
    for prev in reversed(user_texts[:-1]):
        if _STICKY_RESET.search(prev):
            return ""
        if not _STICKY_SCOPE.search(prev):
            continue
        limit = _LIMIT.search(prev)
        if limit:
            count, maximum = map(int, limit.groups())
            return (
                f"Nhắc lại quy tắc xuyên suốt hội thoại: giữ đúng {count} câu, mỗi câu ≤ {maximum} từ "
                "(đếm từng từ tách theo khoảng trắng)."
            )
        exact = _EXACT_LINE_WORDS.search(prev)
        if exact:
            n = int(exact.group(1))
            return (
                f"Nhắc lại quy tắc xuyên suốt hội thoại: phần/dòng tóm tắt bị ràng buộc phải có ĐÚNG CHÍNH XÁC {n} từ "
                "(đếm từng từ tách theo khoảng trắng trước khi kết thúc, không thừa không thiếu dù chỉ 1 từ)."
            )
        word_cap = _WORD_CAP.search(prev)
        if word_cap:
            cap = int(word_cap.group(1))
            return f"Nhắc lại quy tắc xuyên suốt hội thoại: giữ độ dài dưới {cap} từ."
    return ""


def has_format_constraint(query: str, *, messages: list[dict] | None = None) -> bool:
    return bool(constraints(query, messages=messages).hint)


def constraints(query: str, *, messages: list[dict] | None = None) -> Constraints:
    text = (query or "").strip()
    request = text.split("\n", 1)[0]
    instructions = []
    limit = _LIMIT.search(request)
    word_cap = None if limit else _WORD_CAP.search(request)
    exact_words = None if (limit or word_cap) else _EXACT_LINE_WORDS.search(request)
    sticky_hint = (
        ""
        if (limit or word_cap or exact_words or _STICKY_RESET.search(text))
        else _extract_sticky_format_hint(messages)
    )
    if limit:
        count, maximum = map(int, limit.groups())
        instructions.append(
            f"Viết đúng {count} câu đơn ngắn, nhắm khoảng {max(1,maximum//2)} từ mỗi câu. "
            f"Đếm cả từ trong ngoặc và từ viết tắt, kiểm tra từng câu ≤ {maximum} từ. "
            "Không tiêu đề, liệt kê hay giải thích thêm."
        )
    elif word_cap:
        cap = int(word_cap.group(1))
        target = max(10, int(cap * 0.78))
        instructions.append(
            f"Giới hạn nghiêm ngặt tổng độ dài toàn bài (kể cả tiêu đề, lời chào và chữ ký) dưới {cap} từ; "
            f"nhắm khoảng {target} từ để chắc chắn không vượt trần."
        )
    elif exact_words:
        exact = int(exact_words.group(1))
        instructions.append(
            f"Đếm từng từ tách theo khoảng trắng cho dòng/đoạn bị ràng buộc để đạt chính xác đúng {exact} từ, không thừa không thiếu."
        )
    elif sticky_hint:
        instructions.append(sticky_hint)
    # Preserve default reasoning for numeric input. A number does not authorize
    # forcing a particular tool (translations and quotations can contain data).
    return Constraints(" ".join(instructions), bool(instructions) or any(c.isdecimal() for c in text))


_XML_WRAPPER = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)
_XML_FUNC = re.compile(r"<function=([\w.\-]+)>(.*?)</function>", re.S)
_XML_PARAM = re.compile(r"<parameter=([\w.\-]+)>(.*?)</parameter>", re.S)


def recover_qwen_xml_tool_calls(text: str, allowed_names: set[str], fallback=None) -> list[dict]:
    """Recover Qwen4 <tool_call><function=...><parameter=...></function></tool_call> wrappers."""
    if fallback is not None:
        existing = fallback(text, allowed_names)
        if existing:
            return existing
    if not isinstance(text, str) or "<function=" not in text or len(text) > 65_536:
        return []
    import json
    from uuid import uuid4

    blocks = list(_XML_WRAPPER.finditer(text))
    if blocks:
        cursor = 0
        inner_chunks = []
        for match in blocks:
            if text[cursor : match.start()].strip():
                return []
            inner_chunks.append(match.group(1))
            cursor = match.end()
        if text[cursor:].strip():
            return []
    else:
        inner_chunks = [text]

    calls: list[dict] = []
    for chunk in inner_chunks:
        cursor = 0
        for fn_match in _XML_FUNC.finditer(chunk):
            if chunk[cursor : fn_match.start()].strip():
                return []
            name, body = fn_match.group(1), fn_match.group(2)
            if name not in allowed_names:
                return []
            arguments: dict[str, object] = {}
            end = 0
            for param in _XML_PARAM.finditer(body):
                if body[end : param.start()].strip() or param.group(1) in arguments:
                    return []
                raw_val = param.group(2)
                if raw_val.startswith("\n"):
                    raw_val = raw_val[1:]
                if raw_val.endswith("\n"):
                    raw_val = raw_val[:-1]
                val: object = raw_val
                stripped = raw_val.strip()
                if stripped and stripped[0] in "{[\"" or stripped in ("true", "false", "null"):
                    try:
                        val = json.loads(stripped)
                    except ValueError:
                        val = raw_val
                arguments[param.group(1)] = val
                end = param.end()
            if body[end:].strip():
                return []
            calls.append(
                {
                    "id": f"call_{uuid4().hex[:24]}",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
                }
            )
            cursor = fn_match.end()
        if chunk[cursor:].strip():
            return []
    return calls
