"""Generate downloadable business report files (.xlsx, .docx, .pdf, .pptx, .csv) and chart PNGs."""

from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import io
import os
import re
import uuid
from pathlib import Path
from typing import Any

_SUPPORTED_FORMATS = frozenset({"xlsx", "docx", "pdf", "pptx", "csv"})
_MIME_BY_FORMAT = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "csv": "text/csv; charset=utf-8",
    "png": "image/png",
}

_FONT_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
_FONT_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)

_CHART_PALETTE = [
    (31, 78, 120),
    (46, 134, 171),
    (241, 143, 1),
    (42, 157, 143),
    (199, 62, 29),
    (108, 91, 123),
    (69, 123, 157),
    (231, 111, 81),
]


def is_report_files_enabled() -> bool:
    return os.environ.get("QWEN_REPORT_FILES_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "off",
        "no",
    )


def _find_font(candidates: tuple[str, ...]) -> str | None:
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _sanitize_filename(filename: str | None, fmt: str, default_stem: str = "bao-cao") -> str:
    raw = (filename or "").strip()
    if raw:
        raw = Path(raw).name
    stem = Path(raw).stem if raw else default_stem
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", stem).strip("-._") or default_stem
    return f"{stem[:80]}.{fmt}"


_FORMAT_ALIASES = {"ppt": "pptx", "powerpoint": "pptx", "doc": "docx", "word": "docx", "xls": "xlsx", "excel": "xlsx"}


def _normalize_format(fmt: str | None, filename: str | None) -> str:
    if isinstance(fmt, str) and fmt.strip():
        cand = fmt.strip().lower().lstrip(".")
        cand = _FORMAT_ALIASES.get(cand, cand)
        if cand in _SUPPORTED_FORMATS:
            return cand
    if isinstance(filename, str) and "." in filename:
        ext = Path(filename).suffix.lower().lstrip(".")
        ext = _FORMAT_ALIASES.get(ext, ext)
        if ext in _SUPPORTED_FORMATS:
            return ext
    return "xlsx"


def _normalize_tables(tables: Any) -> list[dict[str, Any]]:
    if not isinstance(tables, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, tbl in enumerate(tables):
        if not isinstance(tbl, dict):
            continue
        headers = [str(h) for h in (tbl.get("headers") or [])]
        rows = [
            [("" if cell is None else cell) for cell in row]
            for row in (tbl.get("rows") or [])
            if isinstance(row, list)
        ]
        if not headers and rows:
            headers = [f"Cột {i + 1}" for i in range(len(rows[0]))]
        if headers or rows:
            out.append(
                {
                    "title": str(tbl.get("title") or f"Bảng {idx + 1}").strip(),
                    "headers": headers,
                    "rows": rows,
                }
            )
    return out


def _normalize_sections(sections: Any) -> list[dict[str, Any]]:
    if not isinstance(sections, list):
        return []
    out: list[dict[str, Any]] = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        heading = str(sec.get("heading") or "").strip()
        paragraphs = [str(p).strip() for p in (sec.get("paragraphs") or []) if str(p).strip()]
        bullets = [str(b).strip() for b in (sec.get("bullets") or []) if str(b).strip()]
        if heading or paragraphs or bullets:
            out.append({"heading": heading, "paragraphs": paragraphs, "bullets": bullets})
    return out


def _build_xlsx(title: str, summary: str, sections: list[dict], tables: list[dict]) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    title_font = Font(name="Arial", size=14, bold=True, color="1F4E78")
    sub_font = Font(name="Arial", size=11, bold=True, color="1F4E78")
    body_font = Font(name="Arial", size=10)
    thin = Side(border_style="thin", color="D0D7DE")
    cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def _auto_fit(ws) -> None:
        for col_idx in range(1, ws.max_column + 1):
            max_len = 10
            for row_idx in range(1, ws.max_row + 1):
                val = ws.cell(row=row_idx, column=col_idx).value
                if val is not None:
                    max_len = max(max_len, min(48, len(str(val)) + 3))
            ws.column_dimensions[get_column_letter(col_idx)].width = max_len

    ws_main = wb.active
    ws_main.title = "Tong_quan"
    r = 1
    ws_main.cell(row=r, column=1, value=title).font = title_font
    r += 1
    ws_main.cell(row=r, column=1, value=f"Ngày tạo: {_dt.datetime.now().strftime('%d/%m/%Y %H:%M')}").font = Font(
        name="Arial", size=9, italic=True, color="555555"
    )
    r += 2
    if summary:
        ws_main.cell(row=r, column=1, value="Tóm tắt").font = sub_font
        r += 1
        ws_main.cell(row=r, column=1, value=summary).font = body_font
        ws_main.cell(row=r, column=1).alignment = Alignment(wrap_text=True)
        r += 2

    for sec in sections:
        if sec["heading"]:
            ws_main.cell(row=r, column=1, value=sec["heading"]).font = sub_font
            r += 1
        for para in sec["paragraphs"]:
            ws_main.cell(row=r, column=1, value=para).font = body_font
            r += 1
        for bul in sec["bullets"]:
            ws_main.cell(row=r, column=1, value=f"• {bul}").font = body_font
            r += 1
        r += 1

    # Put single table right on main sheet if no sections, else create dedicated sheets for each table
    if len(tables) == 1 and not sections:
        tbl = tables[0]
        if tbl["title"]:
            ws_main.cell(row=r, column=1, value=tbl["title"]).font = sub_font
            r += 1
        header_row = r
        for c_idx, h in enumerate(tbl["headers"], start=1):
            cell = ws_main.cell(row=r, column=c_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.border = cell_border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        r += 1
        for row_vals in tbl["rows"]:
            for c_idx, val in enumerate(row_vals, start=1):
                cell = ws_main.cell(row=r, column=c_idx, value=val)
                cell.font = body_font
                cell.border = cell_border
            r += 1
        ws_main.freeze_panes = f"A{header_row + 1}"
        _auto_fit(ws_main)
    else:
        _auto_fit(ws_main)
        used_names = {ws_main.title}
        for idx, tbl in enumerate(tables, start=1):
            raw_name = re.sub(r"[\[\]:*?/\\]", "_", tbl["title"] or f"Bang_{idx}")[:28] or f"Bang_{idx}"
            sname = raw_name
            suffix = 2
            while sname in used_names:
                sname = f"{raw_name[:24]}_{suffix}"
                suffix += 1
            used_names.add(sname)
            ws = wb.create_sheet(title=sname)
            ws.cell(row=1, column=1, value=tbl["title"] or title).font = sub_font
            for c_idx, h in enumerate(tbl["headers"], start=1):
                cell = ws.cell(row=3, column=c_idx, value=h)
                cell.font = header_font
                cell.fill = header_fill
                cell.border = cell_border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            for r_offset, row_vals in enumerate(tbl["rows"], start=4):
                for c_idx, val in enumerate(row_vals, start=1):
                    cell = ws.cell(row=r_offset, column=c_idx, value=val)
                    cell.font = body_font
                    cell.border = cell_border
            ws.freeze_panes = "A4"
            _auto_fit(ws)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_docx(title: str, summary: str, sections: list[dict], tables: list[dict]) -> bytes:
    import docx
    from docx.shared import Pt, RGBColor

    doc = docx.Document()
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "DejaVu Sans"
    normal_style.font.size = Pt(10.5)

    h0 = doc.add_heading(title, level=0)
    for run in h0.runs:
        run.font.color.rgb = RGBColor(0x1F, 0x4E, 0x78)

    meta_p = doc.add_paragraph(f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y %H:%M')}")
    if meta_p.runs:
        meta_p.runs[0].italic = True
        meta_p.runs[0].font.size = Pt(9)

    if summary:
        doc.add_heading("Tóm tắt", level=1)
        doc.add_paragraph(summary)

    for sec in sections:
        if sec["heading"]:
            doc.add_heading(sec["heading"], level=1)
        for para in sec["paragraphs"]:
            doc.add_paragraph(para)
        for bul in sec["bullets"]:
            doc.add_paragraph(bul, style="List Bullet")

    for tbl in tables:
        if tbl["title"]:
            doc.add_heading(tbl["title"], level=2)
        col_count = max(len(tbl["headers"]), max((len(r) for r in tbl["rows"]), default=0))
        if col_count == 0:
            continue
        dtbl = doc.add_table(rows=1, cols=col_count)
        dtbl.style = "Table Grid"
        hdr_cells = dtbl.rows[0].cells
        for idx in range(col_count):
            hdr_cells[idx].text = tbl["headers"][idx] if idx < len(tbl["headers"]) else ""
            for p in hdr_cells[idx].paragraphs:
                for r in p.runs:
                    r.bold = True
        for row_vals in tbl["rows"]:
            row_cells = dtbl.add_row().cells
            for idx in range(col_count):
                row_cells[idx].text = str(row_vals[idx]) if idx < len(row_vals) else ""

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_pdf(title: str, summary: str, sections: list[dict], tables: list[dict]) -> bytes:
    from fpdf import FPDF

    max_cols = max((len(t["headers"]) for t in tables), default=0)
    orientation = "L" if max_cols >= 7 else "P"
    pdf = FPDF(orientation=orientation, unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    reg_font = _find_font(_FONT_REGULAR_CANDIDATES)
    bold_font = _find_font(_FONT_BOLD_CANDIDATES)
    if reg_font:
        pdf.add_font("DejaVu", "", reg_font)
        pdf.add_font("DejaVu", "B", bold_font or reg_font)
        family = "DejaVu"
    else:
        family = "Helvetica"

    usable_w = pdf.w - pdf.l_margin - pdf.r_margin
    pdf.set_font(family, "B", 15)
    pdf.set_text_color(31, 78, 120)
    pdf.multi_cell(usable_w, 8, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, "", 9)
    pdf.set_text_color(100, 100, 100)
    pdf.cell(usable_w, 6, f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y %H:%M')}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_text_color(20, 20, 20)

    if summary:
        pdf.set_font(family, "B", 11)
        pdf.cell(usable_w, 7, "Tóm tắt", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(family, "", 10)
        pdf.multi_cell(usable_w, 5.5, summary, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)

    for sec in sections:
        if sec["heading"]:
            pdf.set_font(family, "B", 11)
            pdf.set_text_color(31, 78, 120)
            pdf.multi_cell(usable_w, 7, sec["heading"], new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(20, 20, 20)
        pdf.set_font(family, "", 10)
        for para in sec["paragraphs"]:
            pdf.multi_cell(usable_w, 5.5, para, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        for bul in sec["bullets"]:
            pdf.multi_cell(usable_w, 5.5, f"• {bul}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

    for tbl in tables:
        if tbl["title"]:
            pdf.set_font(family, "B", 11)
            pdf.set_text_color(31, 78, 120)
            pdf.multi_cell(usable_w, 7, tbl["title"], new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(20, 20, 20)
        col_count = max(len(tbl["headers"]), max((len(r) for r in tbl["rows"]), default=0))
        if col_count == 0:
            continue
        col_w = usable_w / col_count
        pdf.set_font(family, "B", 9)
        pdf.set_fill_color(31, 78, 120)
        pdf.set_text_color(255, 255, 255)
        for idx in range(col_count):
            label = (tbl["headers"][idx] if idx < len(tbl["headers"]) else "")[:36]
            pdf.cell(col_w, 7, label, border=1, fill=True)
        pdf.ln()
        pdf.set_font(family, "", 8.5)
        pdf.set_text_color(20, 20, 20)
        for row_vals in tbl["rows"][:300]:
            for idx in range(col_count):
                val = str(row_vals[idx]) if idx < len(row_vals) else ""
                pdf.cell(col_w, 6, val[:42], border=1)
            pdf.ln()
        pdf.ln(3)

    return bytes(pdf.output())


def _build_pptx(title: str, summary: str, sections: list[dict], tables: list[dict]) -> bytes:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = title
    if len(title_slide.placeholders) > 1:
        title_slide.placeholders[1].text = summary or f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y')}"

    for sec in sections:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = sec["heading"] or title
        tf = slide.placeholders[1].text_frame
        tf.clear()
        first = True
        for line in [*sec["paragraphs"], *sec["bullets"]]:
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            p.text = line
            p.font.size = Pt(16)
            first = False

    for tbl in tables:
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = tbl["title"] or title
        rows_to_show = tbl["rows"][:12]
        col_count = max(len(tbl["headers"]), max((len(r) for r in rows_to_show), default=0))
        if col_count == 0:
            continue
        shape = slide.shapes.add_table(
            len(rows_to_show) + 1, col_count, Inches(0.5), Inches(1.5), Inches(9.0), Inches(4.8)
        )
        ptbl = shape.table
        for c_idx in range(col_count):
            cell = ptbl.cell(0, c_idx)
            cell.text = tbl["headers"][c_idx] if c_idx < len(tbl["headers"]) else ""
            for p in cell.text_frame.paragraphs:
                p.font.bold = True
                p.font.size = Pt(11)
        for r_idx, row_vals in enumerate(rows_to_show, start=1):
            for c_idx in range(col_count):
                cell = ptbl.cell(r_idx, c_idx)
                cell.text = str(row_vals[c_idx]) if c_idx < len(row_vals) else ""
                for p in cell.text_frame.paragraphs:
                    p.font.size = Pt(10)

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _build_csv(tables: list[dict], sections: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    if tables:
        tbl = tables[0]
        if tbl["headers"]:
            writer.writerow(tbl["headers"])
        for row in tbl["rows"]:
            writer.writerow(row)
    else:
        writer.writerow(["Mục", "Nội dung"])
        for sec in sections:
            for item in [*sec["paragraphs"], *sec["bullets"]]:
                writer.writerow([sec["heading"], item])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def build_report_bytes(
    *,
    filename: str | None = None,
    fmt: str | None = None,
    title: str = "Báo cáo tổng hợp",
    summary: str = "",
    sections: list[dict[str, Any]] | None = None,
    tables: list[dict[str, Any]] | None = None,
) -> tuple[bytes, str, str]:
    """Build report file bytes in memory. Returns (data, clean_filename, format)."""
    resolved_fmt = _normalize_format(fmt, filename)
    clean_name = _sanitize_filename(filename, resolved_fmt)
    norm_sections = _normalize_sections(sections)
    norm_tables = _normalize_tables(tables)
    clean_title = (title or "Báo cáo tổng hợp").strip()
    clean_summary = (summary or "").strip()

    if resolved_fmt == "xlsx":
        data = _build_xlsx(clean_title, clean_summary, norm_sections, norm_tables)
    elif resolved_fmt == "docx":
        data = _build_docx(clean_title, clean_summary, norm_sections, norm_tables)
    elif resolved_fmt == "pdf":
        data = _build_pdf(clean_title, clean_summary, norm_sections, norm_tables)
    elif resolved_fmt == "pptx":
        data = _build_pptx(clean_title, clean_summary, norm_sections, norm_tables)
    else:
        data = _build_csv(norm_tables, norm_sections)
    return data, clean_name, resolved_fmt


def build_chart_png_bytes(
    *,
    chart_type: str = "bar",
    title: str = "Biểu đồ",
    labels: list[str],
    values: list[float],
    unit: str = "",
) -> bytes:
    """Render a clean Unicode PNG chart using Pillow (no matplotlib dependency required)."""
    from PIL import Image, ImageDraw, ImageFont

    if not labels or not values or len(labels) != len(values):
        raise ValueError("labels và values phải có cùng số lượng phần tử (>= 1).")
    clean_labels = [str(x).strip() for x in labels[:20]]
    clean_vals = [float(v) for v in values[:20]]
    ctype = (chart_type or "bar").strip().lower()
    if ctype not in ("bar", "barh", "line", "pie"):
        ctype = "bar"

    width, height = 1100, 640
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    reg_path = _find_font(_FONT_REGULAR_CANDIDATES)
    bold_path = _find_font(_FONT_BOLD_CANDIDATES)
    font_title = ImageFont.truetype(bold_path or reg_path, 24) if reg_path else ImageFont.load_default()
    font_label = ImageFont.truetype(reg_path, 15) if reg_path else ImageFont.load_default()
    font_small = ImageFont.truetype(reg_path, 13) if reg_path else ImageFont.load_default()

    # Title
    draw.text((48, 28), title.strip()[:72], fill=(31, 78, 120), font=font_title)
    if unit:
        draw.text((48, 60), f"Đơn vị: {unit}", fill=(100, 110, 120), font=font_small)

    def _fmt_num(v: float) -> str:
        return f"{v:,.0f}" if abs(v - round(v)) < 1e-6 else f"{v:,.2f}"

    if ctype == "pie":
        total = sum(max(0.0, v) for v in clean_vals)
        if total <= 0:
            raise ValueError("Biểu đồ tròn yêu cầu tổng giá trị dương.")
        cx, cy, radius = 340, 355, 210
        bbox = [cx - radius, cy - radius, cx + radius, cy + radius]
        angle = -90.0
        for idx, (lbl, val) in enumerate(zip(clean_labels, clean_vals)):
            share = max(0.0, val) / total
            sweep = share * 360.0
            color = _CHART_PALETTE[idx % len(_CHART_PALETTE)]
            draw.pieslice(bbox, start=angle, end=angle + sweep, fill=color, outline=(255, 255, 255), width=2)
            angle += sweep
            ly = 135 + idx * 34
            if ly < height - 30:
                draw.rectangle([610, ly, 632, ly + 20], fill=color)
                draw.text(
                    (644, ly),
                    f"{lbl[:28]}: {_fmt_num(val)} ({share * 100:.1f}%)",
                    fill=(30, 30, 30),
                    font=font_label,
                )
    elif ctype == "barh":
        left, top, right, bottom = 260, 105, width - 90, height - 60
        max_v = max(max(clean_vals), 1e-9)
        n = len(clean_vals)
        slot_h = (bottom - top) / max(n, 1)
        bar_h = min(38, slot_h * 0.65)
        draw.line([left, top, left, bottom], fill=(160, 170, 180), width=2)
        for idx, (lbl, val) in enumerate(zip(clean_labels, clean_vals)):
            cy = top + idx * slot_h + slot_h / 2
            bw = int((max(0.0, val) / max_v) * (right - left))
            color = _CHART_PALETTE[idx % len(_CHART_PALETTE)]
            draw.rectangle([left, cy - bar_h / 2, left + bw, cy + bar_h / 2], fill=color)
            draw.text((36, cy - 9), lbl[:24], fill=(30, 30, 30), font=font_label)
            draw.text((left + bw + 8, cy - 9), _fmt_num(val), fill=(31, 78, 120), font=font_small)
    else:
        left, top, right, bottom = 95, 110, width - 55, height - 110
        max_v = max(max(clean_vals), 1e-9) * 1.12
        # Horizontal grid
        for step in range(5):
            y = bottom - int((bottom - top) * step / 4)
            draw.line([left, y, right, y], fill=(230, 234, 238), width=1)
            draw.text((18, y - 8), _fmt_num(max_v * step / 4), fill=(110, 118, 128), font=font_small)
        draw.line([left, bottom, right, bottom], fill=(140, 150, 160), width=2)
        draw.line([left, top, left, bottom], fill=(140, 150, 160), width=2)

        n = len(clean_vals)
        slot_w = (right - left) / max(n, 1)
        points = []
        for idx, (lbl, val) in enumerate(zip(clean_labels, clean_vals)):
            cx = left + idx * slot_w + slot_w / 2
            y = bottom - int((max(0.0, val) / max_v) * (bottom - top))
            points.append((cx, y))
            if ctype == "bar":
                bw = min(68, slot_w * 0.6)
                color = _CHART_PALETTE[idx % len(_CHART_PALETTE)]
                draw.rectangle([cx - bw / 2, y, cx + bw / 2, bottom], fill=color)
            draw.text((cx - 24, max(top - 22, y - 22)), _fmt_num(val), fill=(31, 78, 120), font=font_small)
            short_lbl = lbl[:14] + ("…" if len(lbl) > 14 else "")
            draw.text((cx - min(42, len(short_lbl) * 3.5), bottom + 14), short_lbl, fill=(40, 40, 40), font=font_small)

        if ctype == "line":
            if len(points) >= 2:
                draw.line(points, fill=_CHART_PALETTE[0], width=4)
            for cx, y in points:
                draw.ellipse([cx - 6, y - 6, cx + 6, y + 6], fill=_CHART_PALETTE[2], outline=(255, 255, 255), width=2)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def save_generated_file_for_user(
    *,
    user_id: str,
    data: bytes,
    filename: str,
    fmt: str,
) -> dict[str, Any]:
    """Persist generated bytes into Open WebUI UPLOAD_DIR and register ownership in Files table."""
    from open_webui.config import UPLOAD_DIR
    from open_webui.models.files import FileForm, Files

    file_id = str(uuid.uuid4())
    disk_name = f"{file_id}_{filename}"
    upload_root = Path(UPLOAD_DIR)
    upload_root.mkdir(parents=True, exist_ok=True)
    disk_path = upload_root / disk_name
    disk_path.write_bytes(data)

    sha256 = hashlib.sha256(data).hexdigest()
    mime = _MIME_BY_FORMAT.get(fmt, "application/octet-stream")
    record = await Files.insert_new_file(
        user_id,
        FileForm(
            id=file_id,
            hash=sha256,
            filename=filename,
            path=str(disk_path),
            data={"status": "completed"},
            meta={
                "name": filename,
                "content_type": mime,
                "size": len(data),
                "generated_by": "qwen_chat",
            },
        ),
    )
    saved_id = record.id if record else file_id
    url = f"/api/v1/files/{saved_id}/content"
    return {
        "ok": True,
        "file_id": saved_id,
        "filename": filename,
        "format": fmt,
        "size_bytes": len(data),
        "download_url": url,
        "markdown_link": f"[Tải {filename}]({url})",
        "markdown_image": f"![{Path(filename).stem}]({url})" if fmt == "png" else None,
    }


GENERATE_REPORT_TOOL_SPEC: dict[str, Any] = {
    "name": "generate_report_file",
    "description": (
        "Tạo file báo cáo tải xuống trực tiếp (.xlsx, .docx, .pdf, .pptx, .csv) hỗ trợ đầy đủ tiếng Việt "
        "và trả về đường dẫn markdown_link để chèn vào câu trả lời cho người dùng tải về."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "filename": {"type": "string", "description": "Tên file mong muốn, ví dụ 'bao-cao-thang-12.xlsx' hoặc '.docx', '.pdf', '.pptx', '.csv'."},
            "format": {"type": "string", "enum": ["xlsx", "docx", "pdf", "pptx", "csv"], "description": "Định dạng file đầu ra."},
            "title": {"type": "string", "description": "Tiêu đề chính của báo cáo."},
            "summary": {"type": "string", "description": "Đoạn tóm tắt ngắn gọn (tùy chọn)."},
            "sections": {
                "type": "array",
                "description": "Các mục nội dung văn bản (tùy chọn).",
                "items": {
                    "type": "object",
                    "properties": {
                        "heading": {"type": "string"},
                        "paragraphs": {"type": "array", "items": {"type": "string"}},
                        "bullets": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
            "tables": {
                "type": "array",
                "description": "Các bảng dữ liệu (tùy chọn).",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "headers": {"type": "array", "items": {"type": "string"}},
                        "rows": {"type": "array", "items": {"type": "array"}},
                    },
                },
            },
        },
        "required": ["title"],
    },
}

CREATE_CHART_TOOL_SPEC: dict[str, Any] = {
    "name": "create_chart_image",
    "description": (
        "Vẽ biểu đồ PNG sắc nét (bar, barh, line, pie) hỗ trợ tiếng Việt có dấu và trả về markdown_image "
        "để hiển thị trực tiếp trong câu trả lời."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "chart_type": {"type": "string", "enum": ["bar", "barh", "line", "pie"], "description": "Loại biểu đồ."},
            "title": {"type": "string", "description": "Tiêu đề biểu đồ."},
            "labels": {"type": "array", "items": {"type": "string"}, "description": "Nhãn từng nhóm/mốc."},
            "values": {"type": "array", "items": {"type": "number"}, "description": "Giá trị số tương ứng từng nhãn."},
            "unit": {"type": "string", "description": "Đơn vị tính hiển thị (tùy chọn)."},
            "filename": {"type": "string", "description": "Tên file ảnh PNG (tùy chọn)."},
        },
        "required": ["title", "labels", "values"],
    },
}
