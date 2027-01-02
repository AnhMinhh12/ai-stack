"""Keep verified Office results at the end of the final Open WebUI message."""
import json
import os
import re

RESPONSE_MODE = {
    "type": "string",
    "enum": ["answer", "file_only"],
    "description": "Chọn file_only nếu chỉ cần bàn giao tệp, không cần trả lời gì khác ngoài xác nhận bằng tiếng Việt. Nếu cần giải thích, phân tích, trả lời thêm hoặc chưa rõ, chọn answer.",
}

_FORMAT_LABELS = {
    "xlsx": "Excel (.xlsx)",
    "docx": "Word (.docx)",
    "pptx": "PowerPoint (.pptx)",
    "pdf": "PDF (.pdf)",
    "csv": "CSV (.csv)",
}


def collect(files, name, result, meta=None):
    if name not in {"generate_report_file", "edit_office_file", "run_code", "analyze_attached_files"}:
        return
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except (ValueError, RecursionError):
            return
    if not isinstance(result, dict) or result.get("ok") is not True:
        return
    outputs = [result] if name in {"generate_report_file", "edit_office_file"} else result.get("outputs")
    if not isinstance(outputs, list):
        return
    for entry in outputs:
        if not isinstance(entry, dict) or entry.get("ok") is not True:
            continue
        url = str(entry.get("download_url", ""))
        filename = str(entry.get("filename", ""))
        if not re.fullmatch(r"/api/v1/files/[0-9a-f-]{36}/content", url):
            continue
        if not re.fullmatch(r"[\w .()-]+\.(?:pptx|xlsx|docx)", filename, re.I):
            continue
        files[url] = filename
        direct_file = (name == "run_code" and result.get("file_only") is True
                       and len(outputs) == 1 and not result.get("data_refs") and not result.get("truncated"))
        if isinstance(meta, dict) and (direct_file or name in {"generate_report_file", "edit_office_file"}):
            meta[url] = {
                "filename": filename,
                "format": str(entry.get("format") or "").lower(),
                "version": entry.get("version"),
                "slide_count": entry.get("slide_count"),
                "warning": entry.get("warning"),
                "file_only": direct_file or entry.get("file_only") is True,
                "page_count": entry.get("page_count"),
                "metric_checks": entry.get("metric_checks"),
                "visual_review": entry.get("visual_review"),
                "tool": name,
            }


def should_use_office_fast_summary(
    office_meta: dict,
    *,
    has_web_citations: bool = False,
    has_images: bool = False,
    has_format_constraint: bool = False,
) -> bool:
    """Return True when the verified Office result can be summarized deterministically without an extra LLM turn."""
    if os.getenv("QWEN_OFFICE_FAST_SUMMARY", "1").strip().lower() in ("0", "false", "off", "no"):
        return False
    if not office_meta or has_web_citations or has_images or has_format_constraint:
        return False
    return all(info.get("file_only") and not info.get("warning") for info in office_meta.values())


def render_office_fast_summary(office_meta: dict) -> str:
    """Build a concise, verified Vietnamese Markdown summary for generated/updated Office files."""
    if not office_meta:
        return ""
    items = list(office_meta.values())
    if len(items) == 1:
        info = items[0]
        action = "Đã cập nhật" if info.get("tool") == "edit_office_file" else "Đã tạo xong"
        fmt_label = _FORMAT_LABELS.get(info.get("format") or "", "tệp báo cáo")
        parts = [f"{action} tệp **{info['filename']}** ({fmt_label})."]
        details = []
        if info.get("version") and int(info["version"]) > 1:
            details.append(f"phiên bản v{info['version']}")
        if info.get("slide_count"):
            details.append(f"{info['slide_count']} slide")
        if info.get("page_count"):
            details.append(f"{info['page_count']} trang theo bản xem trước")
        if info.get("metric_checks"):
            details.append(f"đã đối chiếu {info['metric_checks']} chỉ số")
        vr = info.get("visual_review")
        if isinstance(vr, dict) and vr.get("ok"):
            details.append("đã kiểm tra bố cục hiển thị")
        if details:
            parts.append("Chi tiết: " + ", ".join(details) + ".")
        if info.get("warning"):
            parts.append(f"Lưu ý: {info['warning']}")
        return " ".join(parts)

    lines = ["Đã tạo xong các tệp báo cáo:"]
    for info in items:
        fmt_label = _FORMAT_LABELS.get(info.get("format") or "", "tệp")
        lines.append(f"- **{info['filename']}** ({fmt_label})")
    return "\n".join(lines)


def finalize(output, files, new_id, meta=None):
    if not files:
        return
    parts = [part for item in output if item.get("type") == "message"
             for part in (item.get("content") or []) if isinstance(part, dict) and part.get("type") == "output_text"]
    if not parts:
        parts.append({"type": "output_text", "text": ""})
        output.append({"type": "message", "id": new_id("msg"), "status": "completed",
                       "role": "assistant", "content": parts})
    links = []
    for url, filename in files.items():
        for part in parts:
            part["text"] = re.sub(r"!?\[[^\]\n]*\]\(" + re.escape(url) + r"\)", "", part["text"])
        warning = (meta or {}).get(url, {}).get("warning")
        if warning and not any(warning in part["text"] for part in parts):
            links.append(f"**Lưu ý:** {warning}")
        links.append(f"[Tải {filename}]({url})")
    parts[-1]["text"] = "\n\n".join(filter(None, [parts[-1]["text"].strip(), *links]))
