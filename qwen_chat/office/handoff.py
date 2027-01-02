"""Session-scoped artifact handoff between run_code and generate_report_file.

Allows run_code to save structured tables/KPIs to OUTPUT_DIR/report_data.json
so generate_report_file can bind them via data_ref without the LLM re-emitting
hundreds of JSON table rows.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from typing import Any

_TTL_SECONDS = 900  # 15 minutes
_MAX_ENTRIES = 64
_MAX_TABLES = 20
_MAX_ROWS_PER_TABLE = 10000
_MAX_COLS_PER_TABLE = 40
MAX_KPIS = 6
_FORMULA_PREFIXES = ("=", "+", "@")
_HANDOFF_NAME_RE = re.compile(r"^(?:report_data|handoff)[\w.\-]*\.json$", re.I)

_LOCK = threading.Lock()
_STORE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
_COUNTER: dict[tuple[str, str], int] = {}


def is_handoff_filename(filename: str) -> bool:
    return bool(_HANDOFF_NAME_RE.match((filename or "").strip()))


def _sanitize_cell(val: Any) -> Any:
    if val is None or isinstance(val, (int, float, bool)):
        return val
    text = str(val)
    stripped = text.lstrip()
    if stripped and stripped[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def _sanitize_tables(raw_tables: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_tables, list) or len(raw_tables) > _MAX_TABLES:
        raise ValueError(f"tables phải là danh sách tối đa {_MAX_TABLES} bảng.")
    out = []
    for index, tbl in enumerate(raw_tables, 1):
        if not isinstance(tbl, dict):
            raise ValueError(f"Bảng {index} sai cấu trúc.")
        headers, rows = tbl.get("headers"), tbl.get("rows")
        if not isinstance(headers, list) or not 1 <= len(headers) <= _MAX_COLS_PER_TABLE:
            raise ValueError(f"Bảng {index} cần 1–{_MAX_COLS_PER_TABLE} cột.")
        if not isinstance(rows, list) or len(rows) > _MAX_ROWS_PER_TABLE:
            raise ValueError(f"Bảng {index} cần danh sách tối đa {_MAX_ROWS_PER_TABLE} dòng. Hãy xuất trực tiếp tệp đầy đủ bằng run_code.")
        if any(not isinstance(row, list) or len(row) != len(headers) for row in rows):
            raise ValueError(f"Bảng {index} có dòng không khớp số cột.")
        entry = {
            "headers": [_sanitize_cell(str(h).strip()) for h in headers],
            "rows": [[_sanitize_cell(c) for c in row] for row in rows],
        }
        if "sum_cols" in tbl:
            from qwen_chat.office.tables import selected_columns
            entry["sum_cols"] = selected_columns(headers, tbl["sum_cols"], 0)
        if tbl.get("title"):
            entry["title"] = _sanitize_cell(str(tbl["title"]).strip())
        out.append(entry)
    return out


def normalize_kpis(items):
    if items is None:
        return []
    if not isinstance(items, list) or len(items) > MAX_KPIS:
        raise ValueError(f"Tối đa {MAX_KPIS} thẻ KPI. Hãy trình bày thêm chỉ số trong bảng.")
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("KPI sai cấu trúc.")
        kpi = {key: str(item[key]).strip() if item.get(key) is not None else ""
               for key in ("label", "value", "delta")}
        if not kpi["label"] or not kpi["value"]:
            raise ValueError("Mỗi KPI cần có nhãn và giá trị.")
        result.append(kpi)
    return result


def _prune_locked(now: float, *, inserting=False) -> None:
    expired = [k for k, (ts, _) in _STORE.items() if now - ts > _TTL_SECONDS]
    for k in expired:
        _STORE.pop(k, None)
    if inserting and len(_STORE) >= _MAX_ENTRIES:
        oldest = sorted(_STORE.items(), key=lambda kv: kv[1][0])[: max(1, len(_STORE) - _MAX_ENTRIES + 1)]
        for k, _ in oldest:
            _STORE.pop(k, None)


def register_handoff(
    user_id: str,
    chat_id: str,
    raw_bytes: bytes,
    *,
    filename: str = "",
) -> dict[str, Any]:
    """Register the complete payload, or reject it before allocating a reference."""
    if not user_id or not chat_id:
        raise ValueError("Cần định danh người dùng và hội thoại để lưu dữ liệu.")
    if not raw_bytes or len(raw_bytes) > 8 * 1024 * 1024:
        raise ValueError("Dữ liệu tham chiếu rỗng hoặc vượt 8 MiB.")
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Dữ liệu tham chiếu không phải JSON hợp lệ.") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Cần đối tượng JSON chứa tables hoặc kpis.")
    tables = _sanitize_tables(parsed.get("tables", []))
    kpis = normalize_kpis(parsed.get("kpis"))
    if not tables and not kpis:
        raise ValueError("Không có bảng hoặc KPI để chuyển sang báo cáo.")

    scope = (str(user_id or ""), str(chat_id or ""))
    now = time.monotonic()
    with _LOCK:
        _prune_locked(now, inserting=True)
        seq = _COUNTER.get(scope, 0) + 1
        _COUNTER[scope] = seq
        ref_id = f"rc_{seq}"
        _STORE[(scope[0], scope[1], ref_id)] = (now, {"tables": tables, "kpis": kpis})

    return {
        "data_ref": ref_id,
        "filename": filename or "report_data.json",
        "kpi_count": len(kpis),
        "tables": [
            {
                "table_index": idx,
                "title": tbl.get("title") or f"Bảng {idx}",
                "headers": tbl["headers"],
                "row_count": len(tbl["rows"]),
                "sample_rows": tbl["rows"][:2],
            }
            for idx, tbl in enumerate(tables, 1)
        ],
    }


def resolve_handoff(user_id: str, chat_id: str, data_ref: str) -> dict[str, Any] | None:
    """Resolve a data_ref strictly within the same (user_id, chat_id) scope."""
    ref = str(data_ref or "").strip()
    if not ref:
        return None
    key = (str(user_id or ""), str(chat_id or ""), ref)
    now = time.monotonic()
    with _LOCK:
        _prune_locked(now)
        entry = _STORE.get(key)
        if not entry:
            return None
        return copy.deepcopy(entry[1])


def clear_handoffs() -> None:
    """Clear in-memory handoff cache (primarily for unit tests)."""
    with _LOCK:
        _STORE.clear()
        _COUNTER.clear()

def bind_handoff(user_id, chat_id, data_ref, tables, kpis):
    data = resolve_handoff(user_id, chat_id, data_ref)
    if data is None:
        raise ValueError("Không tìm thấy data_ref trong phiên này. Hãy tạo lại từ nguồn gốc.")
    for key, inline in (("tables", tables), ("kpis", kpis)):
        if inline and data[key] and inline != data[key]:
            raise ValueError(f"{key} xung đột với data_ref. Chỉ dùng dữ liệu tham chiếu cho trường này.")
    return data["tables"] or tables, data["kpis"] or kpis
