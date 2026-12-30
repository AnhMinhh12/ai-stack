"""Create downloadable office files from verified ERP display blocks."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from math import isfinite
from pathlib import Path
import re
import subprocess
import tempfile

from .presentation import format_date_vn
from .semantic_retriever import normalize_text


FILE_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


def requested_formats(question: str) -> tuple[str, ...]:
    """Offer Excel immediately and let the user request Word/PDF by clicking."""
    return ("xlsx", "docx", "pdf")


def requests_complete_excel(question: str) -> bool:
    text = normalize_text(question)
    return bool(re.search(r"\b(?:excel|xlsx)\b", text) and re.search(r"\b(?:toan bo|tat ca|day du)\b", text))


def clean_numeric_str(value):
    """Format numeric values without trailing redundant zeros."""
    if isinstance(value, Decimal):
        s = format(value, "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s or "0"
    if isinstance(value, float):
        s = f"{value:.10f}".rstrip("0").rstrip(".")
        return s or "0"
    if isinstance(value, str) and re.match(r"^-?\d+\.\d+$", value):
        s = value.rstrip("0").rstrip(".")
        return s or "0"
    return value


def blocks_from_rows(payload):
    """Adapt a single verified ERP tool result to the shared table format."""
    if not isinstance(payload, dict) or payload.get("status") not in (None, "success"):
        return []
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        return []
    raw_keys = list(rows[0])
    if not raw_keys or any(set(row) != set(raw_keys) for row in rows):
        return []
    keys = [k for k in raw_keys if k not in ("total", "total_lines")]
    if not keys:
        keys = raw_keys
    cleaned_rows = [
        {k: clean_numeric_str(row.get(k)) for k in keys}
        for row in rows
    ]
    requested = payload.get("requested_columns") or []
    labels = {
        item.get("field"): item.get("label")
        for item in requested if isinstance(item, dict) and item.get("field")
    }
    field_labels = {
        "stt": "STT",
        "so_ct": "Số CT",
        "ngay_ct": "Ngày CT",
        "so_phieu": "Số phiếu",
        "ngay_lap": "Ngày lập",
        "nguoi_lap": "Người lập",
        "trang_thai": "Trạng thái",
        "ghi_chu": "Ghi chú",
        "ma_kh": "Mã KH",
        "ten_kh": "Tên khách hàng",
        "ma_ncc": "Mã NCC",
        "ten_ncc": "Tên nhà cung cấp",
        "ma_vt": "Mã vật tư",
        "ten_vt": "Tên vật tư",
        "ma_sp": "Mã SP",
        "ten_sp": "Tên sản phẩm",
        "dvt": "ĐVT",
        "loai_vt": "Loại vật tư",
        "so_luong": "Số lượng",
        "so_luong_dat": "SL đặt",
        "tong_so_luong_dat": "Tổng SL đặt",
        "so_don_hang": "Số đơn hàng",
        "sl_nhap": "SL nhập",
        "sl_xuat": "SL xuất",
        "so_luong_ton": "Tồn kho",
        "gia": "Đơn giá",
        "gia2": "Đơn giá",
        "don_gia": "Đơn giá",
        "tien2": "Tiền hàng",
        "tong_gia_tri": "Tổng giá trị",
        "doanh_thu": "Doanh thu",
        "tong_doanh_thu": "Tổng doanh thu",
        "tien_thanh_toan": "Tiền thanh toán",
        "ma_kho": "Mã kho",
        "ten_kho": "Tên kho",
        "ma_kho_xuat": "Kho xuất",
        "ma_kho_nhap": "Kho nhập",
        "so_phieu_iqc": "Số phiếu IQC",
        "ngay_kiem": "Ngày kiểm",
        "so_lo": "Số lô",
        "ma_lo": "Mã lô",
        "so_luong_lo": "SL lô",
        "so_luong_mau": "SL mẫu",
        "chi_tieu": "Chỉ tiêu kiểm tra",
        "ma_chi_tieu": "Chỉ tiêu",
        "gia_tri_do": "Giá trị đo",
        "gia_tri": "Giá trị đo",
        "ket_qua": "Kết quả",
        "kq_danh_gia": "Đánh giá",
        "so_luong_ng": "SL phế phẩm (NG)",
        "ma_loi": "Mã lỗi",
        "ten_loi": "Tên lỗi",
        "nguyen_nhan": "Nguyên nhân",
        "so_luong_dm": "Định mức BOM",
        "ty_le_hao_hut": "Hao hụt (%)",
        "ty_le_tron": "Tỷ lệ trộn (%)",
        "bom_version": "BOM Ver",
        "ma_khuon": "Mã khuôn",
        "ten_khuon": "Tên khuôn",
        "tinh_trang_khuon": "Tình trạng",
        "so_shot": "Số shot đã chạy",
        "so_shot_da_chay": "Shot đã chạy",
        "so_shot_dinh_muc": "Shot định mức",
        "tuoi_tho_shot_dinh_muc": "Shot định mức",
        "so_shot_con_lai": "Shot còn lại",
        "so_cavity": "Số cavity",
        "loai_gate": "Loại gate",
        "so_cong_hot": "Cổng hot",
        "so_cong_van_dau": "Cổng van dầu",
        "ngay_su_dung": "Ngày sử dụng",
        "ngay_bao_hiem": "Ngày bảo hiểm",
        "ma_may": "Mã máy",
        "ten_may": "Tên máy",
        "ma_ca": "Ca SX",
        "thoi_gian_dung": "Dừng máy (phút)",
        "work_order": "Lệnh sản xuất (LSX)",
        "ma_wo": "Số WO",
        "schedule_code": "Mã lịch SX (WO)",
        "so_luong_ke_hoach": "SL kế hoạch",
        "so_luong_hoan_thanh": "SL hoàn thành",
        "pallet_id": "Mã Pallet",
        "so_thung": "Số thùng",
        "ngay_dong_thung": "Ngày đóng gói",
        "nguoi_dong": "Người đóng",
        "ngay_giao": "Ngày giao",
        "so_luong_giao": "SL đã giao",
        "ty_le_giao": "Tỷ lệ giao (%)",
    }
    columns = [{"key": key, "label": labels.get(key) or field_labels.get(key) or key, "type": "text"} for key in keys]
    total = payload.get("total_rows")
    if not isinstance(total, int):
        total = payload.get("row_count")
    report = payload.get("report") or {}
    title = report.get("title") if isinstance(report, dict) else None
    blocks = [{
        "type": "table", "title": title or "Kết quả ERP", "columns": columns, "rows": cleaned_rows,
        "total_rows": total, "has_more": bool(payload.get("has_more") or payload.get("truncated")),
    }]
    summary = payload.get("summary")
    if isinstance(summary, dict) and summary:
        labels = {
            "total_records": "Tổng số dòng", "total_quantity": "Tổng số lượng",
            "tong_so_luong": "Tổng số lượng", "tong_doanh_thu": "Tổng doanh thu",
            "total_revenue": "Tổng doanh thu", "so_luong_ton": "Số lượng tồn",
            "dvt": "Đơn vị tính",
        }
        details = ", ".join(
            f"{labels.get(key, key)}: {clean_numeric_str(value)}" for key, value in summary.items()
            if isinstance(value, (str, int, float, Decimal)) and not isinstance(value, bool)
        )
        if details:
            blocks.insert(0, {"type": "summary", "text": f"Thống kê ERP — {details}"})
    # 1. Nhập kho theo ngày
    qty_key = "sl_nhap" if "sl_nhap" in keys else ("so_luong" if "so_luong" in keys and "ngay_ct" in keys and "ma_kho" in keys else None)
    if qty_key and "ngay_ct" in keys:
        units = {str(row.get("dvt") or "PCS") for row in rows}
        grouped = {}
        for row in rows:
            try:
                value = float(row[qty_key])
            except (TypeError, ValueError):
                grouped = {}
                break
            if not isfinite(value):
                grouped = {}
                break
            day = str(row.get("ngay_ct") or "")
            grouped[day] = grouped.get(day, 0) + value
        if len(grouped) > 1:
            unit = next(iter(units)) if units else "PCS"
            partial = blocks[-1]["has_more"] or (isinstance(total, int) and total > len(rows))
            blocks.append({
                "type": "chart", "chart_type": "line", "allowed_chart_types": ["bar", "line"],
                "title": "Số lượng nhập theo ngày", "x": {"label": "Ngày nhập"},
                "series": [{"label": "Số lượng nhập", "unit": unit}],
                "points": [{"category": day, "quantity": value} for day, value in sorted(grouped.items())],
                "scope": f"{len(rows)} dòng đang hiển thị" if partial else "Toàn bộ dòng trong bảng",
            })

    # 2. Tồn kho theo khuôn / Die
    elif ("die_no" in keys or "mold" in keys) and "so_luong" in keys and len(rows) >= 2:
        cat_key = "die_no" if "die_no" in keys else "mold"
        points = []
        for row in rows:
            try:
                val = float(row["so_luong"])
                if isfinite(val) and val > 0:
                    lbl = str(row.get(cat_key) or "Khác").strip()
                    points.append({"category": f"Khuôn/Die {lbl}" if not lbl.lower().startswith("khuon") else lbl, "quantity": val})
            except (TypeError, ValueError):
                pass
        if len(points) >= 2:
            blocks.append({
                "type": "chart", "chart_type": "pie", "allowed_chart_types": ["pie", "bar", "line"],
                "title": "Cơ cấu tồn kho tem thành phẩm theo Khuôn / Die", "x": {"label": "Khuôn / Die"},
                "series": [{"label": "Số lượng tồn", "unit": "PCS"}],
                "points": points,
                "scope": "Tem thành phẩm active ERP/MES",
            })

    # 3. Tồn kho theo từng kho
    elif "ma_kho" in keys and "ton_kho" in keys and len(rows) >= 2:
        points = []
        for row in rows:
            try:
                val = float(row["ton_kho"])
                if isfinite(val) and val > 0:
                    points.append({"category": str(row.get("ma_kho")).strip(), "quantity": val})
            except (TypeError, ValueError):
                pass
        if len(points) >= 2:
            blocks.append({
                "type": "chart", "chart_type": "bar", "allowed_chart_types": ["bar", "pie", "line"],
                "title": "Phân bổ tồn kho theo từng kho", "x": {"label": "Kho hàng"},
                "series": [{"label": "Số lượng tồn", "unit": "PCS"}],
                "points": points,
                "scope": "Số dư sổ sách kho",
            })

    # 4. So sánh DO và FCST
    elif "chi_tieu" in keys and "hien_tai" in keys and len(rows) >= 1:
        for row in rows:
            ct = str(row.get("chi_tieu") or "").strip()
            try:
                cur_val = float(row["hien_tai"])
                prev_val = float(row["ban_truoc"])
            except (KeyError, TypeError, ValueError):
                continue
            if not ct or not isfinite(cur_val) or not isfinite(prev_val):
                continue
            blocks.append({
                "type": "chart", "chart_type": "bar", "allowed_chart_types": ["bar", "line"],
                "title": f"So sánh {ct} với bản trước", "x": {"label": "Phiên bản"},
                "series": [{"label": "Số lượng", "unit": "PCS"}],
                "points": [{"category": "Bản trước", "quantity": prev_val},
                           {"category": "Hiện tại", "quantity": cur_val}],
                "scope": "Đối sánh 2 đợt cập nhật",
            })

    # 5. Trạng thái kiểm định QC
    elif ("status_qc" in keys or "form_name" in keys) and "so_luong" in keys and len(rows) >= 1:
        cat_key = "form_name" if "form_name" in keys else "status_qc"
        points = []
        for row in rows:
            try:
                val = float(row["so_luong"])
                if isfinite(val) and val > 0:
                    points.append({"category": str(row.get(cat_key) or "QC").strip(), "quantity": val})
            except (TypeError, ValueError):
                pass
        if points:
            blocks.append({
                "type": "chart", "chart_type": "pie", "allowed_chart_types": ["pie", "bar", "line"],
                "title": "Tỷ lệ kiểm định chất lượng tem thành phẩm", "x": {"label": "Trạng thái"},
                "series": [{"label": "Số lượng tem", "unit": "PCS"}],
                "points": points,
                "scope": "Giám định OQC",
            })
    return blocks


def _tables(blocks):
    return [block for block in blocks if block.get("type") == "table" and block.get("columns")]


def _as_cell(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return format_date_vn(value)
    if isinstance(value, str):
        return format_date_vn(value)
    return value if isinstance(value, (int, float, bool)) else str(value)


def _scope_note(block):
    count = len(block.get("rows") or [])
    total = block.get("total_rows")
    if block.get("ranked_top"):
        return f"Đã xuất Top {count} kết quả theo yêu cầu."
    if block.get("has_more") or (isinstance(total, int) and total > count):
        return f"Chỉ xuất {count} dòng đã trả về; báo cáo có thêm dòng chưa được xuất."
    return f"Số dòng xuất: {count}."


def _xlsx(blocks):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.remove(book.active)
    for index, block in enumerate(_tables(blocks), start=1):
        if block.get("excel_rows"):
            rows = block["excel_rows"]
            block = dict(block, rows=rows, total_rows=len(rows), has_more=False)
        title = re.sub(r"[\\/*?:\[\]]", " ", str(block.get("title") or "Báo cáo"))[:25]
        sheet = book.create_sheet(f"{index} {title}"[:31])
        columns = block["columns"]
        sheet.append([str(column.get("label") or column["key"]) for column in columns])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row_number, row in enumerate(block.get("rows") or [], start=2):
            values = [_as_cell(row.get(column["key"])) for column in columns]
            sheet.append(values)
            # ERP text is data, even when it starts with an Excel formula marker.
            for column_number, value in enumerate(values, start=1):
                if isinstance(value, str):
                    sheet.cell(row_number, column_number).data_type = "s"
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(sheet.max_row, 1)}"
        for column_index, column in enumerate(columns, start=1):
            width = max(len(str(column.get("label") or column["key"])), *(len(str(_as_cell(row.get(column["key"])))) for row in block.get("rows") or []))
            sheet.column_dimensions[get_column_letter(column_index)].width = min(max(width + 2, 12), 45)
        sheet.append([])
        sheet.append([_scope_note(block)])
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def _docx(blocks):
    from docx import Document

    from docx.enum.section import WD_ORIENT
    from docx.shared import Mm, Pt

    document = Document()
    width = max((len(b["columns"]) for b in _tables(blocks)), default=0)
    if width >= 7:
        section = document.sections[0]
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = (Mm(420), Mm(297)) if width >= 10 else (Mm(297), Mm(210))
        section.left_margin = section.right_margin = Mm(12)
        document.styles["Normal"].font.size = Pt(9)
    document.add_heading("Kết quả tra cứu ERP", 0)
    for block in blocks:
        if block.get("type") in ("summary", "warning"):
            document.add_paragraph(str(block.get("text") or ""))
        if block.get("type") != "table" or not block.get("columns"):
            continue
        document.add_heading(str(block.get("title") or "Báo cáo"), level=1)
        columns = block.get("columns") or []
        table = document.add_table(rows=1, cols=len(columns))
        table.style = "Table Grid"
        for cell, column in zip(table.rows[0].cells, columns):
            cell.text = str(column.get("label") or column["key"])
        for row in block.get("rows") or []:
            for cell, column in zip(table.add_row().cells, columns):
                cell.text = str(_as_cell(row.get(column["key"])))
        document.add_paragraph(_scope_note(block))
    data = BytesIO()
    document.save(data)
    return data.getvalue()


def _pdf(docx_data):
    with tempfile.TemporaryDirectory(prefix="erp-export-") as temp_dir:
        source = Path(temp_dir) / "bao-cao-erp.docx"
        source.write_bytes(docx_data)
        subprocess.run(
            ["libreoffice", "-env:UserInstallation=file://" + temp_dir + "/profile",
             "--headless", "--convert-to", "pdf:writer_pdf_Export", "--outdir", temp_dir, str(source)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
        )
        output = source.with_suffix(".pdf")
        if not output.is_file():
            raise RuntimeError("PDF conversion did not create a file")
        return output.read_bytes()


def build_downloads_with_report(blocks, formats):
    """Return (downloads, failed_formats); never use model prose as source data."""
    if not _tables(blocks):
        return [], []
    output = []
    failed = []
    docx_data = None
    for format_name in formats:
        if format_name not in FILE_TYPES:
            continue
        try:
            if format_name == "xlsx":
                data = _xlsx(blocks)
            else:
                if docx_data is None:
                    docx_data = _docx(blocks)
                data = docx_data if format_name == "docx" else _pdf(docx_data)
            output.append({"name": f"bao-cao-erp.{format_name}", "mime": FILE_TYPES[format_name], "data": data})
        except Exception:
            failed.append(format_name)
            continue
    return output, failed


def build_downloads(blocks, formats):
    """Return filename, MIME type and bytes; never use model prose as source data."""
    downloads, _ = build_downloads_with_report(blocks, formats)
    return downloads
