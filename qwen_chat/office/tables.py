"""Validate Office table columns before computing totals or chart values."""
from __future__ import annotations

import math
import re
from typing import Any

_TOTAL_LABELS = {"tổng", "tổng cộng", "total", "subtotal", "cộng", "grand total"}


def is_total_row(row, label_idx=0):
    if not row:
        return False
    if label_idx == 0 and len(row) > 1:
        first = str(row[0]).strip() if row[0] is not None else ""
        if first.isdecimal() or first in {"", "-", "#"}:
            label_idx = 1
    return any(str(row[i]).strip().casefold() in _TOTAL_LABELS
               for i in {0, label_idx} if i < len(row))


def column_index(headers, spec):
    if type(spec) is int and 0 <= spec < len(headers):
        return spec
    if isinstance(spec, str) and spec.strip():
        matches = [i for i, h in enumerate(headers) if str(h).strip().casefold() == spec.strip().casefold()]
        if len(matches) == 1:
            return matches[0]
    raise ValueError("Cột không có hoặc không duy nhất. Hãy dùng đúng tên hoặc chỉ số từ 0.")


def selected_columns(headers, specs, excluded):
    if not isinstance(specs, list):
        raise ValueError("Cần danh sách cột.")
    indices = [column_index(headers, spec) for spec in specs]
    if excluded in indices or len(set(indices)) != len(indices):
        raise ValueError("Cột giá trị bị lặp hoặc trùng cột nhãn.")
    return indices


def sum_columns(headers, specs, columns):
    indices = selected_columns(headers, specs, 0)
    for index in indices:
        if not columns[index] or any(
            type(v) not in (int, float) or fmt == "0.0%" or not math.isfinite(v)
            for v, fmt in columns[index]
        ):
            raise ValueError(f"Cột {headers[index]} chứa tỷ lệ, số thiếu hoặc dữ liệu không hợp lệ để cộng.")
    return [i + 1 for i in indices]


def _parse_numeric_cell(val: Any) -> tuple[Any, str | None]:
    """Parse numeric or percentage strings into typed values with Excel format hint."""
    if isinstance(val, bool):
        return val, None
    if isinstance(val, int):
        return val, "#,##0"
    if isinstance(val, float):
        return val, "#,##0" if abs(val - round(val)) < 1e-9 else "#,##0.00"
    if not isinstance(val, str):
        return val, None
    s = val.strip()
    if not s:
        return "", None
    is_pct = s.endswith("%")
    raw = s[:-1].strip() if is_pct else s
    # Avoid turning IDs like 00123 or dates/codes into numbers
    if re.match(r"^0\d+$", raw):
        return s, None
    # Handle standard US/international thousands "1,234.56" or plain "1234.5"
    if re.match(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$", raw):
        num = float(raw.replace(",", ""))
    elif re.match(r"^-?\d+(\.\d+)?$", raw):
        num = float(raw)
    else:
        return s, None
    if is_pct:
        return num / 100.0, "0.0%"
    if abs(num - round(num)) < 1e-9 and abs(num) < 1e15:
        return int(round(num)), "#,##0"
    return num, "#,##0.00"


def chart_from_table_ref(item, tables):
    if "table_index" not in item:
        return None, None, None
    idx = item["table_index"]
    if type(idx) is not int or not tables or not 1 <= idx <= len(tables):
        raise ValueError("table_index phải là số thứ tự bảng từ 1.")
    table = tables[idx - 1]
    headers = table["headers"]
    label_idx = column_index(headers, item.get("label_col", 0))
    rows = [row for row in table["rows"] if not is_total_row(row, label_idx)]
    if not rows or any(len(row) != len(headers) for row in rows):
        raise ValueError("Bảng thiếu dữ liệu hoặc lệch số cột.")
    specs = item.get("value_cols")
    if specs is None and len(headers) == 2:
        specs = [1 - label_idx]
    if not specs:
        raise ValueError("Hãy chỉ rõ value_cols cần vẽ, không tự chọn giữa nhiều cột.")
    indices = selected_columns(headers, specs, label_idx)
    groups = [dict(name=str(headers[i]), values=[]) for i in indices]
    labels = []
    units = [set() for _ in indices]
    for row in rows:
        parsed = [_parse_numeric_cell(row[i]) for i in indices]
        missing = [v is None or str(v).strip().upper() in {"", "N/A", "-"} for v, _ in parsed]
        if all(missing):
            continue
        if any(missing):
            raise ValueError("Thiếu điểm trong một chuỗi. Hãy vẽ riêng từng chuỗi, không thay số thiếu bằng 0.")
        if row[label_idx] is None or not str(row[label_idx]).strip():
            raise ValueError("Thiếu nhãn cho điểm dữ liệu.")
        labels.append(str(row[label_idx]))
        for group, formats, (v, fmt) in zip(groups, units, parsed):
            if type(v) not in (int, float) or not math.isfinite(v):
                raise ValueError("Cột biểu đồ có giá trị không phải số.")
            pct = fmt == "0.0%"
            formats.add(pct)
            group["values"].append(round(v * 100, 12) if pct else v)
    if not labels:
        raise ValueError("Không có dữ liệu số cho biểu đồ.")
    if any(len(formats) > 1 for formats in units):
        raise ValueError("Một chuỗi có cả phần trăm và số thường.")
    if len(set.union(*units)) > 1 and item.get("chart_type") != "combo":
        raise ValueError("Hãy tách tỷ lệ và số lượng thành các biểu đồ riêng hoặc dùng combo.")
    if len(groups) == 1:
        return labels, groups[0]["values"], None
    return labels, None, groups
