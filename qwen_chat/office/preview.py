"""Bounded workbook preview for reports created by our own writer."""
import io
import json


def workbook_preview(data):
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    sheets = []
    try:
        for sheet in book.worksheets[:12]:
            rows = []
            for row in sheet.iter_rows(max_row=min(100, sheet.max_row), max_col=min(24, sheet.max_column)):
                values = []
                for cell in row:
                    val = cell.value
                    if isinstance(val, (float, int)) and "%" in (cell.number_format or ""):
                        val = f"{val:.1%}"
                    text = str(val) if val is not None else ""
                    values.append(text if len(text) <= 200 else text[:199] + "…")
                rows.append(values)
            sheets.append(dict(title=sheet.title, rows=rows, height=sheet.max_row, width=sheet.max_column))
        return json.dumps({"count":len(book.sheetnames), "sheets":sheets}, ensure_ascii=False).encode()
    finally:
        book.close()
