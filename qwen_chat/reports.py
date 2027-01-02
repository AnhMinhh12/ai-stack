"""Generate polished business report files (.xlsx, .docx, .pdf, .pptx, .csv) and Matplotlib chart PNGs."""

from __future__ import annotations

import asyncio
import csv
import datetime as _dt
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from qwen_chat.office.handoff import MAX_KPIS, normalize_kpis as _normalize_kpis
from qwen_chat.office.artifacts import RESPONSE_MODE
from qwen_chat.office.tables import (
    _parse_numeric_cell, chart_from_table_ref as _chart_from_table_ref, is_total_row, sum_columns,
)
from qwen_chat.office.themes import LOGO, THEMES, palette

log = logging.getLogger(__name__)

_SUPPORTED_FORMATS = frozenset({"xlsx", "docx", "pdf", "pptx", "csv"})
_MIME_BY_FORMAT = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "csv": "text/csv; charset=utf-8",
    "png": "image/png",
    "webp": "image/webp",
}

_FONT_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
_FONT_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)

# Modern executive palette (HTMP navy + sky + emerald + amber + coral + slate)
_HEX_PRIMARY = "1E3A8A"
_HEX_ACCENT = "0EA5E9"
_HEX_ZEBRA = "F8FAFC"
_HEX_CALLOUT_BG = "EFF6FF"
_HEX_BORDER = "CBD5E1"
_HEX_TEXT = "1E293B"
_HEX_MUTED = "64748B"
_HEX_TOTAL_BG = "E2E8F0"

_CHART_HEX_PALETTE = [
    "#1E3A8A",
    "#0EA5E9",
    "#10B981",
    "#F59E0B",
    "#EF4444",
    "#8B5CF6",
    "#14B8A6",
    "#F97316",
]

_CHART_PALETTE = [
    (30, 58, 138),
    (14, 165, 233),
    (16, 185, 129),
    (245, 158, 11),
    (239, 68, 68),
    (139, 92, 246),
    (20, 184, 166),
    (249, 115, 22),
]

_SUPPORTED_CHART_TYPES = frozenset(
    {"bar", "barh", "line", "pie", "donut", "grouped_bar", "stacked_bar", "combo"}
)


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


_FORMAT_ALIASES = {
    "ppt": "pptx",
    "powerpoint": "pptx",
    "doc": "docx",
    "word": "docx",
    "xls": "xlsx",
    "excel": "xlsx",
}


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
        if not isinstance(tbl, dict) or not isinstance(tbl.get("rows"), list):
            raise ValueError(f"Bảng {idx+1} cần danh sách rows.")
        if not isinstance(tbl.get("headers", []), list) or any(not isinstance(row, list) for row in tbl["rows"]):
            raise ValueError(f"Bảng {idx+1} sai định dạng cột hoặc dòng.")
        headers = [str(h) for h in (tbl.get("headers") or [])]
        rows = [
            [("" if cell is None else cell) for cell in row]
            for row in tbl["rows"]
        ]
        if not headers and rows:
            headers = [f"Cột {i + 1}" for i in range(len(rows[0]))]
        if any(len(row) != len(headers) for row in rows):
            raise ValueError(f"Bảng {idx+1} có dòng không khớp số cột.")
        if headers or rows:
            out.append(
                {
                    "title": str(tbl.get("title") or f"Bảng {idx + 1}").strip(),
                    "headers": headers,
                    "sum_cols": tbl.get("sum_cols", []),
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


def _normalize_charts(charts: Any, tables: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if not isinstance(charts, list):
        return []
    out: list[dict[str, Any]] = []
    if len(charts) > 6:
        raise ValueError("Tối đa 6 biểu đồ mỗi báo cáo.")
    for item in charts:
        if not isinstance(item, dict):
            continue
        labels = item.get("labels")
        values = item.get("values")
        series = item.get("series")
        if "table_index" in item:
            if labels or values or series:
                raise ValueError("Dùng table_index hoặc dữ liệu biểu đồ trực tiếp, không truyền cả hai.")
            labels, values, series = _chart_from_table_ref(item, tables)
        if values and series:
            raise ValueError("Chỉ sử dụng values hoặc series cho một biểu đồ.")
        _normalize_chart_series(labels, values, series)
        out.append(
            {
                "after_section": item.get("after_section"),
                "chart_type": str(item.get("chart_type") or "bar").strip().lower(),
                "title": str(item.get("title") or "Biểu đồ").strip(),
                "labels": labels,
                "values": values if isinstance(values, list) else None,
                "series": series if isinstance(series, list) else None,
                "unit": str(item.get("unit") or "").strip(),
            }
        )
    return out


def _is_numeric_like_text(val: Any) -> bool:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return True
    if isinstance(val, str):
        s = val.strip()
        return bool(re.match(r"^-?[\d.,]+\s*(%|đ|VND|USD|SP|kg|tấn|giờ|h)?$", s, re.IGNORECASE))
    return False


def _fmt_num(v: float) -> str:
    if abs(v - round(v)) < 1e-6:
        return f"{v:,.0f}"
    return f"{v:,.2f}"


def _render_embedded_charts(charts: list[dict[str, Any]]) -> list[tuple[str, bytes]]:
    rendered: list[tuple[str, bytes]] = []
    for ch in charts:
        try:
            png = build_chart_png_bytes(
                chart_type=ch["chart_type"],
                title=ch["title"],
                labels=ch["labels"],
                values=ch.get("values"),
                series=ch.get("series"),
                unit=ch.get("unit", ""),
            )
            rendered.append((ch["title"], png))
        except Exception as exc:
            raise ValueError(f"Không dựng được biểu đồ {ch.get('title')}: {exc}") from exc
    return rendered


# ---------------------------------------------------------------------------
# EXCEL (.xlsx)
# ---------------------------------------------------------------------------
def _build_xlsx(
    title: str,
    summary: str,
    sections: list[dict],
    tables: list[dict],
    *,
    layout: dict | None = None,
    theme: str = "executive",
    subtitle: str = "",
    kpis: list[dict[str, str]] | None = None,
    charts: list[dict[str, Any]] | None = None,
) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    primary, accent, callout = palette(theme)
    wb = openpyxl.Workbook()
    primary_fill = PatternFill(start_color=primary, end_color=primary, fill_type="solid")
    zebra_fill = PatternFill(start_color=_HEX_ZEBRA, end_color=_HEX_ZEBRA, fill_type="solid")
    callout_fill = PatternFill(start_color=callout, end_color=callout, fill_type="solid")
    total_fill = PatternFill(start_color=_HEX_TOTAL_BG, end_color=_HEX_TOTAL_BG, fill_type="solid")

    banner_font = Font(name="Arial", size=14, bold=True, color="FFFFFF")
    header_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    sub_font = Font(name="Arial", size=11, bold=True, color=primary)
    body_font = Font(name="Arial", size=10, color=_HEX_TEXT)
    bold_font = Font(name="Arial", size=10, bold=True, color=_HEX_TEXT)
    muted_font = Font(name="Arial", size=9, italic=True, color=_HEX_MUTED)
    kpi_label_font = Font(name="Arial", size=9, bold=True, color=_HEX_MUTED)
    kpi_val_font = Font(name="Arial", size=14, bold=True, color=primary)
    kpi_delta_font = Font(name="Arial", size=9, bold=True, color="059669")

    thin = Side(border_style="thin", color=_HEX_BORDER)
    accent_side = Side(border_style="medium", color=accent)
    top_total = Side(border_style="medium", color=primary)
    cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)
    kpi_border = Border(left=accent_side, right=thin, top=thin, bottom=thin)
    total_border = Border(left=thin, right=thin, top=top_total, bottom=top_total)

    def _auto_fit(ws) -> None:
        for col_idx in range(1, ws.max_column + 1):
            max_len = 12
            for row_idx in range(1, ws.max_row + 1):
                val = ws.cell(row=row_idx, column=col_idx).value
                if val is not None and not str(val).startswith("="):
                    max_len = max(max_len, min(46, len(str(val)) + 4))
            ws.column_dimensions[get_column_letter(col_idx)].width = max_len

    generated_formulas = set()
    table_locations = []

    def _write_styled_table(ws, start_row: int, tbl: dict[str, Any]) -> int:
        r = start_row
        if tbl["title"]:
            ws.cell(row=r, column=1, value=tbl["title"]).font = sub_font
            r += 1
        col_count = max(len(tbl["headers"]), max((len(row) for row in tbl["rows"]), default=0))
        if col_count == 0:
            return r
        header_row = r
        ws.row_dimensions[header_row].height = 26
        for c_idx in range(1, col_count + 1):
            h = tbl["headers"][c_idx - 1] if c_idx <= len(tbl["headers"]) else f"Cột {c_idx}"
            cell = ws.cell(row=header_row, column=c_idx, value=h)
            cell.font = header_font
            cell.fill = primary_fill
            cell.border = cell_border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        r += 1

        data_start = r
        table_locations.append((ws.title, data_start))
        if layout is not None:
            layout[ws.title] = dict(path=f"tables.{next(i for i,t in enumerate(tables,1) if t is tbl)}",
                                    first_data_row=data_start, header_row=header_row)
        col_parsed: list[list[tuple[Any, str | None]]] = [[] for _ in range(col_count)]
        has_existing_total = False
        for row_idx, row_vals in enumerate(tbl["rows"]):
            total_row = is_total_row(row_vals)
            has_existing_total |= total_row
            ws.row_dimensions[r].height = 21
            for c_idx in range(1, col_count + 1):
                raw_val = row_vals[c_idx - 1] if c_idx <= len(row_vals) else ""
                typed_val, num_fmt = _parse_numeric_cell(raw_val)
                if not total_row:
                    col_parsed[c_idx - 1].append((typed_val, num_fmt))
                cell = ws.cell(row=r, column=c_idx, value=typed_val)
                cell.font = bold_font if total_row else body_font
                cell.border = total_border if total_row else cell_border
                if total_row:
                    cell.fill = total_fill
                elif row_idx % 2 == 1:
                    cell.fill = zebra_fill
                if num_fmt:
                    cell.number_format = num_fmt
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            r += 1
        data_end = r - 1

        if has_existing_total and tbl.get("sum_cols"):
            raise ValueError("Bảng đã có dòng tổng. Hãy bỏ dòng tổng trước khi yêu cầu sum_cols.")
        sum_cols = sum_columns(tbl["headers"], tbl.get("sum_cols", []), col_parsed)
        if sum_cols:
            ws.row_dimensions[r].height = 23
            for c_idx in range(1, col_count + 1):
                cell = ws.cell(row=r, column=c_idx)
                cell.fill = total_fill
                cell.font = bold_font
                cell.border = total_border
                if c_idx == 1:
                    cell.value = "Tổng cộng"
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                elif c_idx in sum_cols:
                    col_ltr = get_column_letter(c_idx)
                    cell.value = f"=SUM({col_ltr}{data_start}:{col_ltr}{data_end})"
                    generated_formulas.add(cell)
                    sample_fmt = next((f for _, f in col_parsed[c_idx - 1] if f), "#,##0")
                    cell.number_format = sample_fmt
                    cell.alignment = Alignment(horizontal="right", vertical="center")
            r += 1

        # Enable AutoFilter & freeze panes
        last_col_ltr = get_column_letter(col_count)
        ws.auto_filter.ref = f"A{header_row}:{last_col_ltr}{data_end}"
        ws.freeze_panes = f"A{header_row + 1}"

        return r + 1

    ws_main = wb.active
    ws_main.title = "Tong_quan"
    ws_main.views.sheetView[0].showGridLines = False

    banner_span = max(4, len(kpis or []), max((len(t["headers"]) for t in tables), default=4))
    banner_span = min(banner_span, 10)
    ws_main.merge_cells(start_row=1, start_column=1, end_row=1, end_column=banner_span)
    ws_main.row_dimensions[1].height = 32
    tcell = ws_main.cell(row=1, column=1, value=f"  {title}")
    tcell.font = banner_font
    tcell.fill = primary_fill
    tcell.alignment = Alignment(horizontal="left", vertical="center")
    for c_idx in range(2, banner_span + 1):
        ws_main.cell(row=1, column=c_idx).fill = primary_fill

    meta_line = f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y %H:%M')}"
    if subtitle:
        meta_line = f"{subtitle}  •  {meta_line}"
    ws_main.cell(row=2, column=1, value=meta_line).font = muted_font
    r = 4

    # KPI cards row
    if kpis:
        ws_main.row_dimensions[r].height = 18
        ws_main.row_dimensions[r + 1].height = 26
        ws_main.row_dimensions[r + 2].height = 18
        for idx, kpi in enumerate(kpis, start=1):
            c_lbl = ws_main.cell(row=r, column=idx, value=kpi["label"])
            c_val = ws_main.cell(row=r + 1, column=idx, value=kpi["value"])
            c_del = ws_main.cell(row=r + 2, column=idx, value=kpi.get("delta", ""))
            for c in (c_lbl, c_val, c_del):
                c.data_type = "s"  # KPI cards are display text, never formulas.
                c.fill = callout_fill
                c.border = kpi_border
                c.alignment = Alignment(horizontal="left", vertical="center")
            c_lbl.font = kpi_label_font
            c_val.font = kpi_val_font
            c_del.font = kpi_delta_font
        r += 4

    if summary:
        ws_main.cell(row=r, column=1, value="Tóm tắt điều hành").font = sub_font
        r += 1
        ws_main.merge_cells(start_row=r, start_column=1, end_row=r, end_column=banner_span)
        scell = ws_main.cell(row=r, column=1, value=summary)
        scell.font = body_font
        scell.fill = callout_fill
        scell.alignment = Alignment(wrap_text=True, vertical="center")
        ws_main.row_dimensions[r].height = max(28, min(90, (len(summary) // 85 + 1) * 18))
        r += 2

    for sec in sections:
        if sec["heading"]:
            ws_main.cell(row=r, column=1, value=sec["heading"]).font = sub_font
            r += 1
        for para in sec["paragraphs"]:
            ws_main.cell(row=r, column=1, value=para).font = body_font
            r += 1
        for bul in sec["bullets"]:
            ws_main.cell(row=r, column=1, value=f"•  {bul}").font = body_font
            r += 1
        r += 1

    if len(tables) == 1 and not sections:
        ws_main.views.sheetView[0].showGridLines = True
        r = _write_styled_table(ws_main, r, tables[0])
        _auto_fit(ws_main)
    else:
        _auto_fit(ws_main)
        used_names = {ws_main.title}
        for idx, tbl in enumerate(tables, start=1):
            raw_name = re.sub(r"[\[\]:*?/\\]", "_", tbl["title"] or f"Bang_{idx}")[:28].strip() or f"Bang_{idx}"
            sname = raw_name
            suffix = 2
            while sname in used_names:
                sname = f"{raw_name[:24]}_{suffix}"
                suffix += 1
            used_names.add(sname)
            ws = wb.create_sheet(title=sname)
            _write_styled_table(ws, 1, tbl)
            _auto_fit(ws)

    if theme == "htmp":
        from openpyxl.drawing.image import Image as ExcelImage
        badge = ExcelImage(str(LOGO))
        badge.width = badge.height = 46
        ws_main.add_image(badge, f"{get_column_letter(banner_span + 1)}1")
    if charts:
        from qwen_chat.office.charts import add_sheet_charts
        from qwen_chat.office.metrics import chart_links
        references = {}
        links = chart_links({"charts":charts, "tables":tables})
        for ci,(ti,groups) in links.items():
            if len(table_locations) != len(tables):
                break
            sheet_name, first = table_locations[ti]
            from openpyxl.utils.cell import quote_sheetname
            for si, group in enumerate(groups):
                for li,(row,col) in enumerate(group):
                    references[ci,si,li] = f"={quote_sheetname(sheet_name)}!{get_column_letter(col+1)}{first+row}"
        generated_formulas.update(add_sheet_charts(wb, charts, references))

    buf = io.BytesIO()
    for sheet in wb:
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.page_setup.orientation = "landscape" if sheet.max_column > 6 or sheet._charts else "portrait"
        if sheet.freeze_panes:
            header = int(sheet.freeze_panes[1:]) - 1
            sheet.print_title_rows = f"{header}:{header}"
        # Text received through the report tool is data. Only backend expressions execute.
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f" and cell not in generated_formulas:
                    cell.data_type = "s"
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# WORD (.docx)
# ---------------------------------------------------------------------------
def _set_docx_cell_shading(cell, fill_hex: str) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>'))


def _set_docx_cell_margins(cell, top: int = 90, bottom: int = 90, left: int = 130, right: int = 130) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(
        parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'<w:top w:w="{top}" w:type="dxa"/>'
            f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
            f'<w:left w:w="{left}" w:type="dxa"/>'
            f'<w:right w:w="{right}" w:type="dxa"/>'
            f"</w:tcMar>"
        )
    )


def _set_docx_table_borders(table, color_hex: str = _HEX_BORDER) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    tblPr = table._tbl.tblPr
    tblPr.append(
        parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{color_hex}"/>'
            f'<w:bottom w:val="single" w:sz="8" w:space="0" w:color="{_HEX_PRIMARY}"/>'
            f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
            f'<w:left w:val="none"/>'
            f'<w:right w:val="none"/>'
            f'<w:insideV w:val="none"/>'
            f"</w:tblBorders>"
        )
    )


def _set_docx_repeat_header(row) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    trPr = row._tr.get_or_add_trPr()
    trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))


def _add_docx_page_number(paragraph) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    run = paragraph.add_run("Trang ")
    run.font.size = __import__("docx.shared", fromlist=["Pt"]).Pt(8.5)
    fld = parse_xml(
        f'<w:fldSimple {nsdecls("w")} w:instr="PAGE"/>'
    )
    paragraph._p.append(fld)


def _build_docx(
    title: str,
    summary: str,
    sections: list[dict],
    tables: list[dict],
    *,
    theme: str = "executive",
    subtitle: str = "",
    kpis: list[dict[str, str]] | None = None,
    charts: list[dict[str, Any]] | None = None,
    expected_pages: int | None = None,
) -> bytes:
    import docx
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    from docx.shared import Inches, Pt, RGBColor

    primary, accent, callout = palette(theme)
    doc = docx.Document()
    for section in doc.sections:
        section.page_width = Inches(210 / 25.4)
        section.page_height = Inches(297 / 25.4)
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.75)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)
        # Subtle running header & footer
        hdr_p = section.header.paragraphs[0]
        hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if theme == "htmp":
            hdr_p.add_run().add_picture(str(LOGO), width=Inches(.36))
            hdr_p.add_run("   ")
        hdr_r = hdr_p.add_run(title[:70])
        hdr_r.font.name = "DejaVu Sans"
        hdr_r.font.size = Pt(8.5)
        hdr_r.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

        ftr_p = section.footer.paragraphs[0]
        ftr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _add_docx_page_number(ftr_p)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "DejaVu Sans"
    normal_style.paragraph_format.widow_control = True
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
    normal_style.paragraph_format.space_after = Pt(5)
    normal_style.paragraph_format.line_spacing = 1.18

    # Title block with bottom accent rule
    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_before = Pt(0)
    p_title.paragraph_format.space_after = Pt(4)
    r_title = p_title.add_run(title)
    r_title.bold = True
    r_title.font.name = "DejaVu Sans"
    r_title.font.size = Pt(18)
    r_title.font.color.rgb = RGBColor.from_string(primary)
    p_title._p.get_or_add_pPr().append(
        parse_xml(
            f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="16" w:space="6" w:color="{accent}"/></w:pBdr>'
        )
    )

    meta_text = f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y %H:%M')}"
    if subtitle:
        meta_text = f"{subtitle}  •  {meta_text}"
    meta_p = doc.add_paragraph()
    meta_p.paragraph_format.space_after = Pt(10)
    meta_r = meta_p.add_run(meta_text)
    meta_r.italic = True
    meta_r.font.size = Pt(9)
    meta_r.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    # KPI cards strip
    if kpis:
        kpi_tbl = doc.add_table(rows=1, cols=len(kpis))
        kpi_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        for idx, kpi in enumerate(kpis):
            cell = kpi_tbl.rows[0].cells[idx]
            _set_docx_cell_shading(cell, callout)
            _set_docx_cell_margins(cell, top=110, bottom=110, left=140, right=120)
            cell._tc.get_or_add_tcPr().append(
                parse_xml(
                    f'<w:tcBorders {nsdecls("w")}>'
                    f'<w:top w:val="single" w:sz="12" w:space="0" w:color="{primary}"/>'
                    f'<w:left w:val="single" w:sz="4" w:space="0" w:color="FFFFFF"/>'
                    f'<w:right w:val="single" w:sz="4" w:space="0" w:color="FFFFFF"/>'
                    f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{_HEX_BORDER}"/>'
                    f"</w:tcBorders>"
                )
            )
            p1 = cell.paragraphs[0]
            p1.paragraph_format.space_after = Pt(2)
            rl = p1.add_run(kpi["label"].upper())
            rl.bold = True
            rl.font.size = Pt(7.5)
            rl.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

            p2 = cell.add_paragraph()
            p2.paragraph_format.space_after = Pt(1)
            rv = p2.add_run(kpi["value"])
            rv.bold = True
            rv.font.size = Pt(13)
            rv.font.color.rgb = RGBColor.from_string(primary)

            if kpi.get("delta"):
                p3 = cell.add_paragraph()
                p3.paragraph_format.space_after = Pt(0)
                rd = p3.add_run(kpi["delta"])
                rd.bold = True
                rd.font.size = Pt(8.5)
                is_neg = kpi["delta"].strip().startswith("-")
                rd.font.color.rgb = RGBColor(0xDC, 0x26, 0x26) if is_neg else RGBColor(0x05, 0x96, 0x69)
        doc.add_paragraph().paragraph_format.space_after = Pt(4)

    # Executive summary callout box
    if summary:
        box = doc.add_table(rows=1, cols=1)
        box.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell = box.rows[0].cells[0]
        _set_docx_cell_shading(cell, callout)
        _set_docx_cell_margins(cell, top=120, bottom=120, left=180, right=150)
        cell._tc.get_or_add_tcPr().append(
            parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{primary}"/>'
                f'<w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/>'
                f"</w:tcBorders>"
            )
        )
        p_h = cell.paragraphs[0]
        p_h.paragraph_format.space_after = Pt(3)
        rh = p_h.add_run("Tóm tắt điều hành")
        rh.bold = True
        rh.font.size = Pt(10.5)
        rh.font.color.rgb = RGBColor.from_string(primary)
        p_b = cell.add_paragraph(summary)
        p_b.paragraph_format.space_after = Pt(0)
        doc.add_paragraph().paragraph_format.space_after = Pt(4)

    if expected_pages and expected_pages >= 4 and len(sections) >= 2 and (summary or kpis):
        doc.add_page_break()

    for sec in sections:
        if sec["heading"]:
            p_sec = doc.add_paragraph(style="Heading 1")
            p_sec.paragraph_format.space_before = Pt(10)
            p_sec.paragraph_format.space_after = Pt(4)
            p_sec.paragraph_format.keep_with_next = True
            rs = p_sec.add_run(sec["heading"])
            rs.bold = True
            rs.font.size = Pt(12.5)
            rs.font.color.rgb = RGBColor.from_string(primary)
        for para in sec["paragraphs"]:
            doc.add_paragraph(para)
        for bul in sec["bullets"]:
            bp = doc.add_paragraph(bul, style="List Bullet")
            bp.paragraph_format.space_after = Pt(3)

    # Embedded high-DPI Matplotlib charts
    for ch_title, png_bytes in _render_embedded_charts(charts or []):
        p_ch = doc.add_paragraph()
        p_ch.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_ch.paragraph_format.space_before = Pt(8)
        p_ch.paragraph_format.space_after = Pt(8)
        p_ch.add_run().add_picture(io.BytesIO(png_bytes), width=Inches(6.4))

    for tbl in tables:
        if tbl["title"]:
            p_tbl = doc.add_paragraph(style="Caption")
            p_tbl.paragraph_format.space_before = Pt(10)
            p_tbl.paragraph_format.space_after = Pt(4)
            p_tbl.paragraph_format.keep_with_next = True
            rt = p_tbl.add_run(tbl["title"])
            rt.bold = True
            rt.font.size = Pt(11.5)
            rt.font.color.rgb = RGBColor.from_string(primary)
        col_count = max(len(tbl["headers"]), max((len(r) for r in tbl["rows"]), default=0))
        if col_count == 0:
            continue
        dtbl = doc.add_table(rows=1, cols=col_count)
        dtbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_docx_table_borders(dtbl)
        _set_docx_repeat_header(dtbl.rows[0])

        hdr_cells = dtbl.rows[0].cells
        for idx in range(col_count):
            cell = hdr_cells[idx]
            _set_docx_cell_shading(cell, primary)
            _set_docx_cell_margins(cell, top=100, bottom=100, left=110, right=110)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(tbl["headers"][idx] if idx < len(tbl["headers"]) else "")
            r.bold = True
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

        for r_idx, row_vals in enumerate(tbl["rows"]):
            row_cells = dtbl.add_row().cells
            is_total = is_total_row(row_vals)
            for idx in range(col_count):
                cell = row_cells[idx]
                if is_total:
                    _set_docx_cell_shading(cell, _HEX_TOTAL_BG)
                elif r_idx % 2 == 1:
                    _set_docx_cell_shading(cell, _HEX_ZEBRA)
                _set_docx_cell_margins(cell, top=75, bottom=75, left=110, right=110)
                val = row_vals[idx] if idx < len(row_vals) else ""
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                if idx > 0 and _is_numeric_like_text(val):
                    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                r = p.add_run(str(val))
                r.font.size = Pt(9.2)
                if is_total:
                    r.bold = True

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PDF (.pdf) — LibreOffice headless conversion from styled DOCX, fpdf2 fallback
# ---------------------------------------------------------------------------
def _docx_bytes_to_pdf_via_libreoffice(docx_bytes: bytes, extension="docx") -> bytes | None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    if os.environ.get("QWEN_PDF_LIBREOFFICE", "1").strip().lower() in ("0", "false", "off", "no"):
        return None
    try:
        from qwen_chat.office.concurrency import get_libreoffice_thread_semaphore

        with get_libreoffice_thread_semaphore():
            with tempfile.TemporaryDirectory(prefix="qwen_pdf_") as tmpdir:
                tmp = Path(tmpdir)
                in_path = tmp / f"report.{extension}"
                profile_dir = tmp / "lo_profile"
                in_path.write_bytes(docx_bytes)
                proc = subprocess.run(
                    [
                        soffice,
                        "--headless",
                        "--nologo",
                        "--nofirststartwizard",
                        f"-env:UserInstallation=file://{profile_dir}",
                        "--convert-to",
                        "pdf",
                        "--outdir",
                        str(tmp),
                        str(in_path),
                    ],
                    capture_output=True,
                    timeout=25,
                )
                out_path = tmp / "report.pdf"
                if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 200:
                    return out_path.read_bytes()
    except Exception as exc:
        log.warning("LibreOffice PDF conversion fallback to fpdf2: %s", exc)
    return None


def _build_pdf(
    title: str,
    summary: str,
    sections: list[dict],
    tables: list[dict],
    *,
    subtitle: str = "",
    kpis: list[dict[str, str]] | None = None,
    charts: list[dict[str, Any]] | None = None,
) -> bytes:
    # Primary path: render styled DOCX (with KPI cards, callout, zebra tables, embedded charts)
    # and convert cleanly via installed LibreOffice Writer.
    try:
        docx_bytes = _build_docx(
            title, summary, sections, tables, subtitle=subtitle, kpis=kpis, charts=charts
        )
        lo_pdf = _docx_bytes_to_pdf_via_libreoffice(docx_bytes)
        if lo_pdf:
            return lo_pdf
    except Exception as exc:
        log.warning("DOCX->PDF path failed, falling back to fpdf2: %s", exc)

    # Fallback path: fpdf2 with proportional column widths & zebra striping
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
    pdf.set_font(family, "B", 16)
    pdf.set_text_color(30, 58, 138)
    pdf.multi_cell(usable_w, 8.5, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(14, 165, 233)
    pdf.set_line_width(0.8)
    pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.w - pdf.r_margin, pdf.get_y() + 1)
    pdf.ln(3)
    pdf.set_font(family, "", 9)
    pdf.set_text_color(100, 116, 139)
    meta_line = f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y %H:%M')}"
    if subtitle:
        meta_line = f"{subtitle}  |  {meta_line}"
    pdf.cell(usable_w, 6, meta_line, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_text_color(30, 41, 59)

    if summary:
        pdf.set_fill_color(239, 246, 255)
        pdf.set_font(family, "B", 10.5)
        pdf.set_text_color(30, 58, 138)
        pdf.cell(usable_w, 7, "  Tóm tắt điều hành", fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(family, "", 9.5)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(usable_w, 5.5, summary, fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)

    for sec in sections:
        if sec["heading"]:
            pdf.set_font(family, "B", 11.5)
            pdf.set_text_color(30, 58, 138)
            pdf.multi_cell(usable_w, 7, sec["heading"], new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(30, 41, 59)
        pdf.set_font(family, "", 10)
        for para in sec["paragraphs"]:
            pdf.multi_cell(usable_w, 5.5, para, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        for bul in sec["bullets"]:
            pdf.multi_cell(usable_w, 5.5, f"•  {bul}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

    for tbl in tables:
        if tbl["title"]:
            pdf.set_font(family, "B", 11)
            pdf.set_text_color(30, 58, 138)
            pdf.multi_cell(usable_w, 7, tbl["title"], new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(30, 41, 59)
        col_count = max(len(tbl["headers"]), max((len(r) for r in tbl["rows"]), default=0))
        if col_count == 0:
            continue
        # Proportional column widths based on max text length
        weights = []
        for idx in range(col_count):
            h_len = len(tbl["headers"][idx]) if idx < len(tbl["headers"]) else 4
            r_len = max((len(str(row[idx])) for row in tbl["rows"][:50] if idx < len(row)), default=4)
            weights.append(max(6, min(36, max(h_len, r_len))))
        total_w = sum(weights) or col_count
        col_widths = [usable_w * w / total_w for w in weights]

        pdf.set_draw_color(203, 213, 225)
        pdf.set_line_width(0.2)
        pdf.set_font(family, "B", 9)
        pdf.set_fill_color(30, 58, 138)
        pdf.set_text_color(255, 255, 255)
        for idx in range(col_count):
            label = (tbl["headers"][idx] if idx < len(tbl["headers"]) else "")[:36]
            pdf.cell(col_widths[idx], 7.5, label, border=1, fill=True)
        pdf.ln()
        pdf.set_font(family, "", 8.5)
        pdf.set_text_color(30, 41, 59)
        for r_idx, row_vals in enumerate(tbl["rows"][:300]):
            fill = r_idx % 2 == 1
            if fill:
                pdf.set_fill_color(248, 250, 252)
            for idx in range(col_count):
                val = str(row_vals[idx]) if idx < len(row_vals) else ""
                align = "R" if idx > 0 and _is_numeric_like_text(val) else "L"
                pdf.cell(col_widths[idx], 6.5, val[:42], border=1, fill=fill, align=align)
            pdf.ln()
        pdf.ln(3)

    return bytes(pdf.output())


# ---------------------------------------------------------------------------
# POWERPOINT (.pptx) — Widescreen 16:9 executive deck
# ---------------------------------------------------------------------------
def _build_pptx(
    title: str,
    summary: str,
    sections: list[dict],
    tables: list[dict],
    *,
    layout: dict | None = None,
    theme: str = "executive",
    subtitle: str = "",
    kpis: list[dict[str, str]] | None = None,
    expected_slides: int | None = None,
    expected_pages: int | None = None,
    charts: list[dict[str, Any]] | None = None,
) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    NAVY, SKY, CALLOUT = map(RGBColor.from_string, palette(theme))
    DARK = RGBColor(0x1E, 0x29, 0x3B)
    MUTED = RGBColor(0x64, 0x74, 0x8B)
    LIGHT_BG = RGBColor(0xF8, 0xFA, 0xFC)
    WHITE = RGBColor(0xFF, 0xFF, 0xFF)
    GREEN = RGBColor(0x05, 0x96, 0x69)
    RED = RGBColor(0xDC, 0x26, 0x26)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]
    slide_no = 0
    paths = layout if layout is not None else {}
    paths["1"] = ["title", "subtitle"]
    chart_paths = {id(c): f"charts.{i}" for i,c in enumerate(charts or [],1)}

    def _add_chrome(slide, heading_text: str) -> None:
        nonlocal slide_no
        slide_no += 1
        # Top accent bar
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.14))
        bar.fill.solid()
        bar.fill.fore_color.rgb = SKY
        bar.line.fill.background()

        tb = slide.shapes.add_textbox(Inches(0.65), Inches(0.35), Inches(12.0), Inches(0.65))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = heading_text
        p.font.name = "DejaVu Sans"
        p.font.size = Pt(23 if len(heading_text) < 56 else 17)
        p.font.bold = True
        p.font.color.rgb = NAVY

        line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.65), Inches(1.05), Inches(1.8), Inches(0.05))
        line.fill.solid()
        line.fill.fore_color.rgb = SKY
        line.line.fill.background()

        ft = slide.shapes.add_textbox(Inches(0.65), Inches(7.05), Inches(12.0), Inches(0.3))
        fp = ft.text_frame.paragraphs[0]
        fp.alignment = PP_ALIGN.RIGHT
        if theme == "htmp":
            slide.shapes.add_picture(str(LOGO), Inches(.65), Inches(6.96), width=Inches(.43))
        fp.text = f"{title[:50]}  |  {slide_no}"
        fp.font.name = "DejaVu Sans"
        fp.font.size = Pt(9.5)
        fp.font.color.rgb = MUTED

    # 1. Cover slide
    cover = prs.slides.add_slide(blank_layout)
    slide_no += 1
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = NAVY
    if theme in {"minimal", "htmp"}:
        cover.background.fill.fore_color.rgb = WHITE
    if theme == "industrial":
        band = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(5.85), prs.slide_width, Inches(.08))
        band.fill.solid()
        band.fill.fore_color.rgb = RGBColor.from_string("F1AD62")
        band.line.fill.background()
    if theme == "htmp":
        cover.shapes.add_picture(str(LOGO), Inches(10.95), Inches(.3), width=Inches(1.42))
    left_panel = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.55), Inches(7.5))
    left_panel.fill.solid()
    left_panel.fill.fore_color.rgb = NAVY
    left_panel.line.fill.background()

    accent_strip = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.55), Inches(0), Inches(0.12), Inches(7.5))
    accent_strip.fill.solid()
    accent_strip.fill.fore_color.rgb = SKY
    accent_strip.line.fill.background()

    tb_title = cover.shapes.add_textbox(Inches(1.25), Inches(1.9), Inches(11.0), Inches(1.8))
    tf_t = tb_title.text_frame
    tf_t.word_wrap = True
    pt = tf_t.paragraphs[0]
    pt.text = title
    pt.font.name = "DejaVu Sans"
    pt.font.size = Pt(34 if len(title) < 70 else 25)
    pt.font.bold = True
    pt.font.color.rgb = NAVY if theme in {"htmp", "minimal"} else WHITE

    sub_text = subtitle or summary or f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y')}"
    tb_sub = cover.shapes.add_textbox(Inches(1.25), Inches(3.85), Inches(10.5), Inches(1.6))
    tf_s = tb_sub.text_frame
    tf_s.word_wrap = True
    ps = tf_s.paragraphs[0]
    ps.text = sub_text[:300]
    ps.font.name = "DejaVu Sans"
    ps.font.size = Pt(17)
    ps.font.color.rgb = DARK if theme in {"htmp", "minimal"} else CALLOUT

    tb_date = cover.shapes.add_textbox(Inches(1.25), Inches(6.55), Inches(8.0), Inches(0.4))
    pd_p = tb_date.text_frame.paragraphs[0]
    pd_p.text = f"Ngày lập: {_dt.datetime.now().strftime('%d/%m/%Y %H:%M')}"
    pd_p.font.name = "DejaVu Sans"
    pd_p.font.size = Pt(11)
    pd_p.font.color.rgb = DARK if theme in {"htmp", "minimal"} else CALLOUT

    # 2. KPI + Executive Summary slide (if provided)
    if kpis:
        s_kpi = prs.slides.add_slide(blank_layout)
        _add_chrome(s_kpi, "Tổng quan chỉ số chính")
        paths[str(slide_no)] = ["kpis","summary"]
        n = len(kpis)
        columns = 3 if n > 4 else n
        gap = 0.3
        total_w = 12.0
        card_w = (total_w - gap * (columns - 1)) / columns
        for idx, kpi in enumerate(kpis[:n]):
            x = 0.65 + (idx % columns) * (card_w + gap)
            y = 1.35 + (idx // columns) * 1.8 if n > 4 else 1.55
            card = s_kpi.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(card_w), Inches(1.65 if n > 4 else 2.1)
            )
            card.fill.solid()
            card.fill.fore_color.rgb = CALLOUT
            card.line.color.rgb = SKY

            tb_c = s_kpi.shapes.add_textbox(Inches(x + 0.2), Inches(y + .08), Inches(card_w - 0.4), Inches(1.5))
            tf_c = tb_c.text_frame
            tf_c.word_wrap = True
            p1 = tf_c.paragraphs[0]
            p1.text = kpi["label"].upper()
            p1.font.name = "DejaVu Sans"
            p1.font.size = Pt(11)
            p1.font.bold = True
            p1.font.color.rgb = MUTED

            p2 = tf_c.add_paragraph()
            p2.text = kpi["value"]
            p2.space_before = Pt(8)
            p2.font.name = "DejaVu Sans"
            p2.font.size = Pt(19 if n > 4 or len(kpi["value"]) > 10 else 26)
            p2.font.bold = True
            p2.font.color.rgb = NAVY

            if kpi.get("delta"):
                p3 = tf_c.add_paragraph()
                p3.text = kpi["delta"]
                p3.space_before = Pt(6)
                p3.font.name = "DejaVu Sans"
                p3.font.size = Pt(13)
                p3.font.bold = True
                p3.font.color.rgb = RED if kpi["delta"].strip().startswith("-") else GREEN

        if summary:
            sum_box = s_kpi.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(5 if n > 4 else 4.05), Inches(12.0), Inches(1.8 if n > 4 else 2.4)
            )
            sum_box.fill.solid()
            sum_box.fill.fore_color.rgb = LIGHT_BG
            sum_box.line.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)
            tb_sm = s_kpi.shapes.add_textbox(Inches(0.95), Inches(5.1 if n > 4 else 4.25), Inches(11.4), Inches(1.6 if n > 4 else 2.0))
            tf_sm = tb_sm.text_frame
            tf_sm.word_wrap = True
            p_sm = tf_sm.paragraphs[0]
            p_sm.text = summary[:650]
            p_sm.font.name = "DejaVu Sans"
            p_sm.font.size = Pt(13 if n > 4 else 15)
            p_sm.font.color.rgb = DARK

    from qwen_chat.office.charts import place_chart

    def add_chart(chart):
        slide = prs.slides.add_slide(blank_layout)
        _add_chrome(slide, chart["title"])
        paths[str(slide_no)] = [chart_paths[id(chart)]]
        place_chart(slide, chart, theme=theme)

    planned = slide_no + len(sections) + len(tables) + len(charts or [])
    merges = max(0, planned - expected_slides) if expected_slides else 0
    grouped = {}
    related = set()
    for chart in charts or []:
        pos = chart.get("after_section")
        if not isinstance(pos, int) or not 1 <= pos <= len(sections):
            pos = len(sections)
        else:
            related.add(pos)
        grouped.setdefault(pos, []).append(chart)

    for index, sec in enumerate(sections, 1):
        slide = prs.slides.add_slide(blank_layout)
        _add_chrome(slide, sec["heading"] or title)
        paths[str(slide_no)] = [f"sections.{index}"]
        items = sec["paragraphs"] + sec["bullets"]
        if merges and index in related and 1 <= len(items) <= 3 and sum(map(len, items)) <= 200:
            chart = next(c for c in grouped[index] if c.get("after_section") == index)
            grouped[index].remove(chart)
            paths[str(slide_no)].append(chart_paths[id(chart)])
            place_chart(slide, chart, beside_text=True, theme=theme)
            note = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(8), Inches(1.45), Inches(4.7), Inches(5.2))
            note.fill.solid()
            note.fill.fore_color.rgb = CALLOUT
            note.line.fill.background()
            frame = note.text_frame
            frame.word_wrap = True
            frame.margin_left = frame.margin_right = Inches(.25)
            frame.text = "\n".join(items)
            for i, para in enumerate(frame.paragraphs):
                para.font.name = "DejaVu Sans"
                para.font.size = Pt(14)
                para.font.bold = i == 0
                para.font.color.rgb = SKY if i == 0 else NAVY
                para.space_after = Pt(10)
            merges -= 1
        elif len(items) == 2 and index % 2 and max(map(len, items)) <= 105:
            for i, item in enumerate(items):
                card = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(.65 + i * 6.15),
                                              Inches(1.6), Inches(5.85), Inches(4.7))
                card.fill.solid()
                card.fill.fore_color.rgb = NAVY if i == 0 else CALLOUT
                card.line.fill.background()
                frame = card.text_frame
                frame.word_wrap = True
                frame.margin_left = frame.margin_right = Inches(.4)
                frame.text = f"0{i+1}\n{item}"
                for j, para in enumerate(frame.paragraphs):
                    para.alignment = PP_ALIGN.LEFT
                    para.font.name = "DejaVu Sans"
                    para.font.size = Pt(30 if j == 0 else 18)
                    para.font.bold = j == 0
                    para.font.color.rgb = (WHITE if i == 0 else NAVY) if j else (RGBColor(76,218,205) if not i else SKY)
                    para.space_after = Pt(14)
        elif 1 <= len(items) <= 5 and max(map(len, items)) <= (155 if len(items) <= 3 else 105):
            height = min(2.1, 5.1 / len(items))
            for idx, item in enumerate(items):
                y = 1.45 + idx * height
                for x, width, label, bg, fg in (
                    (0.65, 1.1, f"{idx+1:02}", SKY if idx == 0 else NAVY, WHITE),
                    (1.75, 10.9, "  " + item, CALLOUT if idx == 0 else LIGHT_BG, DARK),
                ):
                    box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y),
                                                 Inches(width), Inches(height - 0.12))
                    box.fill.solid()
                    box.fill.fore_color.rgb = bg
                    box.line.fill.background()
                    box.text_frame.word_wrap = True
                    para = box.text_frame.paragraphs[0]
                    para.alignment = PP_ALIGN.CENTER if x < 1 else PP_ALIGN.LEFT
                    para.text = label
                    para.font.name = "DejaVu Sans"
                    para.font.size = Pt(16 if len(label) < 70 else 14)
                    para.font.bold = idx == 0 or x < 1
                    para.font.color.rgb = fg
        else:
            frame = slide.shapes.add_textbox(Inches(.75), Inches(1.4), Inches(11.8), Inches(5.3)).text_frame
            frame.word_wrap = True
            frame.text = "\n".join(sec["paragraphs"] + ["• " + b for b in sec["bullets"]])
            for para in frame.paragraphs:
                para.font.name = "DejaVu Sans"
                para.font.size = Pt(15)
                para.font.color.rgb = DARK
                para.space_after = Pt(8)
            from pptx.enum.text import MSO_AUTO_SIZE
            frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE

        for chart in grouped.get(index, []):
            add_chart(chart)
    for chart in grouped.get(0, []):
        add_chart(chart)

    # 5. Table slides
    for index, tbl in enumerate(tables,1):
        slide = prs.slides.add_slide(blank_layout)
        _add_chrome(slide, tbl["title"] or title)
        paths[str(slide_no)] = [f"tables.{index}"]
        rows_to_show = tbl["rows"][:12]
        col_count = max(len(tbl["headers"]), max((len(r) for r in rows_to_show), default=0))
        if col_count == 0:
            continue
        shape = slide.shapes.add_table(
            len(rows_to_show) + 1, col_count, Inches(0.65), Inches(1.4), Inches(12.0), Inches(5.2)
        )
        ptbl = shape.table
        for c_idx in range(col_count):
            cell = ptbl.cell(0, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY
            cell.text = tbl["headers"][c_idx] if c_idx < len(tbl["headers"]) else ""
            for p in cell.text_frame.paragraphs:
                p.font.name = "DejaVu Sans"
                p.font.bold = True
                p.font.size = Pt(11.5)
                p.font.color.rgb = WHITE
        for r_idx, row_vals in enumerate(rows_to_show, start=1):
            is_zebra = r_idx % 2 == 0
            for c_idx in range(col_count):
                cell = ptbl.cell(r_idx, c_idx)
                cell.fill.solid()
                cell.fill.fore_color.rgb = LIGHT_BG if is_zebra else WHITE
                val = row_vals[c_idx] if c_idx < len(row_vals) else ""
                cell.text = str(val)
                for p in cell.text_frame.paragraphs:
                    p.font.name = "DejaVu Sans"
                    p.font.size = Pt(10.5)
                    p.font.color.rgb = DARK
                    if c_idx > 0 and _is_numeric_like_text(val):
                        p.alignment = PP_ALIGN.RIGHT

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
    layout: dict | None = None,
    theme: str = "executive",
    filename: str | None = None,
    fmt: str | None = None,
    title: str = "Báo cáo tổng hợp",
    summary: str = "",
    sections: list[dict[str, Any]] | None = None,
    tables: list[dict[str, Any]] | None = None,
    subtitle: str = "",
    kpis: list[dict[str, Any]] | None = None,
    expected_slides: int | None = None,
    expected_pages: int | None = None,
    charts: list[dict[str, Any]] | None = None,
) -> tuple[bytes, str, str]:
    """Build report file bytes in memory. Returns (data, clean_filename, format)."""
    resolved_fmt = _normalize_format(fmt, filename)
    clean_name = _sanitize_filename(filename, resolved_fmt)
    norm_sections = _normalize_sections(sections)
    norm_tables = _normalize_tables(tables)
    norm_kpis = _normalize_kpis(kpis)
    norm_charts = _normalize_charts(charts, tables=norm_tables)
    clean_title = (title or "Báo cáo tổng hợp").strip()
    clean_summary = (summary or "").strip()
    clean_subtitle = (subtitle or "").strip()

    if resolved_fmt == "xlsx":
        data = _build_xlsx(
            clean_title,
            clean_summary,
            norm_sections,
            norm_tables,
            layout=layout,
            theme=theme,
            subtitle=clean_subtitle,
            kpis=norm_kpis,
            charts=norm_charts,
        )
    elif resolved_fmt == "docx":
        data = _build_docx(
            clean_title,
            clean_summary,
            norm_sections,
            norm_tables,
            theme=theme,
            subtitle=clean_subtitle,
            kpis=norm_kpis,
            charts=norm_charts,
            expected_pages=expected_pages,
        )
    elif resolved_fmt == "pdf":
        data = _build_pdf(
            clean_title,
            clean_summary,
            norm_sections,
            norm_tables,
            subtitle=clean_subtitle,
            kpis=norm_kpis,
            charts=norm_charts,
        )
    elif resolved_fmt == "pptx":
        data = _build_pptx(
            clean_title,
            clean_summary,
            norm_sections,
            norm_tables,
            layout=layout,
            theme=theme,
            subtitle=clean_subtitle,
            kpis=norm_kpis,
            charts=norm_charts,
            expected_slides=expected_slides,
        )
    else:
        data = _build_csv(norm_tables, norm_sections)
    return data, clean_name, resolved_fmt


# ---------------------------------------------------------------------------
# CHARTS (.png) — Matplotlib 200 DPI primary, Pillow 2x supersampled fallback
# ---------------------------------------------------------------------------
def _normalize_chart_series(
    labels: list[Any],
    values: list[Any] | None,
    series: list[dict[str, Any]] | None,
) -> tuple[list[str], list[dict[str, Any]]]:
    if len(labels or []) > 24 or len(series or []) > 6:
        raise ValueError("Mỗi biểu đồ tối đa 24 nhãn và 6 chuỗi. Hãy chia thành nhiều biểu đồ.")
    clean_labels = [str(x).strip() for x in (labels or [])]
    if not clean_labels:
        raise ValueError("labels phải có ít nhất 1 phần tử.")
    norm_series: list[dict[str, Any]] = []
    if isinstance(series, list) and series:
        for idx, s in enumerate(series):
            if not isinstance(s, dict):
                raise ValueError("Chuỗi biểu đồ không hợp lệ.")
            s_vals = s.get("values")
            if not isinstance(s_vals, list) or len(s_vals) != len(clean_labels):
                raise ValueError("Số điểm trong chuỗi khác số nhãn.")
            norm_series.append(
                {
                    "name": str(s.get("name") or f"Chuỗi {idx + 1}").strip(),
                    "values": [float(v) for v in s_vals],
                }
            )
    elif isinstance(values, list) and values:
        if len(values) != len(clean_labels):
            raise ValueError("labels và values phải có cùng số lượng phần tử (>= 1).")
        norm_series.append({"name": "", "values": [float(v) for v in values[: len(clean_labels)]]})

    if not norm_series:
        raise ValueError("labels và values (hoặc series) phải có cùng số lượng phần tử (>= 1).")
    return clean_labels, norm_series


def _build_chart_matplotlib(
    *,
    chart_type: str,
    title: str,
    labels: list[str],
    series: list[dict[str, Any]],
    unit: str,
) -> bytes:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["axes.edgecolor"] = "#CBD5E1"
    plt.rcParams["axes.linewidth"] = 0.8

    fig, ax = plt.subplots(figsize=(10.5, 5.8), dpi=200)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")

    multi = len(series) > 1
    ctype = chart_type
    if multi and ctype == "bar":
        ctype = "grouped_bar"

    n = len(labels)
    x = np.arange(n)

    if ctype in ("pie", "donut"):
        vals = [max(0.0, v) for v in series[0]["values"]]
        total = sum(vals)
        if total <= 0:
            plt.close(fig)
            raise ValueError("Biểu đồ tròn yêu cầu tổng giá trị dương.")
        colors = [_CHART_HEX_PALETTE[i % len(_CHART_HEX_PALETTE)] for i in range(n)]
        wedge_kw = {"linewidth": 2.0, "edgecolor": "#FFFFFF"}
        if ctype == "donut":
            wedge_kw["width"] = 0.42
        wedges, _, autotexts = ax.pie(
            vals,
            colors=colors,
            startangle=90,
            counterclock=False,
            autopct=lambda pct: f"{pct:.1f}%" if pct >= 4.5 else "",
            pctdistance=0.78 if ctype == "donut" else 0.65,
            wedgeprops=wedge_kw,
            textprops={"fontsize": 9.5, "color": "#FFFFFF", "fontweight": "bold"},
        )
        if ctype == "donut":
            ax.text(0, 0.06, _fmt_num(total), ha="center", va="center", fontsize=17, fontweight="bold", color="#1E3A8A")
            ax.text(0, -0.14, unit or "Tổng cộng", ha="center", va="center", fontsize=9.5, color="#64748B")
        legend_labels = [f"{lbl[:28]}  ({_fmt_num(v)} • {v / total * 100:.1f}%)" for lbl, v in zip(labels, vals)]
        ax.legend(wedges, legend_labels, loc="center left", bbox_to_anchor=(1.02, 0.5), frameon=False, fontsize=9.5)
        ax.set_aspect("equal")
    elif ctype == "barh":
        vals = series[0]["values"]
        colors = [_CHART_HEX_PALETTE[i % len(_CHART_HEX_PALETTE)] for i in range(n)]
        y_pos = np.arange(n)
        bars = ax.barh(y_pos, vals, color=colors, height=0.62, edgecolor="none", zorder=3)
        ax.set_yticks(y_pos)
        ax.set_yticklabels([lbl[:30] for lbl in labels], fontsize=9.5, color="#1E293B")
        ax.invert_yaxis()
        ax.xaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1", zorder=0)
        ax.set_axisbelow(True)
        max_v = max(max(vals), 1e-9)
        ax.set_xlim(0, max_v * 1.18)
        for bar, val in zip(bars, vals):
            ax.text(
                bar.get_width() + max_v * 0.015,
                bar.get_y() + bar.get_height() / 2,
                _fmt_num(val),
                va="center",
                ha="left",
                fontsize=9,
                fontweight="bold",
                color="#1E3A8A",
            )
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    elif ctype == "stacked_bar":
        bottom = np.zeros(n)
        for s_idx, s in enumerate(series):
            vals = np.array(s["values"], dtype=float)
            color = _CHART_HEX_PALETTE[s_idx % len(_CHART_HEX_PALETTE)]
            ax.bar(x, vals, width=0.58, bottom=bottom, label=s["name"], color=color, zorder=3)
            bottom = bottom + np.maximum(0.0, vals)
        max_v = max(float(np.max(bottom)), 1e-9)
        for xi, tot in zip(x, bottom):
            ax.text(xi, tot + max_v * 0.02, _fmt_num(float(tot)), ha="center", va="bottom", fontsize=8.5, fontweight="bold", color="#1E3A8A")
        ax.set_ylim(0, max_v * 1.16)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1", zorder=0)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=9, rotation=20 if n > 7 else 0, ha="right" if n > 7 else "center")
        ax.legend(frameon=False, loc="upper right", ncol=min(len(series), 4), fontsize=9)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    elif ctype == "grouped_bar":
        m = len(series)
        width = min(0.76 / m, 0.32)
        offsets = (np.arange(m) - (m - 1) / 2.0) * width
        max_v = max(max(max(s["values"]) for s in series), 1e-9)
        for s_idx, s in enumerate(series):
            color = _CHART_HEX_PALETTE[s_idx % len(_CHART_HEX_PALETTE)]
            bars = ax.bar(x + offsets[s_idx], s["values"], width=width * 0.92, label=s["name"], color=color, zorder=3)
            if n * m <= 24:
                for b, v in zip(bars, s["values"]):
                    ax.text(
                        b.get_x() + b.get_width() / 2,
                        b.get_height() + max_v * 0.015,
                        _fmt_num(v),
                        ha="center",
                        va="bottom",
                        fontsize=8,
                        color="#334155",
                    )
        ax.set_ylim(0, max_v * 1.18)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1", zorder=0)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=9, rotation=20 if n > 7 else 0, ha="right" if n > 7 else "center")
        ax.legend(frameon=False, loc="upper right", ncol=min(m, 4), fontsize=9)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    elif ctype == "combo" and len(series) >= 2:
        bar_s = series[0]
        line_s = series[1]
        bars = ax.bar(x, bar_s["values"], width=0.52, color=_CHART_HEX_PALETTE[0], alpha=0.88, label=bar_s["name"], zorder=3)
        max_b = max(max(bar_s["values"]), 1e-9)
        ax.set_ylim(0, max_b * 1.18)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1", zorder=0)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=9, rotation=20 if n > 7 else 0, ha="right" if n > 7 else "center")
        ax.spines["top"].set_visible(False)

        ax2 = ax.twinx()
        ax2.plot(x, line_s["values"], color=_CHART_HEX_PALETTE[3], marker="o", linewidth=2.6, markersize=6, label=line_s["name"], zorder=4)
        ax2.spines["top"].set_visible(False)
        for xi, v in zip(x, line_s["values"]):
            ax2.annotate(_fmt_num(v), (xi, v), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8.5, fontweight="bold", color="#B45309")
        h1, l1 = ax.get_legend_handles_labels()
        h2, l2 = ax2.get_legend_handles_labels()
        ax.legend(h1 + h2, l1 + l2, frameon=False, loc="upper right", fontsize=9)
    elif ctype == "line":
        all_vals = [v for s in series for v in s["values"]]
        min_v, max_v = min(all_vals), max(all_vals)
        span = max(max_v - min_v, 1e-9)
        for s_idx, s in enumerate(series):
            color = _CHART_HEX_PALETTE[s_idx % len(_CHART_HEX_PALETTE)]
            ax.plot(x, s["values"], color=color, marker="o", linewidth=2.6, markersize=6.5, label=s["name"] or None, zorder=3)
            if not multi:
                ax.fill_between(x, s["values"], min(0.0, min_v), color=color, alpha=0.08, zorder=2)
            if n <= 14:
                for xi, v in zip(x, s["values"]):
                    ax.annotate(
                        _fmt_num(v),
                        (xi, v),
                        textcoords="offset points",
                        xytext=(0, 8),
                        ha="center",
                        fontsize=8.5,
                        fontweight="bold" if not multi else "normal",
                        color=color,
                    )
        ax.set_ylim(min(0.0, min_v - span * 0.1), max_v + span * 0.18)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1", zorder=0)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=9, rotation=20 if n > 7 else 0, ha="right" if n > 7 else "center")
        if multi:
            ax.legend(frameon=False, loc="upper right", ncol=min(len(series), 4), fontsize=9)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    else:
        # Single-series vertical bar
        vals = series[0]["values"]
        colors = [_CHART_HEX_PALETTE[i % len(_CHART_HEX_PALETTE)] for i in range(n)]
        bars = ax.bar(x, vals, width=0.56, color=colors, edgecolor="none", zorder=3)
        max_v = max(max(vals), 1e-9)
        ax.set_ylim(0, max_v * 1.18)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1", zorder=0)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=9.5, rotation=20 if n > 7 else 0, ha="right" if n > 7 else "center")
        for bar, val in zip(bars, vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + max_v * 0.02,
                _fmt_num(val),
                ha="center",
                va="bottom",
                fontsize=9,
                fontweight="bold",
                color="#1E3A8A",
            )
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    fig.suptitle(title.strip()[:82], x=0.04, y=0.96, ha="left", fontsize=14.5, fontweight="bold", color="#1E3A8A")
    if unit and ctype != "donut":
        fig.text(0.04, 0.905, f"Đơn vị: {unit}", ha="left", fontsize=9.5, color="#64748B")

    fig.tight_layout(rect=(0.01, 0.01, 0.99, 0.88))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200, facecolor="#FFFFFF")
    plt.close(fig)
    return buf.getvalue()


def _build_chart_pillow_fallback(
    *,
    chart_type: str,
    title: str,
    labels: list[str],
    series: list[dict[str, Any]],
    unit: str,
) -> bytes:
    """Clean Pillow fallback when matplotlib is unavailable (e.g. minimal host env)."""
    from PIL import Image, ImageDraw, ImageFont

    if chart_type in {"pie", "donut", "barh"} and len(series) > 1:
        raise ValueError("Trình vẽ dự phòng không hỗ trợ nhiều chuỗi cho kiểu biểu đồ này.")
    clean_labels = labels
    clean_vals = series[0]["values"]
    ctype = chart_type
    width = max(1100, 160 + 100 * len(labels))
    height = max(640, 190 + 34 * len(labels)) if ctype in {"pie", "donut", "barh"} else 640
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    reg_path = _find_font(_FONT_REGULAR_CANDIDATES)
    bold_path = _find_font(_FONT_BOLD_CANDIDATES)
    font_title = ImageFont.truetype(bold_path or reg_path, 24) if reg_path else ImageFont.load_default()
    font_label = ImageFont.truetype(reg_path, 15) if reg_path else ImageFont.load_default()
    font_small = ImageFont.truetype(reg_path, 13) if reg_path else ImageFont.load_default()

    draw.text((48, 28), title.strip()[:72], fill=(30, 58, 138), font=font_title)
    if unit:
        draw.text((48, 60), f"Đơn vị: {unit}", fill=(100, 116, 139), font=font_small)

    if ctype in ("pie", "donut"):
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
                    fill=(30, 41, 59),
                    font=font_label,
                )
        if ctype == "donut":
            inner = int(radius * 0.52)
            draw.ellipse([cx - inner, cy - inner, cx + inner, cy + inner], fill=(255, 255, 255))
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
            draw.text((36, cy - 9), lbl[:24], fill=(30, 41, 59), font=font_label)
            draw.text((left + bw + 8, cy - 9), _fmt_num(val), fill=(30, 58, 138), font=font_small)
    else:
        left, top, right, bottom = 95, 110, width - 55, height - 110
        stacked = ctype == "stacked_bar"
        rows = list(zip(*(group["values"] for group in series)))
        low = min(0, min(min(row) for row in rows))
        if stacked and low < 0:
            raise ValueError("Trình vẽ dự phòng không hỗ trợ cột chồng âm.")
        high = max(0, max((sum if stacked else max)(row) for row in rows))
        span = high - low or 1
        def ordinate(value):
            return bottom - round((value - low) * (bottom - top) / span)

        for step in range(5):
            tick = low + span * step / 4
            y = ordinate(tick)
            draw.line([left, y, right, y], fill=(226, 232, 240), width=1)
            draw.text((18, y - 8), _fmt_num(tick), fill=(100, 116, 139), font=font_small)
        draw.line([left, ordinate(0), right, ordinate(0)], fill=(148, 163, 184), width=2)
        slot = (right - left) / len(labels)
        centers = [left + (i + .5) * slot for i in range(len(labels))]
        for cx, label in zip(centers, labels):
            draw.text((cx, bottom + 12), label[:14], anchor="mt", fill="#1e293b", font=font_small)
        columns = 1 if stacked or ctype == "combo" else len(series)
        bw = min(68, slot * .75 / columns)
        for j, group in enumerate(series):
            color = _CHART_PALETTE[j % len(_CHART_PALETTE)]
            if len(series) > 1:
                x = left + j * (right - left) / len(series)
                draw.rectangle([x, bottom + 55, x + 16, bottom + 71], fill=color)
                draw.text((x + 22, bottom + 55), group["name"], fill="#1e293b", font=font_small)
            if ctype == "line" or (ctype == "combo" and j == 1):
                points = [(cx, ordinate(row[j])) for cx, row in zip(centers, rows)]
                if len(points) > 1:
                    draw.line(points, fill=color, width=4)
                for x, y in points:
                    draw.ellipse([x-5, y-5, x+5, y+5], fill=color)
                continue
            for cx, row in zip(centers, rows):
                base = sum(row[:j]) if stacked else 0
                y1, y2 = sorted((ordinate(base), ordinate(base + row[j])))
                x = cx - bw * columns / 2 + (0 if stacked else j * bw)
                draw.rectangle([x, y1, x+bw-1, y2], fill=color)
                if len(series) == 1:
                    draw.text((cx, y1 - 6), _fmt_num(row[j]), anchor="mb", fill="#1e3a8a", font=font_small)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_chart_png_bytes(
    *,
    chart_type: str = "bar",
    title: str = "Biểu đồ",
    labels: list[str],
    values: list[float] | None = None,
    series: list[dict[str, Any]] | None = None,
    unit: str = "",
) -> bytes:
    """Render a crisp Unicode PNG chart via Matplotlib (200 DPI) with Pillow fallback."""
    clean_labels, norm_series = _normalize_chart_series(labels, values, series)
    ctype = (chart_type or "bar").strip().lower()
    if ctype == "combo" and len(norm_series) != 2:
        raise ValueError("Biểu đồ combo cần đúng hai chuỗi dữ liệu.")
    if ctype not in _SUPPORTED_CHART_TYPES:
        ctype = "bar"
    try:
        return _build_chart_matplotlib(
            chart_type=ctype,
            title=title,
            labels=clean_labels,
            series=norm_series,
            unit=unit,
        )
    except ImportError:
        return _build_chart_pillow_fallback(
            chart_type=ctype,
            title=title,
            labels=clean_labels,
            series=norm_series,
            unit=unit,
        )


def _preview_payload(pdf: bytes):
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).with_name("deck_preview.py"))],
            input=pdf, capture_output=True, timeout=15, check=True,
        )
        return result.stdout, "json"
    except (OSError, subprocess.SubprocessError):
        log.warning("Using PDF viewer fallback")
        return pdf, "pdf"


def _preview_webp_pages(pdf: bytes):
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).with_name("deck_preview.py")), "--webp"],
            input=pdf, capture_output=True, timeout=20, check=True,
        )
        parsed = json.loads(result.stdout)
        pages = parsed.get("pages") if isinstance(parsed, dict) else None
        if isinstance(pages, list) and pages:
            return pages
    except (OSError, subprocess.SubprocessError, ValueError):
        log.warning("WebP per-page preview unavailable, falling back")
    return None


def _pdf_page_count(pdf):
    result = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).with_name("deck_preview.py")), "--count"],
        input=pdf, capture_output=True, timeout=10, check=True,
    )
    return int(result.stdout)


def verified_slide_count(data, target=None):
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as deck:
        count = sum(bool(re.fullmatch(r"ppt/slides/slide[0-9]+.xml", n)) for n in deck.namelist())
    if target and target >= 2 and count != target:
        action = "giảm" if count > target else "tăng"
        raise ValueError(
            f"Đã dựng {count} slide, yêu cầu {target}. Chưa lưu file. "
            f"Gọi lại generate_report_file ngay, {action} {abs(count-target)} mục sections "
            "nếu giữ nguyên số biểu đồ, bảng và trang KPI. Gộp ý liên quan để giữ đủ nội dung."
        )
    return count


async def save_generated_file_for_user(
    *,
    user_id: str,
    data: bytes,
    filename: str,
    fmt: str,
    preview_office: bool = False,
    revision: dict | None = None,
    expected_slides: int | None = None,
) -> dict[str, Any]:
    """Persist generated bytes into Open WebUI UPLOAD_DIR and register ownership in Files table."""
    from open_webui.config import UPLOAD_DIR
    from open_webui.models.files import FileForm, Files

    extra = {}
    record_data = {"status": "completed"}
    if revision:
        record_data["office_source"] = {"plan":revision["plan"], "layout":revision["layout"]}
        extra.update(version=revision["version"], parent_id=revision["parent_id"],
                     theme=revision["plan"]["theme"], metric_checks=len(revision["checks"]))
    # Only the report writer may request conversion, never sandbox outputs or uploads.
    review_images = None
    if preview_office and fmt in {"pptx", "docx", "xlsx"}:
        if fmt == "pptx":
            actual_slides = verified_slide_count(data)
            extra["slide_count"] = actual_slides
            if expected_slides and expected_slides >= 2 and actual_slides != expected_slides:
                extra["slide_count_warning"] = (
                    f"Tệp đã lưu có {actual_slides} slide (mục tiêu {expected_slides} slide)."
                )
        try:
            if fmt == "xlsx":
                from qwen_chat.office.preview import workbook_preview
                payload = await asyncio.to_thread(workbook_preview, data)
                kind = "workbook"
            else:
                payload = await asyncio.to_thread(_docx_bytes_to_pdf_via_libreoffice, data, fmt)
                if not payload or not payload.startswith(b"%PDF"):
                    raise ValueError("Office conversion unavailable")
                kind = "pdf"
                if fmt == "docx":
                    try:
                        from qwen_chat.office.pagination import fit_pages
                        data, payload, extra["page_count"] = await asyncio.to_thread(
                            fit_pages, data, payload, revision["plan"].get("expected_pages") if revision else None,
                            count=_pdf_page_count, render=_docx_bytes_to_pdf_via_libreoffice,
                        )
                    except (OSError, ValueError, subprocess.SubprocessError):
                        log.warning("Không xác minh được số trang trong bản xem trước Word.")
                if fmt == "pptx":
                    webp_pages = await asyncio.to_thread(_preview_webp_pages, payload)
                    if webp_pages:
                        import base64
                        stem = Path(filename).stem
                        review_images = [page["full"] for page in webp_pages]
                        run_vision = bool(
                            revision and os.getenv("QWEN_OFFICE_VISION", "1").lower() not in {"0", "off", "false"}
                        )
                        save_coro = asyncio.gather(
                            *(
                                save_generated_file_for_user(
                                    user_id=user_id,
                                    filename=f"{stem}.slide-{idx:02d}.webp",
                                    fmt="webp",
                                    data=base64.b64decode(page["full"]),
                                )
                                for idx, page in enumerate(webp_pages, 1)
                            )
                        )
                        if run_vision:
                            from qwen_chat.office.review import review_pages
                            saved_pages, vr_res = await asyncio.gather(
                                save_coro, review_pages(review_images), return_exceptions=True
                            )
                            if isinstance(saved_pages, Exception):
                                raise saved_pages
                            if not isinstance(vr_res, Exception):
                                extra["visual_review"] = vr_res
                        else:
                            saved_pages = await save_coro
                        page_ids = [p["file_id"] for p in saved_pages]
                        manifest = json.dumps(
                            {"version": 2, "thumbs": [page["thumb"] for page in webp_pages]}
                        ).encode("utf-8")
                        preview = await save_generated_file_for_user(
                            user_id=user_id,
                            filename=f"{stem}.preview.json",
                            fmt="json",
                            data=manifest,
                        )
                        extra.update(
                            preview_format="webp_pages",
                            preview_id=preview["file_id"],
                            preview_pages=page_ids,
                        )
                    else:
                        payload, kind = await asyncio.to_thread(_preview_payload, payload)
            if "preview_id" not in extra:
                suffix = "pdf" if kind == "pdf" else "json"
                preview = await save_generated_file_for_user(
                    user_id=user_id, filename=Path(filename).stem + ".preview." + suffix, fmt=suffix, data=payload
                )
                extra.update(preview_format=kind, preview_id=preview["file_id"])
                if kind == "json":
                    review_images = payload
        except Exception as exc:
            log.warning("Office preview unavailable fmt=%s error=%s", fmt, type(exc).__name__)
    if revision and fmt == "docx":
        expected = revision["plan"].get("expected_pages")
        actual = extra.get("page_count")
        if expected and actual != expected:
            observed = f"có {actual} trang" if actual else "chưa xác minh được số trang"
            extra["page_count_warning"] = f"Bản xem trước Word {observed}. Yêu cầu là {expected} trang."
    if revision and extra.get("preview_id") and "visual_review" not in extra and os.getenv("QWEN_OFFICE_VISION", "1").lower() not in {"0", "off", "false"}:
        try:
            from qwen_chat.office.review import review_pages
            if review_images is not None:
                extra["visual_review"] = await review_pages(review_images)
            else:
                if fmt == "xlsx":
                    pdf = await asyncio.to_thread(_docx_bytes_to_pdf_via_libreoffice, data, fmt)
                elif fmt == "docx":
                    pdf = payload
                else:
                    pdf = None
                if pdf:
                    images, image_type = await asyncio.to_thread(_preview_payload, pdf)
                    if image_type == "json":
                        extra["visual_review"] = await review_pages(images)
        except Exception as exc:
            log.warning("Office review unavailable: %s", type(exc).__name__)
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
            data=record_data,
            meta={
                "name": filename,
                "content_type": mime,
                "size": len(data),
                "generated_by": "qwen_chat",
                **extra,
            },
        ),
    )
    if not record:
        disk_path.unlink(missing_ok=True)
        raise RuntimeError("Không đăng ký được tệp")
    saved_id = record.id
    url = f"/api/v1/files/{saved_id}/content"
    return {
        "ok": True,
        "file_id": saved_id,
        "filename": filename,
        "format": fmt,
        "size_bytes": len(data),
        **{k:extra[k] for k in ("theme","version","metric_checks","visual_review","page_count") if k in extra},
        **({"slide_count": extra["slide_count"]} if "slide_count" in extra else {}),
        **({"warning": extra["page_count_warning"]} if "page_count_warning" in extra else {}),
        **({"warning": extra["slide_count_warning"]} if "slide_count_warning" in extra else {}),
        "download_url": url,
        "markdown_link": f"[Tải {filename}]({url})",
        "markdown_image": f"![{Path(filename).stem}]({url})" if fmt == "png" else None,
    }


GENERATE_REPORT_TOOL_SPEC: dict[str, Any] = {
    "name": "generate_report_file",
    "description": (
        "Tạo file báo cáo doanh nghiệp trình bày đẹp (.xlsx, .docx, .pdf, .pptx, .csv) hỗ trợ đầy đủ tiếng Việt, "
        "thẻ KPI nổi bật, hộp tóm tắt, bảng có định dạng số/công thức Excel và nhúng trực tiếp biểu đồ. "
        "Trả về markdown_link để chèn vào câu trả lời cho người dùng tải về."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "theme": {"type": "string", "enum": list(THEMES), "description": "Mẫu Office: executive điều hành, industrial sản xuất, minimal tối giản, htmp có logo khi người dùng yêu cầu."},
            "response_mode": RESPONSE_MODE,
            "data_ref": {"type": "string", "description": "Tùy chọn: mã tham chiếu dữ liệu (vd 'rc_1') do run_code trả về từ report_data.json để nạp trực tiếp tables/kpis mà không truyền lại các trường đã có trong data_ref."},
            "target_slides": {"type": "integer", "minimum": 2, "maximum": 60, "description": "Tùy chọn (PPTX): chỉ điền khi người dùng yêu cầu chính xác số slide cụ thể (từ 2 trở lên, vd 10, 15). Để trống nếu chỉ nói chung 'tạo 1 slide pp' / 'làm bài thuyết trình'."},
            "target_pages": {"type": "integer", "minimum": 2, "maximum": 60, "description": "Tùy chọn (DOCX): chỉ điền khi người dùng yêu cầu chính xác số trang cụ thể (từ 2 trở lên, vd 5). Để trống nếu không ép cứng số trang."},
            "filename": {"type": "string", "description": "Tên file mong muốn, ví dụ 'bao-cao-thang-12.xlsx', '.docx', '.pdf', '.pptx', '.csv'."},
            "format": {"type": "string", "enum": ["xlsx", "docx", "pdf", "pptx", "csv"], "description": "Định dạng file đầu ra."},
            "title": {"type": "string", "description": "Tiêu đề chính của báo cáo."},
            "subtitle": {"type": "string", "description": "Phụ đề hoặc đơn vị/kỳ báo cáo (tùy chọn)."},
            "summary": {"type": "string", "description": "Đoạn tóm tắt điều hành ngắn gọn (tùy chọn)."},
            "kpis": {
                "type": "array",
                "description": "Các thẻ KPI nổi bật đầu báo cáo (tùy chọn, tối đa 6 thẻ).",
                "maxItems": MAX_KPIS,
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "value": {"type": "string"},
                        "delta": {"type": "string", "description": "Biến động, ví dụ '+12.5%' hoặc '-3.2%'."},
                    },
                    "required": ["label", "value"],
                },
            },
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
                        "sum_cols": {"type": "array", "items": {"type": ["string", "integer"]}, "description": "Excel: chỉ rõ tên cột hoặc chỉ số đếm từ 0 (cột 0 dành cho nhãn) cần công thức SUM, chỉ dùng cho đại lượng cộng được. Bỏ trống nếu không cần tổng."},
                        "rows": {"type": "array", "items": {"type": "array"}},
                    },
                },
            },
            "charts": {
                "type": "array",
                "description": "Biểu đồ nhúng trực tiếp vào báo cáo Word/PDF/PPTX/Excel (tùy chọn).",
                "items": {
                    "type": "object",
                    "properties": {
                        "after_section": {"type": "integer", "description": "PPTX: xen biểu đồ sau mục liên quan, tính từ 1."},
                        "table_index": {"type": "integer", "description": "Tùy chọn: lấy trực tiếp dữ liệu từ bảng số N (tính từ 1) thay vì lặp lại labels/values."},
                        "label_col": {"description": "Cột nhãn khi dùng table_index (chỉ số từ 0 hoặc tên tiêu đề cột, mặc định 0)."},
                        "value_cols": {"type": "array", "description": "Bắt buộc chỉ rõ cột giá trị nếu bảng có hơn 2 cột khi dùng table_index (chỉ số từ 0 hoặc tên cột)."},
                        "chart_type": {"type": "string", "enum": ["bar", "barh", "line", "pie", "donut", "grouped_bar", "stacked_bar", "combo"]},
                        "title": {"type": "string"},
                        "labels": {"type": "array", "items": {"type": "string"}},
                        "values": {"type": "array", "items": {"type": "number"}},
                        "series": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "values": {"type": "array", "items": {"type": "number"}},
                                },
                            },
                        },
                        "unit": {"type": "string"},
                    },
                    "required": ["title"],
                },
            },
        },
        "required": ["title"],
    },
}

CREATE_CHART_TOOL_SPEC: dict[str, Any] = {
    "name": "create_chart_image",
    "description": (
        "Vẽ biểu đồ PNG 200 DPI sắc nét (bar, barh, line, pie, donut, grouped_bar, stacked_bar, combo) "
        "hỗ trợ tiếng Việt, đơn chuỗi (values) hoặc đa chuỗi (series), trả về markdown_image để hiển thị ngay trong chat."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "chart_type": {
                "type": "string",
                "enum": ["bar", "barh", "line", "pie", "donut", "grouped_bar", "stacked_bar", "combo"],
                "description": "Loại biểu đồ.",
            },
            "title": {"type": "string", "description": "Tiêu đề biểu đồ."},
            "labels": {"type": "array", "items": {"type": "string"}, "description": "Nhãn từng nhóm/mốc."},
            "values": {"type": "array", "items": {"type": "number"}, "description": "Giá trị số (cho biểu đồ 1 chuỗi)."},
            "series": {
                "type": "array",
                "description": "Nhiều chuỗi dữ liệu (cho grouped_bar, stacked_bar, line nhiều đường, combo cột+đường).",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "values": {"type": "array", "items": {"type": "number"}},
                    },
                    "required": ["name", "values"],
                },
            },
            "unit": {"type": "string", "description": "Đơn vị tính hiển thị (tùy chọn)."},
            "filename": {"type": "string", "description": "Tên file ảnh PNG (tùy chọn)."},
        },
        "required": ["title", "labels"],
    },
}
