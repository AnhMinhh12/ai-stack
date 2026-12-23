"""Client for the isolated qwen-sandbox Docker execution service.

Allows Qwen4-35B-A3B to verify generated Python code (with ruff + mypy + real
execution + SQLite + pytest) and analyze attached files in an ephemeral,
network-isolated container outside Open WebUI.
"""

from __future__ import annotations

import base64
import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_SANDBOX_URL = "http://qwen-sandbox:8090"


def is_code_sandbox_enabled() -> bool:
    return os.environ.get("QWEN_CODE_SANDBOX_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "off",
        "no",
    )


def get_code_sandbox_url() -> str:
    return (os.environ.get("QWEN_CODE_SANDBOX_URL") or DEFAULT_SANDBOX_URL).rstrip("/")


def _encode_attached_files(files: list[dict[str, Any]]) -> list[dict[str, str]]:
    encoded: list[dict[str, str]] = []
    for f in files[:10]:
        raw_path = f.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            continue
        p = Path(raw_path)
        if not p.is_file():
            continue
        data = p.read_bytes()
        if len(data) > 15 * 1024 * 1024:
            continue
        encoded.append(
            {
                "name": str(f.get("name") or p.name),
                "content_b64": base64.b64encode(data).decode("ascii"),
            }
        )
    return encoded


async def run_isolated_code(
    *,
    code: str = "",
    test_code: str = "",
    mode: str = "verify",
    files: list[dict[str, Any]] | None = None,
    timeout_s: int = 15,
    run_static: bool = True,
) -> dict[str, Any]:
    """Execute Python code inside the isolated qwen-sandbox service."""
    import asyncio
    import json
    import urllib.request

    payload = {
        "code": code or "",
        "test_code": test_code or "",
        "mode": mode if mode in ("verify", "analyze") else "verify",
        "files": _encode_attached_files(files or []),
        "timeout_s": max(1, min(25, int(timeout_s))),
        "run_static": bool(run_static),
    }
    url = f"{get_code_sandbox_url()}/execute"
    req_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _post() -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=req_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s + 15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        data = await asyncio.to_thread(_post)
    except Exception as exc:
        log.warning("qwen_code_sandbox_failed type=%s", type(exc).__name__)
        return {
            "ok": False,
            "error": f"Dịch vụ sandbox thực thi hiện không khả dụng ({type(exc).__name__}).",
        }

    generated_raw = data.pop("generated_files", None) or []
    generated: list[dict[str, Any]] = []
    for item in generated_raw:
        try:
            generated.append(
                {
                    "filename": item["filename"],
                    "fmt": item["fmt"],
                    "data": base64.b64decode(item["data_b64"].encode("ascii")),
                }
            )
        except Exception:
            continue
    if generated:
        data["generated_files"] = generated
    static = data.get("static_check") or {}
    log.info(
        "qwen_run_code mode=%s ok=%s exit=%s duration_ms=%s ruff=%d mypy=%d",
        payload["mode"],
        data.get("ok"),
        data.get("exit_code"),
        data.get("duration_ms"),
        len(static.get("ruff") or []),
        len(static.get("mypy") or []),
    )
    return data


RUN_CODE_TOOL_SPEC: dict[str, Any] = {
    "name": "run_code",
    "description": (
        "Chạy và kiểm chứng mã Python trong container sandbox cô lập (hỗ trợ đầy đủ sqlite3, pytest, "
        "ruff, mypy, pandas, numpy, matplotlib, openpyxl, python-docx, python-pptx, pypdf). "
        "Dùng mode='verify' để tự kiểm tra cú pháp, kiểu dữ liệu (ruff+mypy) và chạy thử chương trình/unit test "
        "trước khi trả lời người dùng cho các bài toán lập trình hoặc thuật toán phức tạp; ghi file xuất vào thư mục "
        "os.environ['OUTPUT_DIR'] để tạo link tải (.py, .zip, .xlsx, .png...). "
        "Dùng mode='analyze' để phân tích file đính kèm bằng read_excel(0), read_csv(0), read_docx(0), "
        "read_pdf(0) (tự động OCR tiếng Việt/Anh cho PDF scan ảnh), "
        "inspect_step(0) (đo kích thước/thể tích/diện tích CAD STEP bằng OpenCASCADE và dựng ảnh 4 góc chiếu), "
        "inspect_all_files(), và xuất file bằng save_chart/save_excel/save_docx/save_pptx/save_file."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "code": {
                "type": "string",
                "description": "Mã nguồn Python cần chạy hoặc kiểm chứng (để rỗng '' ở mode='analyze' để xem cấu trúc file đính kèm).",
            },
            "test_code": {
                "type": "string",
                "description": "Tùy chọn (mode='verify'): mã pytest/assert độc lập import từ `solution` để kiểm chứng các ca mẫu và ca biên.",
            },
            "mode": {
                "type": "string",
                "enum": ["verify", "analyze"],
                "description": "'verify' để chạy kiểm chứng chương trình + ruff/mypy; 'analyze' để phân tích file đính kèm hoặc vẽ biểu đồ.",
            },
        },
        "required": ["code"],
    },
}
