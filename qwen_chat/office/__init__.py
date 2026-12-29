"""Local, reviewed Office skill instructions. No network or dynamic imports."""
import os
import re
from functools import lru_cache
from pathlib import Path

from qwen_chat.context import extract_latest_user_query
from qwen_chat.tool_selection import deck_layout_hint

_PATTERNS = {
    "slides": r"slides?|pptx?|powerpoint|trình chiếu|thuyết trình|báo cáo pp",
    "spreadsheet": r"excel|xlsx?|workbook|bảng tính|spreadsheet",
    "doc": r"word|docx?|văn bản word",
}


@lru_cache(maxsize=3)
def _instructions(name):
    if name not in _PATTERNS:
        raise ValueError(name)
    return (Path(__file__).parent / name / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[-1].strip()


def office_hint(messages, target=None):
    if os.getenv("QWEN_OFFICE_SKILLS", "1").lower() in {"0", "false", "off"}:
        return ""
    recent = [m for m in messages if m.get("role") == "user"][-3:]
    for msg in reversed(recent):
        query = extract_latest_user_query([msg])
        skills = [name for name, pattern in _PATTERNS.items() if re.search(rf"\b(?:{pattern})\b", query, re.I)]
        if skills:
            return (
                "\nChọn theme theo mục đích. Chỉ chọn htmp khi được yêu cầu dùng nhận diện HTMP. "
                "Khi tổng hoặc tỷ lệ lấy từ biểu đồ, liên kết trong summary, kpis.value hoặc nội dung: "
                "{{sum:1:1}} là tổng chuỗi 1 biểu đồ 1, {{ratio:1:1:2}} là tổng chuỗi 1 chia tổng chuỗi 2 "
                "trên biểu đồ 1, đã gồm dấu %. Đánh số từ 1. Giữ nguyên đơn vị của biểu đồ.\n"
            ) + "\n".join(_instructions(name) for name in skills) + (
                deck_layout_hint(target) if "slides" in skills else ""
            )
        if not re.search(r"\b(làm đi|tiếp|làm lại|chỉnh|đổi|sửa|thêm|bớt|rút|đẹp|sinh động|xuất lại|ok)\b", query, re.I):
            break
    return ""
