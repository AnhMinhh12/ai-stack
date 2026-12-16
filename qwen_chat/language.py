"""Language hygiene guard for Qwen chat responses (prevent accidental CJK leakage)."""

from __future__ import annotations

import os
import re
from typing import Any

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_USER_CJK_SCRIPT_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_USER_CJK_INTENT_RE = re.compile(
    r"(?:tiếng\s+(?:trung|hoa|nhật|hàn)|tieng\s+(?:trung|hoa|nhat|han)|"
    r"chữ\s+hán|chu\s+han|hán\s+tự|han\s+tu|hanzi|pinyin|kanji|hiragana|katakana|hangul|"
    r"\b(?:chinese|mandarin|cantonese|japanese|korean)\b)",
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
                "(tiếng Trung) bị lẫn bằng từ tiếng Việt tự nhiên tương ứng. Giữ nguyên tuyệt đối cấu trúc Markdown, "
                "bảng, code, số liệu, ngày tháng, tên riêng và mọi mã trích dẫn như [1], [2]. "
                "Chỉ xuất lại văn bản đã sửa, không thêm lời giải thích."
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
