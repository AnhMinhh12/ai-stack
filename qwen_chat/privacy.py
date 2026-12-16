"""Privacy and DLP guard for Qwen web search queries.

Blocks internal hostnames, private IPs, secrets/credentials, PII, and internal
ERP/HTMP identifiers before a model-generated query can leave the server.
"""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any

_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_VN_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+84|84|0)(?:3[2-9]|5[2689]|7[06-9]|8[1-9]|9[0-9])[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"
)
_ERP_VOUCHER_RE = re.compile(r"\b\d{3}-\d{4}-\d{5,}\b")
_ERP_PARTIAL_VOUCHER_RE = re.compile(
    r"(?:"
    r"\b(?:phiếu|mã phiếu|chứng từ|số chứng từ|đơn hàng|đnmh|ycmh)\b.{0,20}\b\d{3}-\d{4}\b"
    r"|\b\d{3}-\d{4}\b.{0,20}\b(?:phiếu|mã phiếu|chứng từ|số chứng từ|đơn hàng|đnmh|ycmh)\b"
    r")",
    re.IGNORECASE,
)
_CCCD_RE = re.compile(r"\b\d{12}\b")
_CCCD_CONTEXT_RE = re.compile(r"\b(?:cccd|cmnd|căn cước|chứng minh|nhân dân|số định danh)\b", re.IGNORECASE)

_INTERNAL_HOST_RE = re.compile(
    r"(?:"
    r"\blocalhost\b"
    r"|\b[a-z0-9-]+\.(?:local|internal|lan|corp|intranet)\b"
    r"|\b(?:3serp_htmp_data|3serp|open-webui|vllm-engine|redis-broker-cache|htmp-erp-agent)\b"
    r")",
    re.IGNORECASE,
)

_SECRET_RE = re.compile(
    r"(?:"
    r"\bBearer\s+[A-Za-z0-9._-]{12,}"
    r"|\bsk-[A-Za-z0-9_-]{16,}"
    r"|\bghp_[A-Za-z0-9]{20,}"
    r"|\bglpat-[A-Za-z0-9_-]{16,}"
    r"|\bAIza[0-9A-Za-z_-]{20,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|BEGIN\s+[A-Z ]*PRIVATE\s+KEY"
    r"|(?:postgres(?:ql)?|mysql|redis|mongodb)://[^\s]+"
    r"|\b(?:password|passwd|api_key|apikey|secret_key|access_token)\s*[:=]\s*\S+"
    r")",
    re.IGNORECASE,
)

_CONFIDENTIAL_RE = re.compile(
    r"(?:"
    r"\b(?:tuyệt mật|mật khẩu|bảng lương|doanh thu nội bộ|báo cáo nội bộ|dữ liệu nội bộ)\b"
    r"|\bhtmp\b.{0,40}\b(?:doanh thu|lợi nhuận|bảng lương|nhân sự|báo giá|đơn hàng|khách hàng|công nợ|tồn kho)\b"
    r"|\b(?:doanh thu|lợi nhuận|bảng lương|nhân sự|báo giá|đơn hàng|khách hàng|công nợ|tồn kho)\b.{0,40}\bhtmp\b"
    r")",
    re.IGNORECASE,
)


def _has_private_ip(text: str) -> bool:
    for match in _IPV4_RE.findall(text):
        try:
            addr = ipaddress.ip_address(match)
        except ValueError:
            continue
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
            return True
    return False


def inspect_web_query(query: str) -> dict[str, Any]:
    """Inspect an outgoing web search query for sensitive or internal data."""
    text = (query or "").strip()
    if not text:
        return {"allowed": True, "reasons": []}

    reasons: list[str] = []
    if _SECRET_RE.search(text):
        reasons.append("credentials_or_secret")
    if _has_private_ip(text):
        reasons.append("private_ip")
    if _INTERNAL_HOST_RE.search(text):
        reasons.append("internal_host_or_service")
    if _EMAIL_RE.search(text):
        reasons.append("email_address")
    if _VN_PHONE_RE.search(text):
        reasons.append("phone_number")
    if _CCCD_RE.search(text) and _CCCD_CONTEXT_RE.search(text):
        reasons.append("national_id")
    if _ERP_VOUCHER_RE.search(text) or _ERP_PARTIAL_VOUCHER_RE.search(text):
        reasons.append("internal_erp_code")
    if _CONFIDENTIAL_RE.search(text):
        reasons.append("confidential_internal_data")

    return {"allowed": not reasons, "reasons": reasons}


def blocked_query_payload(reasons: list[str]) -> str:
    """Return a structured JSON tool error instructing the model to rewrite safely."""
    detail = ", ".join(reasons) if reasons else "sensitive_data"
    return json.dumps(
        {
            "error": (
                f"Web search blocked ({detail}). Do not send internal, confidential, "
                "or personal data to external search engines. Rewrite the query using "
                "only public, non-sensitive terms."
            )
        },
        ensure_ascii=False,
    )
