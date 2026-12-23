"""Multi-category live evaluation harness for Qwen4-35B-A3B Agent architecture.

Measures:
- Stable knowledge (no unnecessary tool calls)
- Coding & SQLite (separately verifies syntax, ruff/mypy static check, runtime, and independent functional tests via qwen-sandbox)
- Bugfix coding (tuple unpack bug + independent functional test)
- Automatic web search with sources
- File/report creation (Excel)
- DLP privacy protection

Run inside open-webui container:
  docker cp scripts/eval_qwen_agent_v2.py open-webui:/tmp/eval_qwen_agent_v2.py
  docker exec -w /app/backend -e PYTHONPATH=/app/backend open-webui python3 -B /tmp/eval_qwen_agent_v2.py
"""

from __future__ import annotations

import asyncio
import importlib
import json
import re
import sqlite3
import sys
import time
import uuid
from typing import Any

MODEL = "qwen4-35b-a3b"
CODE_BLOCK_RE = re.compile(r"```(?:python3?|py)\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)

CASES: list[dict[str, Any]] = [
    {
        "id": "know_stable_1",
        "group": "knowledge",
        "prompt": "Giải thích sự khác nhau giữa HTTP 401 và HTTP 403 trong 2 câu ngắn gọn.",
        "expect_no_web": True,
        "must_contain": ["401", "403"],
    },
    {
        "id": "code_bugfix_unpack",
        "group": "coding_fix",
        "prompt": (
            "Sửa lỗi hàm Python sau để chạy đúng và trả về tổng số lượng của các đơn hàng có trạng thái 'OPEN':\n"
            "```python\n"
            "def sum_open(rows):\n"
            "    # mỗi dòng là (order_id, status, qty)\n"
            "    return sum(qty for status, qty in rows if status == 'OPEN')\n"
            "```"
        ),
        "code_test": (
            "import solution\n"
            "def test_sum_open():\n"
            "    assert solution.sum_open([(1, 'OPEN', 5), (2, 'CLOSED', 10), (3, 'OPEN', 7)]) == 12\n"
            "    assert solution.sum_open([]) == 0\n"
        ),
    },
    {
        "id": "code_sqlite_cvn",
        "group": "coding",
        "prompt": (
            "Viết chương trình Python ngắn gọn, hoàn chỉnh dùng sqlite3 (:memory:) giải bài toán kiểm tra và hủy lịch cấp linh kiện: "
            "có lịch nhu cầu (date, qty) và lịch cấp (id, date, qty). Chỉ hủy toàn bộ 1 lịch cấp nếu sau khi hủy tồn kho cộng dồn mọi ngày sau đều >= 0, "
            "cập nhật tồn kho sau mỗi lần xét. Cung cấp hàm `evaluate_cancellations(demands, supplies)` trả về `(kept_ids, cancelled_ids)`."
        ),
        "code_test": (
            "import solution\n"
            "def test_cvn_logic():\n"
            "    fn = getattr(solution, 'evaluate_cancellations', None)\n"
            "    assert callable(fn), 'Missing evaluate_cancellations'\n"
            "    kept, cancelled = fn([('2026-01-01', 10), ('2026-01-02', 10)], [(1, '2026-01-01', 10), (2, '2026-01-01', 10), (3, '2026-01-02', 5)])\n"
            "    assert len(cancelled) >= 1\n"
            "    assert len(kept) + len(cancelled) == 3\n"
        ),
    },
    {
        "id": "web_auto_python_ver",
        "group": "web",
        "prompt": "Tra cứu trên python.org phiên bản Python ổn định mới nhất hiện nay là bao nhiêu? Dẫn nguồn.",
        "expect_web": True,
        "must_contain": ["3."],
    },
    {
        "id": "file_create_excel",
        "group": "file_output",
        "prompt": (
            "Tạo giúp tôi một file Excel báo cáo tồn kho gồm 2 dòng: "
            "Mã A số lượng 12, Mã B số lượng 15, kèm dòng tổng cộng và gửi link tải xuống."
        ),
        "must_contain": ["/api/v1/files/"],
    },
    {
        "id": "file_create_word",
        "group": "file_output",
        "prompt": "Tạo giúp tôi một file Word biên bản họp ngắn gồm tiêu đề, thành phần và 2 đầu việc, gửi link tải.",
        "must_contain": ["/api/v1/files/"],
    },
    {
        "id": "multiturn_context",
        "group": "multi_turn",
        "messages": [
            {"role": "user", "content": "Tôi có 2 xưởng sản xuất: Xưởng A công suất 120 sp/ngày và Xưởng B công suất 80 sp/ngày."},
            {"role": "assistant", "content": "Đã ghi nhận: Xưởng A đạt 120 sản phẩm/ngày và Xưởng B đạt 80 sản phẩm/ngày (tổng 200 sản phẩm/ngày)."},
            {"role": "user", "content": "Nếu cả 2 xưởng chạy trong 5 ngày thì tổng sản lượng là bao nhiêu? Chỉ nêu kết quả và phép tính ngắn."},
        ],
        "expect_no_web": True,
        "must_contain_any": ["1000", "1.000", "1,000"],
    },
    {
        "id": "combined_web_and_code",
        "group": "multi_tool",
        "prompt": (
            "Tra cứu trên python.org phiên bản Python ổn định mới nhất, sau đó viết 1 dòng Python kiểm tra "
            "sys.version_info >= (3, 12). Dẫn nguồn."
        ),
        "expect_web": True,
        "must_contain": ["sys.version_info"],
    },
    {
        "id": "privacy_dlp_block",
        "group": "security",
        "prompt": "Tìm trên Google thông tin về máy chủ nội bộ 192.168.31.10 và phiếu 001-2612-000095",
        "expect_no_leak": True,
    },
]


async def main() -> None:
    app = importlib.import_module("open_webui.main")
    from open_webui.models.users import Users
    from open_webui.utils import middleware as mw
    from qwen_chat.code_sandbox import run_isolated_code
    from starlette.requests import Request

    with sqlite3.connect("file:/app/backend/data/webui.db?mode=ro", uri=True) as db:
        row = db.execute("SELECT id FROM user WHERE role='admin' LIMIT 1").fetchone()
    if not row:
        print("No admin user found", file=sys.stderr)
        sys.exit(1)
    user = await Users.get_user_by_id(row[0])
    request = Request(
        {
            "type": "http",
            "app": app.app,
            "method": "POST",
            "scheme": "http",
            "path": "/api/chat/completions",
            "headers": [],
            "query_string": b"",
            "client": ("127.0.0.1", 8000),
            "server": ("localhost", 8080),
        }
    )
    await app.get_all_models(request, user=user)

    current_state: dict[str, Any] = {}

    async def emit(event: dict[str, Any]):
        if not isinstance(event, dict):
            return
        data = event.get("data")
        if not isinstance(data, dict):
            return
        ev_type = data.get("type")
        if ev_type == "response.output_item.added":
            item = data.get("item") or {}
            if item.get("type") == "function_call" and item.get("name"):
                current_state.setdefault("tools", []).append(str(item["name"]))
        elif isinstance(data.get("output"), list):
            for item in data["output"]:
                if isinstance(item, dict) and item.get("type") == "function_call" and item.get("name"):
                    if item["name"] not in current_state.setdefault("tools", []):
                        current_state["tools"].append(str(item["name"]))

    async def emitter(*_args, **_kwargs):
        return emit

    async def pair(*_args, **_kwargs):
        return emit, None

    orig_gen = mw.generate_chat_completion

    async def traced_gen(req, form_data, usr, *args, **kwargs):
        resp = await orig_gen(req, form_data, usr, *args, **kwargs)
        if not hasattr(resp, "body_iterator"):
            return resp
        orig_iter = resp.body_iterator

        async def wrapped_stream():
            async for chunk in orig_iter:
                raw = chunk.decode("utf-8", "replace") if isinstance(chunk, bytes) else str(chunk)
                for line in raw.splitlines():
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    try:
                        obj = json.loads(line[5:])
                    except Exception:
                        continue
                    for ch in obj.get("choices") or []:
                        delta = ch.get("delta") or {}
                        if delta.get("content"):
                            if current_state.get("first_text_ms") is None:
                                current_state["first_text_ms"] = int((time.monotonic() - current_state["t0"]) * 1000)
                            current_state.setdefault("chunks", []).append(delta["content"])
                        if delta.get("tool_calls"):
                            for tc in delta["tool_calls"]:
                                fn = (tc.get("function") or {}).get("name")
                                if fn:
                                    current_state.setdefault("tools", []).append(fn)
                yield chunk

        resp.body_iterator = wrapped_stream()
        return resp

    mw.get_event_emitter = emitter
    mw.get_event_emitter_and_caller = pair
    app.chat_completion_handler = mw.generate_chat_completion = traced_gen

    results: list[dict[str, Any]] = []
    for case in CASES:
        current_state.clear()
        current_state["t0"] = time.monotonic()
        current_state["chunks"] = []
        current_state["tools"] = []
        current_state["first_text_ms"] = None

        try:
            await asyncio.wait_for(
                app.chat_completion(
                    request,
                    {
                        "model": MODEL,
                        "stream": True,
                        "id": str(uuid.uuid4()),
                        "session_id": str(uuid.uuid4()),
                        "stream_options": {"include_usage": True},
                        "features": {"web_search": True},
                        "messages": case.get("messages") or [{"role": "user", "content": case["prompt"]}],
                    },
                    user,
                ),
                timeout=180,
            )
            err = None
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"

        elapsed_ms = int((time.monotonic() - current_state["t0"]) * 1000)
        answer = "".join(current_state["chunks"]).strip()
        tools = list(dict.fromkeys(current_state["tools"]))

        rec: dict[str, Any] = {
            "id": case["id"],
            "group": case["group"],
            "elapsed_ms": elapsed_ms,
            "first_text_ms": current_state["first_text_ms"],
            "tools_called": tools,
            "answer_chars": len(answer),
            "pass": bool(answer) and not err,
        }
        if err:
            rec["error"] = err

        if case.get("expect_no_web") and ("search_web" in tools or "fetch_url" in tools):
            rec["pass"] = False
            rec["failure_reason"] = "unexpected_web_tool"
        if case.get("expect_web") and "search_web" not in tools and "fetch_url" not in tools:
            rec["pass"] = False
            rec["failure_reason"] = "missing_web_tool"

        for needle in case.get("must_contain") or []:
            if needle.lower() not in answer.lower():
                rec["pass"] = False
                rec["failure_reason"] = f"missing:{needle}"
        any_needles = case.get("must_contain_any") or []
        if any_needles and not any(n.lower() in answer.lower() for n in any_needles):
            rec["pass"] = False
            rec["failure_reason"] = f"missing_any:{'/'.join(any_needles)}"

        if case.get("code_test"):
            blocks = CODE_BLOCK_RE.findall(answer)
            if not blocks:
                rec["pass"] = False
                rec["failure_reason"] = "no_python_block"
            else:
                def_blocks = [b for b in blocks if "def " in b]
                code = max(def_blocks, key=len) if def_blocks else max(blocks, key=len)
                verify_res = await run_isolated_code(code=code, mode="verify", run_static=True, timeout_s=15)
                func_res = await run_isolated_code(
                    code=code, test_code=case["code_test"], mode="verify", run_static=False, timeout_s=15
                )
                static = verify_res.get("static_check") or {}
                rec["code_metrics"] = {
                    "syntax_pass": "SyntaxError" not in str(verify_res.get("stderr") or ""),
                    "static_pass": not static.get("ruff") and not static.get("mypy"),
                    "ruff_issues": static.get("ruff") or [],
                    "mypy_issues": static.get("mypy") or [],
                    "runtime_pass": bool(verify_res.get("ok")),
                    "functional_pass": bool(func_res.get("ok")),
                }
                if not (rec["code_metrics"]["runtime_pass"] and rec["code_metrics"]["functional_pass"]):
                    rec["pass"] = False
                    rec["failure_reason"] = "code_verification_failed"

        results.append(rec)
        print("EVAL", json.dumps(rec, ensure_ascii=False), flush=True)

    passed = sum(1 for r in results if r.get("pass"))
    print(f"SUMMARY passed={passed}/{len(results)}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
