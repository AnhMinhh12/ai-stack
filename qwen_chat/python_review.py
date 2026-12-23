"""Review fenced Python in direct Qwen answers before releasing the block to WebUI."""
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import sys

log = logging.getLogger(__name__)
OPEN = re.compile(r"(?im)^[ \t]*```(?:python3?|py)[ \t]*\r?\n")
CLOSE = re.compile(r"(?m)^[ \t]*```[ \t]*\r?(?:\n|$)")


def enabled(query):
    return bool(isinstance(query, str) and os.getenv("QWEN_PYTHON_REVIEW", "1").lower() not in {"0", "false", "off"}
            and re.search(r"\b(python3?|sqlite3?|pandas|pyqt\d?|tkinter|django|flask)\b", query or "", re.I)
            and re.search(r"\b(viết|sửa|lập trình|code|tạo|chương trình|script|write|fix|implement|generate)\b",
                          query or "", re.I))


def inspect_code(code):
    import subprocess
    proc = subprocess.run([sys.executable, "-I", "-S", str(Path(__file__).with_name("python_check.py"))],
                          input=code.encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=4, check=True)
    return json.loads(proc.stdout)


def check(code):
    return inspect_code(code)[0]


async def review(code):
    try:
        issues, fixes = await asyncio.to_thread(inspect_code, code)
    except Exception as exc:
        log.warning("qwen_python_check result=skipped type=%s", type(exc).__name__)
        return code, "\n> Chưa kiểm tra được cú pháp Python.\n\n"
    if fixes:
        lines = code.splitlines(keepends=True)
        for line, replacement in fixes.items():
            lines[int(line)-1] = replacement
        log.info("qwen_python_check result=repaired lines=%d", len(fixes))
        return "".join(lines), ""
    if not issues:
        log.info("qwen_python_check result=clean")
        return code, ""
    log.info("qwen_python_check result=unresolved lines=%d", len(issues))
    detail = " · ".join(f"dòng {i} — {msg}" for i, msg in issues.items())
    return code, f"\n> **Cần kiểm tra lại mã Python** ({detail}).\n\n"


async def checked_stream(stream):
    """Pass reasoning, usage and tool events through. Hold only fenced Python text."""
    pending = ""
    frame = None
    blocks = 0

    def emit(text):
        frame["choices"][0]["delta"]["content"] = text
        return "data: " + json.dumps(frame, ensure_ascii=False) + "\n\n"

    async for raw in stream:
        line = raw.decode("utf8", "replace") if isinstance(raw, bytes) else raw
        if not line.strip():
            yield raw
            continue
        try:
            event = json.loads(line[5:]) if line.startswith("data:") else {}
            choice, = event.get("choices", [])
            text = choice["delta"].get("content")
        except (ValueError, AttributeError, KeyError, TypeError):
            text = None
        if not text or not isinstance(text, str) or choice["delta"].get("tool_calls"):
            if pending:
                yield emit(pending)
                pending = ""
            yield raw
            continue
        if blocks >= 4:
            yield raw
            continue
        if not pending and "`" not in text:
            yield raw
            continue
        # vLLM can deliver the closing fence and finish_reason in the same event.
        finish = choice.get("finish_reason")
        if finish:
            choice["finish_reason"] = None
        frame = event
        pending += text
        while pending:
            if blocks >= 4 or len(pending) > 64000:
                yield emit(pending)
                pending = ""
                blocks = 4
                break
            start = OPEN.search(pending)
            if not start:
                tail = pending.rsplit("\n", 1)[-1]
                # A fence may be split across token boundaries.
                keep = len(tail) if len(tail) < 40 and tail.lstrip().startswith("`") else 0
                if len(pending) > keep:
                    yield emit(pending[:len(pending)-keep])
                    pending = pending[len(pending)-keep:]
                break
            if start.start():
                yield emit(pending[:start.start()])
                pending = pending[start.start():]
                start = OPEN.match(pending)
            end = CLOSE.search(pending, start.end())
            if not end:
                break
            blocks += 1
            code, warning = await review(pending[start.end():end.start()])
            yield emit(pending[:start.end()] + code + end.group() + warning)
            pending = pending[end.end():]
        if finish:
            if pending:
                yield emit(pending)
                pending = ""
            choice["finish_reason"] = finish
            yield emit("")
    if pending:
        yield emit(pending)
