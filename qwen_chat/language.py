"""Language hygiene guard for Qwen chat responses (prevent accidental CJK/Cyrillic leakage)."""

from __future__ import annotations

from difflib import SequenceMatcher
import os
import re
from typing import Any

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u0400-\u04ff]")
_USER_CJK_SCRIPT_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af\u0400-\u04ff]")
_USER_CJK_INTENT_RE = re.compile(
    r"(?:tiếng\s+(?:trung|hoa|nhật|hàn|nga)|tieng\s+(?:trung|hoa|nhat|han|nga)|"
    r"chữ\s+hán|chu\s+han|hán\s+tự|han\s+tu|hanzi|pinyin|kanji|hiragana|katakana|hangul|cyrillic|"
    r"\b(?:chinese|mandarin|cantonese|japanese|korean|russian)\b)",
    re.IGNORECASE,
)


def is_cjk_guard_enabled() -> bool:
    return os.environ.get("QWEN_CJK_GUARD_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "off",
        "no",
    )


def user_requests_cjk(user_text: str | None) -> bool:
    if not user_text:
        return False
    return bool(_USER_CJK_SCRIPT_RE.search(user_text) or _USER_CJK_INTENT_RE.search(user_text))


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return ""


def should_block_cjk_in_vllm(messages: list[dict[str, Any]] | None) -> bool:
    """Return True when vLLM should mask CJK/Cyrillic tokens for this Qwen turn."""
    if not is_cjk_guard_enabled():
        return False
    if not isinstance(messages, list):
        return False
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            return not user_requests_cjk(_extract_message_text(msg.get("content")))
    return False


def contains_cjk(text: str | None) -> bool:
    return bool(text and _CJK_CHAR_RE.search(text))


def has_unexpected_cjk(text: str | None, user_text: str | None) -> bool:
    if not is_cjk_guard_enabled():
        return False
    if not contains_cjk(text):
        return False
    return not user_requests_cjk(user_text)


def build_cjk_cleanup_messages(text: str) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "Bạn là biên tập viên tiếng Việt. Hãy sửa văn bản đầu vào bằng cách thay thế mọi từ hoặc cụm chữ Hán "
                "(tiếng Trung) hoặc chữ Nga (Cyrillic) bị lẫn bằng từ tiếng Việt tự nhiên tương ứng. Giữ nguyên tuyệt đối cấu trúc Markdown, "
                "bảng, code, số liệu, ngày tháng, tên riêng và mọi mã trích dẫn như [1], [2]. "
                "Giữ nguyên số dòng, thứ tự và mọi ký tự ngoài cụm chữ bị lẫn. Chỉ xuất lại văn bản đã sửa."
            ),
        },
        {"role": "user", "content": text},
    ]


def find_last_message_text(output: list[dict[str, Any]] | None) -> tuple[int, int, str] | None:
    if not isinstance(output, list):
        return None
    for idx in range(len(output) - 1, -1, -1):
        item = output[idx]
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for p_idx in range(len(content) - 1, -1, -1):
            part = content[p_idx]
            if isinstance(part, dict) and part.get("type") == "output_text":
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    return idx, p_idx, text
    return None


def accept_cleaned_text(original: str, candidate: str | None) -> str | None:
    if not isinstance(candidate, str):
        return None
    cleaned = candidate.strip()
    if not cleaned:
        return None
    if contains_cjk(cleaned):
        return None
    if len(cleaned) < max(10, int(len(original.strip()) * 0.5)):
        return None
    return cleaned


def clean_translated_glosses(text: str) -> str | None:
    """Use the existing quoted translation when it accounts for all Han text."""
    if "`" in text:
        return None
    cleaned = re.sub(
        r'\([\u4e00-\u9fff]+[ \t]+[-–—][ \t]+("[A-Za-zÀ-ỹ ]{2,100}"|“[A-Za-zÀ-ỹ ]{2,100}”)\)',
        r'(\1)', text,
    )
    return cleaned if cleaned != text and not contains_cjk(cleaned) else None


def _cleanup_parts(text: str) -> list[str]:
    """Split long prose at sentence boundaries without losing original separators."""
    parts = []
    for line in text.splitlines(keepends=True):
        if len(line) > 300 and contains_cjk(line) and not any(mark in line for mark in ("`", "|")):
            parts.extend(re.split(r"(?<=[.!?])(?=[ \t]+\S)", line))
        else:
            parts.append(line)
    return parts


def cleanup_input(text: str) -> str:
    """Send only affected sentences or short lines in document order."""
    return "\n".join(part.strip() for part in _cleanup_parts(text) if contains_cjk(part))


def merge_cleanup(original: str, candidate: str | None) -> str | None:
    """Reject misaligned edits and preserve unedited text and Markdown delimiters."""
    if not isinstance(candidate, str) or contains_cjk(candidate):
        return None
    lines = _cleanup_parts(original)
    affected = [idx for idx, line in enumerate(lines) if contains_cjk(line)]
    replacements = candidate.strip().splitlines()
    if not affected or len(replacements) != len(affected):
        return None
    for idx, replacement in zip(affected, replacements):
        old = lines[idx].strip()
        new = replacement.strip()
        # Only allow replacing the foreign-script spans (plus an optional adjacent parenthetical
        # Vietnamese gloss like "海军 (hải quân)" -> "hải quân"). Never accept extra
        # digits, URLs, citations or Markdown delimiters.
        chunks = re.split(r"[\u4e00-\u9fff\u0400-\u04ff]+(?:\s*\([^()\d|*\[\]{}:/#]{1,80}\))?", old)
        pattern = r"[A-Za-zÀ-ỹ\s'’(),;/-]{1,160}".join(re.escape(part) for part in chunks)
        if not new or (not re.fullmatch(pattern, new, re.IGNORECASE) and not _safe_prose_replacement(old, new)):
            return None
        lines[idx] = lines[idx].replace(old, new, 1)
    return "".join(lines)


def _safe_prose_replacement(old: str, new: str) -> bool:
    """Allow minor adjacent spacing/punctuation/case adjustments on plain prose when all invariants hold."""
    if not new or any(mark in old or mark in new for mark in ("|", "`")) or "://" in new.replace("://", "", old.count("://")):
        return False
    if old.count("**") != new.count("**") or old.count("[") != new.count("[") or old.count("]") != new.count("]"):
        return False
    if re.findall(r"\d+(?:[.,]\d+)*", old) != re.findall(r"\d+(?:[.,]\d+)*", new):
        return False
    if re.findall(r"\[\d+\]", old) != re.findall(r"\[\d+\]", new):
        return False
    if re.findall(r"https?://\S+", old) != re.findall(r"https?://\S+", new):
        return False
    old_plain = _CJK_CHAR_RE.sub("", old)
    if not (max(5, int(len(old_plain) * 0.7)) <= len(new) <= max(30, int(len(old_plain) * 1.45))):
        return False
    return SequenceMatcher(None, old_plain.casefold(), new.casefold()).ratio() >= 0.75
