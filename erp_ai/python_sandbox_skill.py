"""Skill #3: Isolated Python Analysis Sandbox for verified ERP/MES tables.

Runs deterministic quantitative calculations (ratios, Pareto, period diffs,
statistical summaries) on already-verified table data inside an isolated
Python subprocess with:
  1. Static AST allowlist guard (no arbitrary imports, no dunder escapes, no I/O)
  2. Clean subprocess environment (`env={}`, `-I` isolated mode, CPU/RAM/FSIZE rlimits)
  3. Hard wall-clock timeout and structured JSON output verification
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import json
import math
import os
import subprocess
import sys
import time
from typing import Any

from .presentation import _infer_columns, _value
from .skill_registry import SkillSpec

ALLOWED_MODULES = frozenset({
    "math",
    "statistics",
    "decimal",
    "datetime",
    "collections",
    "itertools",
    "functools",
})

FORBIDDEN_NAMES = frozenset({
    "open", "eval", "exec", "compile", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "input", "breakpoint", "help", "dir",
    "type", "object", "memoryview", "super", "classmethod", "staticmethod",
    "property", "os", "sys", "subprocess", "socket", "http", "urllib",
    "pathlib", "shutil", "ctypes", "importlib", "builtins", "pickle",
})

MAX_CODE_CHARS = 8000
MAX_INPUT_CHARS = 512_000
MAX_OUTPUT_CHARS = 64_000


class SandboxValidationError(ValueError):
    """Raised when sandbox code violates static AST security rules."""


def validate_sandbox_code(code: str) -> None:
    """Validate user/agent analysis code via AST before spawning any subprocess."""
    if not isinstance(code, str) or not code.strip():
        raise SandboxValidationError("empty_code")
    if len(code) > MAX_CODE_CHARS:
        raise SandboxValidationError("code_too_long")
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        raise SandboxValidationError(f"syntax_error: {exc.msg}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".", 1)[0]
                if root_mod not in ALLOWED_MODULES:
                    raise SandboxValidationError(f"forbidden_import:{root_mod}")
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".", 1)[0]
            if node.level != 0 or root_mod not in ALLOWED_MODULES:
                raise SandboxValidationError(f"forbidden_import:{root_mod or 'relative'}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr in FORBIDDEN_NAMES:
                raise SandboxValidationError(f"forbidden_attribute:{node.attr}")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__") or node.id in FORBIDDEN_NAMES:
                raise SandboxValidationError(f"forbidden_name:{node.id}")


_RUNNER_SCRIPT = r"""
import collections, datetime, decimal, functools, io, itertools, json, math, resource, statistics, sys

def _apply_limits(cpu_sec, mem_bytes):
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_sec, cpu_sec))
    except Exception:
        pass
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    except Exception:
        pass
    try:
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
    except Exception:
        pass

payload = json.loads(sys.stdin.read())
_apply_limits(int(payload.get("cpu_sec", 5)), int(payload.get("mem_bytes", 256 * 1024 * 1024)))

ALLOWED = {
    "math": math,
    "statistics": statistics,
    "decimal": decimal,
    "datetime": datetime,
    "collections": collections,
    "itertools": itertools,
    "functools": functools,
}

def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = str(name or "").split(".", 1)[0]
    if level != 0 or root not in ALLOWED:
        raise ImportError(f"forbidden import: {name}")
    return ALLOWED[root]

SAFE_BUILTINS = {
    "__import__": _safe_import,
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
    "divmod": divmod, "enumerate": enumerate, "filter": filter, "float": float,
    "frozenset": frozenset, "int": int, "isinstance": isinstance, "len": len,
    "list": list, "map": map, "max": max, "min": min, "pow": pow, "print": print,
    "range": range, "reversed": reversed, "round": round, "set": set,
    "slice": slice, "sorted": sorted, "str": str, "sum": sum, "tuple": tuple,
    "zip": zip, "Exception": Exception, "ValueError": ValueError,
    "KeyError": KeyError, "ZeroDivisionError": ZeroDivisionError,
}

buf = io.StringIO()
env_globals = {
    "__builtins__": SAFE_BUILTINS,
    "tables": payload.get("tables") or {},
    "math": math,
    "statistics": statistics,
    "Decimal": decimal.Decimal,
    "datetime": datetime,
    "collections": collections,
    "itertools": itertools,
    "functools": functools,
}
old_stdout = sys.stdout
sys.stdout = buf
try:
    exec(compile(payload["code"], "<sandbox>", "exec"), env_globals, env_globals)
finally:
    sys.stdout = old_stdout

out = {
    "result": env_globals.get("result"),
    "rows": env_globals.get("rows"),
    "summary": env_globals.get("summary"),
    "stdout": buf.getvalue()[:4000],
}
sys.stdout.write(json.dumps(out, ensure_ascii=False, default=str))
"""


def _has_non_finite(obj: Any) -> bool:
    if isinstance(obj, float):
        return not math.isfinite(obj)
    if isinstance(obj, dict):
        return any(_has_non_finite(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_has_non_finite(v) for v in obj)
    return False


@dataclass
class PythonAnalysisSandboxSkill:
    """Isolated quantitative analysis skill operating only on verified tabular data."""

    timeout_sec: float = 5.0
    max_memory_mb: int = 256
    max_rows: int = 200
    allowed_roles: tuple[str, ...] = ("admin", "analyst", "planner", "manager")

    def acl_check(self, user: dict | None, context: dict | None = None) -> bool:
        if not isinstance(user, dict):
            return False
        if (
            os.getenv("HTMP_PILOT_OPEN_SKILLS", "").strip().lower() in ("1", "true", "yes")
            and (user.get("id") or user.get("email"))
        ):
            return True
        if isinstance(context, dict) and context.get("python_sandbox") is True:
            return True
        if user.get("python_sandbox") is True:
            return True
        roles = set()
        if isinstance(user.get("role"), str):
            roles.add(user["role"].strip().casefold())
        for key in ("roles", "groups"):
            vals = user.get(key)
            if isinstance(vals, (list, tuple, set)):
                roles.update(str(v).strip().casefold() for v in vals if str(v).strip())
        return bool(roles & {r.casefold() for r in self.allowed_roles})

    def retrieve(self, *_args, **_kwargs) -> dict:
        return {
            "capabilities": ["ratios", "pareto", "period_comparison", "statistics"],
            "allowed_modules": sorted(ALLOWED_MODULES),
            "timeout_sec": self.timeout_sec,
        }

    def execute(
        self,
        code: str,
        tables: dict[str, list[dict]] | None = None,
        *,
        user: dict | None = None,
        context: dict | None = None,
    ) -> dict:
        if not self.acl_check(user, context):
            return {"status": "forbidden", "error": "sandbox_forbidden"}
        try:
            validate_sandbox_code(code)
        except SandboxValidationError as exc:
            return {"status": "rejected", "error": str(exc)}

        safe_tables = tables if isinstance(tables, dict) else {}
        payload_dict = {
            "code": code,
            "tables": safe_tables,
            "cpu_sec": max(1, int(math.ceil(self.timeout_sec))),
            "mem_bytes": int(self.max_memory_mb) * 1024 * 1024,
        }
        encoded_in = json.dumps(payload_dict, ensure_ascii=False, default=str)
        if len(encoded_in) > MAX_INPUT_CHARS:
            return {"status": "rejected", "error": "input_too_large"}

        started = time.monotonic()
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", _RUNNER_SCRIPT],
                input=encoded_in,
                capture_output=True,
                text=True,
                timeout=float(self.timeout_sec),
                cwd="/tmp",
                env={},
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "error": "sandbox_timeout", "elapsed_ms": round((time.monotonic() - started) * 1000)}
        except Exception:
            return {"status": "backend_error", "error": "sandbox_launch_failed"}

        elapsed_ms = round((time.monotonic() - started) * 1000)
        if proc.returncode != 0:
            err_line = (proc.stderr or "").strip().splitlines()[-1:] or ["execution_failed"]
            return {"status": "error", "error": err_line[0][:300], "elapsed_ms": elapsed_ms}
        if len(proc.stdout) > MAX_OUTPUT_CHARS:
            return {"status": "error", "error": "output_too_large", "elapsed_ms": elapsed_ms}
        try:
            parsed = json.loads(proc.stdout)
        except ValueError:
            return {"status": "error", "error": "invalid_sandbox_output", "elapsed_ms": elapsed_ms}
        parsed["status"] = "answered"
        parsed["elapsed_ms"] = elapsed_ms
        return self.verify(parsed)

    def verify(self, result: dict) -> dict:
        if not isinstance(result, dict):
            return {"status": "error", "error": "invalid_result"}
        if result.get("status") != "answered":
            return result
        if _has_non_finite(result.get("result")) or _has_non_finite(result.get("rows")):
            return {"status": "error", "error": "non_finite_number"}
        rows = result.get("rows")
        has_more = False
        total_rows = None
        if isinstance(rows, list):
            dict_rows = [r for r in rows if isinstance(r, dict)]
            total_rows = len(dict_rows)
            if total_rows > self.max_rows:
                dict_rows = dict_rows[: self.max_rows]
                has_more = True
            result["rows"] = dict_rows
            result["total_rows"] = total_rows
            result["has_more"] = has_more
        result["sources"] = [{"id": "sandbox:python_analysis", "domain": "python_sandbox"}]
        return result

    def present(self, result: dict) -> list[dict]:
        status = (result or {}).get("status")
        if status == "forbidden":
            return [{"type": "summary", "text": "Bạn chưa được cấp quyền sử dụng công cụ phân tích Python cô lập.", "source_ids": []}]
        if status != "answered":
            err = (result or {}).get("error") or status or "error"
            return [{"type": "summary", "text": f"Không thể hoàn tất phép tính phân tích ({err}).", "source_ids": []}]
        blocks: list[dict] = []
        source_ids = [s["id"] for s in (result.get("sources") or ()) if isinstance(s, dict) and s.get("id")]
        summary_text = str(result.get("summary") or "").strip()
        if not summary_text and result.get("result") is not None:
            summary_text = f"Kết quả phân tích: {result['result']}."
        if summary_text:
            blocks.append({"type": "summary", "text": summary_text, "source_ids": source_ids})
        rows = result.get("rows")
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            columns = _infer_columns(rows, {})
            blocks.append({
                "type": "table",
                "title": "Bảng kết quả phân tích Python",
                "columns": columns,
                "rows": [{c["key"]: _value(row.get(c["key"])) for c in columns} for row in rows],
                "total_rows": result.get("total_rows", len(rows)),
                "returned_rows": len(rows),
                "has_more": bool(result.get("has_more")),
                "source_ids": source_ids,
            })
        return blocks or [{"type": "summary", "text": "Phép tính phân tích đã chạy xong nhưng không có dữ liệu đầu ra.", "source_ids": source_ids}]

    def as_skill_spec(self) -> SkillSpec:
        return SkillSpec(
            name="python_analysis_sandbox",
            version="2026-12-15-v1",
            description="Phân tích định lượng xác định (tỷ lệ, Pareto, so sánh kỳ) trên dữ liệu bảng đã xác minh trong sandbox Python cô lập.",
            capabilities=("quantitative_analysis", "pareto", "period_comparison", "isolated_execution"),
            read_only=True,
            acl_check=self.acl_check,
            retrieve=self.retrieve,
            execute=self.execute,
            verify=self.verify,
            present=self.present,
        )
