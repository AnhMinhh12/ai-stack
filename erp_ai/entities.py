"""Deterministic extraction of stable ERP identifiers."""

import re
from typing import Mapping


DOCUMENT = re.compile(r"\b\d{3}-\d{4}-\d{6}\b")
# Some ERP material codes use a revision suffix, e.g. PNKV1260WA1K115/V1.
# Treat slash-delimited segments as part of the identifier rather than text
# separators; otherwise a lookup silently queries a different material.
MATERIAL = re.compile(
    r"(?<![a-z0-9_/-])(?=[a-z0-9/-]*\d)(?=[a-z0-9/-]*[a-z])[a-z0-9]+(?:[-/][a-z0-9]+)*(?![a-z0-9_/-])",
    re.I,
)
MOLD = re.compile(
    r"(?<![a-z0-9_/-])(K_[a-z0-9_/-]*\d[a-z0-9_/-]*)(?![a-z0-9_/-])"
    r"|(?:khuôn|khuon|mã\s*khuôn|ma\s*khuon|mold)\s*[:#-]?\s*(?=[a-z0-9_/-]*\d)([a-z0-9][a-z0-9_/-]{2,})\b",
    re.I,
)
MACHINE = re.compile(
    r"\b(?:máy(?:\s+(?:ép|ep|đúc|duc|in|hàn|han|trộn|tron|dán|dan)(?=\s))?|may|dây\s*chuyền|day\s*chuyen|chuyền|chuyen|mã\s*máy|ma\s*may|machine|line)\s*[:#-]?\s*(?=[a-z0-9_/-]*\d)([a-z0-9][a-z0-9_/-]{1,})\b",
    re.I,
)
NUMERIC_MATERIAL = re.compile(
    # Users commonly shorten "mã vật tư" to just "mã" or use "mã hàng", "mã sản phẩm".
    r"(?:mã|ma)(?:\s*(?:vật\s*tư|vat\s*tu|vt|hàng|hang|sản\s*phẩm|san\s*pham|sp))?\s*[:#-]?\s*(\d{6,})\b"
    r"|\b(\d{6,})\b(?=\s+(?:mã\s*)?(?:vật\s*tư|vt|hàng|hang|sản\s*phẩm|san\s*pham|sp)\b)",
    re.I,
)
STANDALONE_NUMERIC_MATERIAL = re.compile(r"^\s*(\d{6,})\s*(?:[?!.…]+)?\s*$")
# A material code made solely of letters may be safely recognized only when it
# is explicitly labelled, and must contain a separator so ordinary phrases
# such as "mã này" are not mistaken for a code.
LABELLED_HYPHENATED_MATERIAL = re.compile(
    r"(?:mã|ma)(?:\s*(?:vật\s*tư|vat\s*tu|vt|hàng|hang|sản\s*phẩm|san\s*pham|sp))?\s*[:#-]?\s*"
    r"([a-z0-9][a-z0-9]*(?:[-/][a-z0-9]+)+)\b",
    re.I,
)
DATE = re.compile(r"\b(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b")
TRANSACTION = re.compile(
    r"(?:mã\s*giao\s*dịch|ma\s*giao\s*dich|mã\s*gd|ma\s*gd)\s*[:#-]?\s*(\d{4,})",
    re.I,
)
CUSTOMER = re.compile(
    r"\b(?:mã|ma)\s*kh(?:ách(?:\s*hàng)?|ach(?:\s*hang)?)?\b(?:\s*[:#=-]\s*|\s+)([a-z0-9][a-z0-9_-]*)\b"
    r"|\b(?:khách\s*hàng|khach\s*hang|khách|khach)\b\s*[:#=-]?\s*(?=[a-z0-9_-]*\d)([a-z0-9][a-z0-9_-]*)\b"
    r"|\b(KH\d+|NCC\d+)\b",
    re.I,
)

_CUSTOMER_NON_CODES = frozenset({
    "trong", "theo", "va", "và", "la", "là", "cua", "của", "ve", "về",
    "tai", "tại", "o", "ở", "nao", "nào", "nay", "này", "nhung", "những",
    "cac", "các", "hay", "hoac", "hoặc", "tu", "từ", "den", "đến",
    "bang", "bằng", "nhu", "như", "voi", "với", "con", "còn", "duoc", "được",
    "khong", "không", "co", "có", "ten", "tên", "ma", "mã", "kho", "vt", "sp",
})

_NON_MATERIAL_CODES = frozenset({
    "SO1", "TO2", "PO1", "PR0", "PR1", "SQ1", "BG0", "PD1", "PD2",
    "RQ1", "RQ2", "HDA", "HDF", "YCN", "PXC", "PXA", "PXB", "PND", "PNF",
    "DNV", "DXV", "QLT", "ECN", "IQC", "PQC", "WOMS",
    "CT64", "CT70", "CT77", "CT81", "CT91", "CT94", "CT96",
    "CT70BSP", "CT96LO", "CT61TG", "PH64", "PH77", "PH81", "PH91", "PH94", "PH96",
    "3SERP",
})
_EXPLICIT_MATERIAL_PREFIX = re.compile(
    r"\b(?:mã|ma)\s*(?:vật\s*tư|vat\s*tu|vt|hàng|hang|sản\s*phẩm|san\s*pham|sp)\s*[:#-]?\s*$",
    re.I,
)


KNOWN_WAREHOUSES = frozenset({
    "KHOTP00", "KHOTP01", "KHOTP02", "KHOTP03", "KHOLK00", "KHOLK01", "KHOLKSX",
    "KHONMD", "KHONVL00", "KHONVL01", "KHONVLSX", "KHOQA", "KHOQC", "KHOQC01", "KHOQC02",
    "KHOTESTITG", "KHOTNHH", "KHOVT00", "KHOVT01", "KHOVT02", "KHOVT03", "KHO25",
    "KHOBD01", "KHO-IN", "KHO-CXL", "KHO-LAP-RAP", "KHO-XHTL", "KHO-TAI-MAY",
    "KHO-SORTING", "KHO-HANG-LE", "KHO-HOALAC", "KHO-HOT", "KHO-HTSS", "KHO-GCN",
    "KHO-GBNG", "KHO-CHUYENTHUNG", "KHO-MAU-QC", "KHO-NG", "KHO-QVFLOT1", "KHO-QVFLOT2",
    "KHO-XHLOT2", "KHO-XHLOT3", "KHO_TAIMAY", "MOLD01", "VATTU_THIETBI", "CHUYENNGOAI"
})


def extract_entities(text: str) -> dict[str, str]:
    """Return explicit identifiers; never infer values from similar records."""
    value = text or ""
    document = DOCUMENT.search(value)
    customer_code = ""
    for customer in CUSTOMER.finditer(value):
        cand_customer = (customer.group(1) or customer.group(2) or customer.group(3)).upper()
        if (
            customer.group(1)
            and cand_customer.lower() in _CUSTOMER_NON_CODES
            and not re.search(r"[:#=-]\s*$", value[:customer.start(1)])
        ):
            continue
        customer_code = cand_customer
        break
    mold_match = MOLD.search(value)
    mold_code = (mold_match.group(1) or mold_match.group(2)).upper() if mold_match else ""
    machine_match = MACHINE.search(value)
    machine_code = machine_match.group(1).upper() if machine_match else ""

    warehouse_code = ""
    material = None
    for m in MATERIAL.finditer(value):
        candidate = m.group(0).upper()
        if (
            (customer_code and candidate == customer_code)
            or (mold_code and candidate == mold_code)
            or (machine_code and candidate == machine_code)
        ):
            continue
        if re.search(r"\b(?:khuôn|khuon|mold)\s*[:#-]?\s*$", value[:m.start()], re.I):
            if not mold_code:
                mold_code = candidate
            continue
        if re.search(r"\b(?:máy(?:\s+(?:ép|ep|đúc|duc|in|hàn|han|trộn|tron|dán|dan)(?=\s))?|may|dây\s*chuyền|day\s*chuyen|chuyền|chuyen|machine|line)\s*[:#-]?\s*$", value[:m.start()], re.I):
            if not machine_code:
                machine_code = candidate
            continue
        # Warehouse check: if code starts with KHO or is a known warehouse code, it is ma_kho
        if candidate.startswith("KHO") or candidate in KNOWN_WAREHOUSES or re.search(r"\b(?:kho|o\s*kho|ở\s*kho|tai\s*kho|tại\s*kho|ở|tai|tại)\s*[:#-]?\s*$", value[:m.start()], re.I):
            if candidate.startswith("KHO") or candidate in KNOWN_WAREHOUSES:
                if not warehouse_code:
                    warehouse_code = candidate
                continue
        cand_parts = candidate.split("/")
        if (
            candidate in _NON_MATERIAL_CODES
            or (len(cand_parts) > 1 and all(part in _NON_MATERIAL_CODES for part in cand_parts))
        ) and not _EXPLICIT_MATERIAL_PREFIX.search(value[:m.start()]):
            continue
        material = m
        break

    if not warehouse_code:
        for wh in KNOWN_WAREHOUSES:
            if re.search(rf"\b{re.escape(wh)}\b", value, re.I):
                warehouse_code = wh
                break

    numeric_material = NUMERIC_MATERIAL.search(value)
    standalone_numeric_material = STANDALONE_NUMERIC_MATERIAL.match(value)
    labelled_hyphenated_material = LABELLED_HYPHENATED_MATERIAL.search(value)
    date = DATE.search(value)
    transaction = TRANSACTION.search(value)
    matched_ma_vt = (
        labelled_hyphenated_material.group(1).upper()
        if labelled_hyphenated_material
        else (
            material.group(0).upper()
            if material
            else next((
                group
                for group in (numeric_material.groups() if numeric_material else ())
                if group
            ), standalone_numeric_material.group(1) if standalone_numeric_material else "")
        )
    )
    if not matched_ma_vt:
        clean_val = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s+\d{1,2}\s+thg\s+\d{1,2}(?:\s+\d{4})?)?\b", "", value, flags=re.I)
        clean_val = re.sub(r"\b(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b", "", clean_val)
        num_search = re.search(r"\b(\d{6,})\b", clean_val)
        if num_search:
            matched_ma_vt = num_search.group(1)

    return {
        "ma_vt": matched_ma_vt,
        "ma_khuon": mold_code,
        "ma_may": machine_code,
        "ma_kh": customer_code,
        "ma_kho": warehouse_code,
        "so_ct": document.group(0) if document else "",
        "ngay_ct": date.group(0) if date else "",
        "ma_gd": transaction.group(1) if transaction else "",
    }


def merge_filters(current: Mapping[str, str], previous: Mapping[str, str]) -> dict[str, str]:
    """Current-turn explicit values override state; missing values inherit state."""
    return {
        key: current.get(key) or previous.get(key) or ""
        for key in ("ma_vt", "ma_khuon", "ma_may", "ma_kh", "ma_kho", "so_ct", "ngay_ct", "ma_gd")
    }
