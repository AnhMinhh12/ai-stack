"""Client for the isolated qwen-sandbox Docker execution service.

Allows Qwen4-35B-A3B to verify generated Python code (with ruff + mypy + real
execution + SQLite + pytest) and analyze attached files in an ephemeral,
network-isolated container outside Open WebUI.
"""

from __future__ import annotations

import base64
import logging
import os
import re
from pathlib import Path
from typing import Any

from qwen_chat.office.artifacts import RESPONSE_MODE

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
    """Validate the complete batch before sending it to the sandbox."""
    if len(files) > 10:
        raise ValueError("Sandbox hỗ trợ tối đa 10 tệp mỗi lần. Hãy chia nhỏ danh sách.")
    encoded = []
    names = set()
    limit = 15 * 1024 * 1024
    for index, item in enumerate(files):
        raw_path = item.get("path")
        if "inline_text" in item:
            data = item["inline_text"].encode("utf-8")
        elif "inline_b64" in item:
            if len(item["inline_b64"]) > 4 * ((limit + 2) // 3):
                raise ValueError("Tệp vượt giới hạn 15 MiB của sandbox.")
            data = base64.b64decode(item["inline_b64"], validate=True)
            if not data.startswith(b"PK\x03\x04"):
                raise ValueError("Dữ liệu Excel không hợp lệ.")
        elif not isinstance(raw_path, str) or not raw_path or not Path(raw_path).is_file():
            raise ValueError(f"Không đọc được tệp thứ {index + 1}. Hãy đính kèm lại.")
        else:
            with Path(raw_path).open("rb") as stream:
                data = stream.read(limit + 1)
        name = str(item.get("name") or Path(raw_path).name)
        # Match qwen_sandbox.server._safe_filename: two entries must never share a destination.
        safe = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(name).name).strip(".-")
        destination = (safe or f"file_{index}")[:120]
        if destination in names:
            raise ValueError("Tên tệp trùng sau chuẩn hóa. Hãy đặt tên khác nhau trước khi phân tích.")
        names.add(destination)
        if len(data) > limit:
            raise ValueError(f"Tệp thứ {index + 1} vượt giới hạn 15 MiB của sandbox.")
        encoded.append({"name": name, "content_b64": base64.b64encode(data).decode("ascii")})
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

    try:
        inputs = await asyncio.to_thread(_encode_attached_files, files) if files else []
    except OSError:
        return {"ok": False, "error": "Không đọc được đủ tệp. Hãy đính kèm lại."}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    payload = {
        "code": code or "",
        "test_code": test_code or "",
        "mode": mode if mode in ("verify", "analyze") else "verify",
        "files": inputs,
        "timeout_s": max(1, min(25, int(timeout_s))),
        "run_static": bool(run_static),
    }
    url = f"{get_code_sandbox_url()}/execute"

    def _post() -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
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
                    "data": base64.b64decode(item["data_b64"].encode("ascii"), validate=True),
                }
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            return {"ok": False, "error": "Không nhận đủ tệp hợp lệ từ sandbox. Hãy tạo lại toàn bộ kết quả."}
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
        "inspect_all_files(), và xuất file bằng save_chart/save_excel/save_docx/save_pptx/save_file. "
        "Khi cần chuyển bảng/KPI đã tính sang generate_report_file (nhất là báo cáo Excel nhiều dòng), "
        "ghi JSON {\"tables\": [{\"title\": ..., \"headers\": [...], \"rows\": [...]}], \"kpis\": [...]} "
        "vào os.path.join(os.environ['OUTPUT_DIR'], 'report_data.json') để nhận data_ref cho generate_report_file. Khi cần công thức tổng Excel, đặt sum_cols trong từng bảng theo tên cột. Tối đa 20 bảng, 10.000 dòng/bảng, 40 cột, 6 KPI, 8 MiB. Nếu vượt giới hạn, xuất trực tiếp tệp đầy đủ."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "response_mode": RESPONSE_MODE,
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
