"""Local, reviewed Office skill instructions. No network or dynamic imports."""
import os
import re
from functools import lru_cache
from pathlib import Path

from qwen_chat.context import extract_latest_user_query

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


def formats_for_messages(messages):
    """Optional skill hints. Never restrict tool availability or determine report parameters."""
    query = extract_latest_user_query(messages)
    return [name for name, pattern in _PATTERNS.items() if re.search(rf"\b(?:{pattern})\b", query, re.I)]


def office_hint(messages):
    if os.getenv("QWEN_OFFICE_SKILLS", "1").lower() in {"0", "false", "off"}:
        return ""
    skills = formats_for_messages(messages)
    if not skills:
        return ""
    extra_layout = ""
    if "slides" in skills:
        extra_layout += deck_layout_hint(requested_slide_count(messages))
    if "doc" in skills:
        extra_layout += doc_layout_hint(requested_doc_page_count(messages))
    return (
        "\nChọn theme theo mục đích. Chỉ chọn htmp khi được yêu cầu dùng nhận diện HTMP. "
        "Khi tổng hoặc tỷ lệ lấy từ biểu đồ, liên kết trong summary, kpis.value hoặc nội dung: "
        "{{sum:1:1}} là tổng chuỗi 1 biểu đồ 1, {{ratio:1:1:2}} là tổng chuỗi 1 chia tổng chuỗi 2 "
        "trên biểu đồ 1, đã gồm dấu %. Đánh số từ 1. Giữ nguyên đơn vị của biểu đồ.\n"
    ) + "\n".join(_instructions(name) for name in skills) + extra_layout


def _layout_count(messages, kind):
    """Only suggest a count from the current request for the matching format."""
    if formats_for_messages(messages) != [kind]:
        return None
    query = extract_latest_user_query(messages)
    unit = r"(?:slides?|trang chiếu)" if kind == "slides" else "trang"
    matches = list(re.finditer(rf"\b([1-9]\d?)\s*{unit}\b", query, re.I))
    if len(matches) != 1:
        return None
    match = matches[0]
    if re.search(r"(?:[-–~]|khoảng|tầm|đến|tối đa|ít nhất|tối thiểu|từ)\s*$", query[:match.start()], re.I):
        return None
    count = int(match[1])
    return count if 2 <= count <= 60 else None


def requested_slide_count(messages):
    return _layout_count(messages, "slides")


def requested_doc_page_count(messages):
    return _layout_count(messages, "doc")


def doc_layout_hint(pages):
    if not pages or pages < 2:
        return ""
    min_sections = max(3, pages)
    if pages >= 4 and os.getenv("QWEN_DECK_PARALLEL", "1").strip().lower() not in {"0", "false", "off", "no"}:
        return (
            f" Yêu cầu đúng {pages} trang A4 khi kết xuất Word. "
            f"BẮT BUỘC với báo cáo Word từ 4 trang trở lên: truyền tối thiểu {min_sections} mục sections ở dạng dàn ý gọn "
            "(mỗi mục chỉ 1 heading cụ thể, paragraphs=[], và 1 bullet tóm ý chính <= 15 từ); "
            "hệ thống sẽ tự mở rộng chi tiết song song để phủ trọn số trang. "
            "Tập trung làm chuẩn kpis, bảng số liệu (tables) và 2–3 biểu đồ (charts) gắn đúng số liệu."
        )
    return (
        f" Yêu cầu đúng {pages} trang A4 khi kết xuất Word. "
        f"Cần trình bày đủ độ sâu để phủ trọn {pages} trang (tối thiểu {min_sections} mục sections, "
        "mỗi mục gồm 2–3 đoạn diễn giải cụ thể có số liệu đối chiếu và 3–4 gạch đầu dòng hành động, "
        "kèm bảng số liệu và 2–3 biểu đồ nếu dữ liệu phù hợp); tránh viết quá ngắn làm hụt số trang."
    )


def deck_layout_hint(count):
    if not count or count < 2:
        return ""
    charts = min(5, count // 4)
    kpi = int(count >= 5)
    sections = count - 1 - charts - kpi
    outline_note = ""
    if count >= 8 and os.getenv("QWEN_DECK_PARALLEL", "1").strip().lower() not in {"0", "false", "off", "no"}:
        outline_note = (
            " BẮT BUỘC với bài từ 8 slide trở lên: truyền sections ở dạng dàn ý gọn "
            "(mỗi mục chỉ 1 heading cụ thể KHÔNG đánh số đầu dòng, paragraphs=[], và 1 bullet tóm ý chính <= 15 từ); "
            "hệ thống sẽ tự mở rộng chi tiết song song đồng nhất 100% cho mọi slide. "
            "Tập trung làm chuẩn kpis, charts và đủ đúng số mục sections."
        )
    return (
        f" Tổng cộng đúng {count} slide KỂ CẢ bìa. Nếu phù hợp dữ liệu, dùng 1 bìa, "
        f"{kpi} trang KPI, chính xác {sections} phần tử sections, {charts} charts và 0 tables. "
        "Mỗi chart ghi after_section để xen giữa các mục liên quan. Nếu thêm bảng, bớt số mục tương ứng. "
        "Tiêu đề ngắn, cụ thể, tránh khẩu hiệu. Đừng bịa dữ liệu thật."
        + outline_note
    )
