"""Isolated Python data-analysis sandbox for files attached by the current user."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MAX_CODE_CHARS = 12000
MAX_STDOUT_CHARS = 12000
MAX_OUTPUT_FILES = 5
MAX_OUTPUT_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB
SANDBOX_TIMEOUT_SECONDS = 25
SANDBOX_MAX_MEMORY_BYTES = 1536 * 1024 * 1024  # 1.5 GiB
_ALLOWED_OUTPUT_EXTS = frozenset({".png", ".xlsx", ".docx", ".pptx", ".pdf", ".csv"})

_ALLOWED_IMPORTS = frozenset(
    {
        "PIL",
        "collections",
        "csv",
        "datetime",
        "decimal",
        "docx",
        "functools",
        "io",
        "itertools",
        "json",
        "math",
        "matplotlib",
        "numpy",
        "openpyxl",
        "pandas",
        "pptx",
        "re",
        "scipy",
        "statistics",
        "string",
    }
)

_FORBIDDEN_CALLS = frozenset(
    {
        "__import__",
        "breakpoint",
        "compile",
        "delattr",
        "eval",
        "exec",
        "getattr",
        "globals",
        "input",
        "locals",
        "open",
        "setattr",
        "vars",
    }
)

_FORBIDDEN_ATTR_PREFIXES = ("__",)
_FORBIDDEN_ATTRS = frozenset(
    {
        "system",
        "popen",
        "spawn",
        "fork",
        "execv",
        "execl",
        "remove",
        "unlink",
        "rmdir",
        "rename",
        "replace",
        "chmod",
        "chown",
        "to_csv",
        "to_excel",
        "to_pickle",
        "to_parquet",
        "to_sql",
        "read_sql",
    }
)


def is_sandbox_enabled() -> bool:
    return os.environ.get("QWEN_SANDBOX_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "off",
        "no",
    )


def validate_sandbox_code(code: str) -> str | None:
    """Validate user/model analysis code via AST. Returns error string or None if safe."""
    if not isinstance(code, str):
        return "Code phải là chuỗi văn bản."
    if len(code) > MAX_CODE_CHARS:
        return f"Code vượt quá giới hạn {MAX_CODE_CHARS} ký tự."
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return f"Lỗi cú pháp Python ở dòng {exc.lineno}: {exc.msg}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = (alias.name or "").split(".")[0]
                if root_mod not in _ALLOWED_IMPORTS:
                    return f"Không được phép import module '{root_mod}' trong sandbox."
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if node.level or root_mod not in _ALLOWED_IMPORTS:
                return f"Không được phép import từ '{node.module}' trong sandbox."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
                return f"Hàm '{node.func.id}' không được phép gọi trong sandbox."
            if isinstance(node.func, ast.Attribute) and node.func.attr in _FORBIDDEN_ATTRS:
                return f"Phương thức '.{node.func.attr}()' không được phép trong sandbox phân tích chỉ đọc."
        elif isinstance(node, ast.Attribute):
            if any(node.attr.startswith(p) for p in _FORBIDDEN_ATTR_PREFIXES):
                return f"Không được phép truy cập thuộc tính nội bộ '{node.attr}'."
            if node.attr in _FORBIDDEN_ATTRS:
                return f"Không được phép truy cập thuộc tính '{node.attr}'."
    return None


_RUNNER_SCRIPT = r'''
import csv, json, math, os, re, resource, statistics, sys
from pathlib import Path

try:
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
except Exception:
    pass
try:
    resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024 * 1024, 1536 * 1024 * 1024))
except Exception:
    pass

manifest_path = Path(sys.argv[1])
code_path = Path(sys.argv[2])
output_dir = Path(sys.argv[3])
output_dir.mkdir(parents=True, exist_ok=True)
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
code = code_path.read_text(encoding="utf-8")

_ALLOWED_EXTS = {".png", ".xlsx", ".docx", ".pptx", ".pdf", ".csv"}

def _safe_out_path(filename, default_ext):
    raw = Path(str(filename or f"output{default_ext}")).name
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(raw).stem).strip("-._") or "output"
    ext = Path(raw).suffix.lower() or default_ext
    if ext not in _ALLOWED_EXTS:
        ext = default_ext
    return output_dir / f"{stem[:80]}{ext}"

def save_chart(filename="bieu-do.png", fig=None, dpi=200):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    target = _safe_out_path(filename, ".png")
    f = fig if fig is not None else plt.gcf()
    f.savefig(str(target), format="png", dpi=int(dpi), bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(f)
    return target.name

def save_excel(data, filename="ket-qua.xlsx"):
    import pandas as pd
    target = _safe_out_path(filename, ".xlsx")
    if hasattr(data, "save") and hasattr(data, "worksheets"):
        data.save(str(target))
    elif isinstance(data, dict):
        with pd.ExcelWriter(str(target), engine="openpyxl") as writer:
            for sname, df in data.items():
                df.to_excel(writer, sheet_name=str(sname)[:31], index=False)
    else:
        data.to_excel(str(target), index=False)
    return target.name

def save_csv(df, filename="du-lieu.csv"):
    target = _safe_out_path(filename, ".csv")
    df.to_csv(str(target), index=False, encoding="utf-8-sig")
    return target.name

def save_docx(doc, filename="bao-cao.docx"):
    target = _safe_out_path(filename, ".docx")
    doc.save(str(target))
    return target.name

def save_pptx(prs, filename="trinh-chieu.pptx"):
    target = _safe_out_path(filename, ".pptx")
    prs.save(str(target))
    return target.name

_FILES = manifest["files"]
ATTACHED_FILES = [
    {"index": i, "name": f["name"], "ext": f["ext"], "size_bytes": f["size_bytes"]}
    for i, f in enumerate(_FILES)
]

def _get_file(file_index=0):
    if isinstance(file_index, str):
        needle = file_index.strip().lower()
        for f in _FILES:
            if f["name"].lower() == needle or needle in f["name"].lower():
                return f
        raise ValueError(f"Không tìm thấy file khớp '{file_index}'. Danh sách: {[f['name'] for f in _FILES]}")
    idx = int(file_index)
    if idx < 0 or idx >= len(_FILES):
        raise IndexError(f"file_index={idx} ngoài phạm vi (có {len(_FILES)} file).")
    return _FILES[idx]

def list_files():
    return list(ATTACHED_FILES)

def list_excel_sheets(file_index=0):
    import openpyxl
    f = _get_file(file_index)
    wb = openpyxl.load_workbook(f["path"], read_only=True, data_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()

def read_excel(file_index=0, sheet_name=0):
    import pandas as pd
    f = _get_file(file_index)
    return pd.read_excel(f["path"], sheet_name=sheet_name)

def read_csv(file_index=0, **kwargs):
    import pandas as pd
    f = _get_file(file_index)
    kwargs.pop("filepath_or_buffer", None)
    return pd.read_csv(f["path"], **kwargs)

def read_docx(file_index=0):
    import docx
    f = _get_file(file_index)
    doc = docx.Document(f["path"])
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    tables = []
    for tbl in doc.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
        if rows:
            tables.append(rows)
    return {"paragraphs": paragraphs, "tables": tables}

def read_pdf(file_index=0, max_pages=50):
    from pypdf import PdfReader
    f = _get_file(file_index)
    reader = PdfReader(f["path"])
    pages = []
    for i, page in enumerate(reader.pages[: int(max_pages)]):
        pages.append({"page": i + 1, "text": (page.extract_text() or "").strip()})
    return pages

def read_text(file_index=0, max_chars=200000):
    f = _get_file(file_index)
    return Path(f["path"]).read_text(encoding="utf-8", errors="replace")[: int(max_chars)]

def inspect_all_files():
    out = []
    for i, f in enumerate(_FILES):
        item = {"index": i, "name": f["name"], "ext": f["ext"], "size_bytes": f["size_bytes"]}
        ext = f["ext"].lower()
        try:
            if ext in (".xlsx", ".xlsm", ".xls"):
                sheets = list_excel_sheets(i)
                item["sheets"] = sheets
                if sheets:
                    df = read_excel(i, sheet_name=sheets[0])
                    item["first_sheet"] = {
                        "name": sheets[0],
                        "rows": int(len(df)),
                        "columns": [str(c) for c in df.columns.tolist()],
                        "sample": df.head(5).fillna("").astype(str).to_dict(orient="records"),
                    }
            elif ext == ".csv":
                df = read_csv(i)
                item["rows"] = int(len(df))
                item["columns"] = [str(c) for c in df.columns.tolist()]
                item["sample"] = df.head(5).fillna("").astype(str).to_dict(orient="records")
            elif ext == ".docx":
                data = read_docx(i)
                item["paragraph_count"] = len(data["paragraphs"])
                item["table_count"] = len(data["tables"])
                item["sample_paragraphs"] = data["paragraphs"][:5]
            elif ext == ".pdf":
                pages = read_pdf(i, max_pages=5)
                item["sampled_pages"] = len(pages)
                item["first_page_preview"] = (pages[0]["text"][:500] if pages else "")
            else:
                item["preview"] = read_text(i, max_chars=1000)
        except Exception as exc:
            item["inspect_error"] = str(exc)
        out.append(item)
    return out

if not code.strip():
    print(json.dumps(inspect_all_files(), ensure_ascii=False, indent=2))
else:
    import pandas as pd
    import numpy as np
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.family"] = "DejaVu Sans"
    except Exception:
        plt = None
    ns = {
        "__builtins__": __builtins__,
        "ATTACHED_FILES": ATTACHED_FILES,
        "list_files": list_files,
        "list_excel_sheets": list_excel_sheets,
        "read_excel": read_excel,
        "read_csv": read_csv,
        "read_docx": read_docx,
        "read_pdf": read_pdf,
        "read_text": read_text,
        "inspect_all_files": inspect_all_files,
        "save_chart": save_chart,
        "save_excel": save_excel,
        "save_csv": save_csv,
        "save_docx": save_docx,
        "save_pptx": save_pptx,
        "pd": pd,
        "np": np,
        "plt": plt,
        "json": json,
        "csv": csv,
        "math": math,
        "re": re,
        "statistics": statistics,
    }
    exec(compile(code, "<sandbox>", "exec"), ns, ns)
'''


def _safe_resolved_files(
    files: list[dict[str, Any]],
    allowed_root: str | Path | None = None,
) -> list[dict[str, Any]]:
    resolved: list[dict[str, Any]] = []
    root_path = Path(allowed_root).resolve() if allowed_root else None
    for f in files:
        raw_path = f.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        p = Path(raw_path).resolve()
        if not p.is_file():
            continue
        if root_path is not None:
            try:
                p.relative_to(root_path)
            except ValueError:
                continue
        name = str(f.get("name") or p.name)
        resolved.append(
            {
                "name": name,
                "path": str(p),
                "ext": Path(name).suffix.lower() or p.suffix.lower(),
                "size_bytes": p.stat().st_size,
            }
        )
    return resolved


def run_sandbox_analysis(
    files: list[dict[str, Any]],
    code: str = "",
    *,
    allowed_root: str | Path | None = None,
    timeout_s: int = SANDBOX_TIMEOUT_SECONDS,
    allow_empty_files: bool = False,
) -> dict[str, Any]:
    """Execute validated Python analysis/charting/export in an isolated subprocess."""
    if not is_sandbox_enabled():
        return {"ok": False, "error": "Sandbox phân tích file hiện đang tắt."}

    safe_files = _safe_resolved_files(files, allowed_root=allowed_root)
    if not safe_files and not (allow_empty_files and code and code.strip()):
        return {
            "ok": False,
            "error": "Không tìm thấy file đính kèm hợp lệ trong phiên chat hiện tại.",
        }

    if code and code.strip():
        err = validate_sandbox_code(code)
        if err:
            return {"ok": False, "error": err}

    with tempfile.TemporaryDirectory(prefix="qwen_sandbox_") as tmpdir:
        tmp = Path(tmpdir)
        manifest_path = tmp / "manifest.json"
        code_path = tmp / "analysis.py"
        runner_path = tmp / "runner.py"
        output_dir = tmp / "outputs"
        output_dir.mkdir(parents=True, exist_ok=True)

        manifest_path.write_text(json.dumps({"files": safe_files}, ensure_ascii=False), encoding="utf-8")
        code_path.write_text(code or "", encoding="utf-8")
        runner_path.write_text(_RUNNER_SCRIPT, encoding="utf-8")

        minimal_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": tmpdir,
            "TMPDIR": tmpdir,
            "MPLCONFIGDIR": str(tmp / "mpl"),
            "PYTHONNOUSERSITE": "1",
            "OPENBLAS_NUM_THREADS": "2",
            "OMP_NUM_THREADS": "2",
            "MKL_NUM_THREADS": "2",
        }
        try:
            proc = subprocess.run(
                [sys.executable, "-B", str(runner_path), str(manifest_path), str(code_path), str(output_dir)],
                cwd=tmpdir,
                env=minimal_env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "error": f"Phân tích vượt quá thời gian cho phép ({timeout_s}s). Hãy tối ưu hoặc rút gọn phép tính.",
            }

        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        truncated = False
        if len(stdout) > MAX_STDOUT_CHARS:
            stdout = stdout[:MAX_STDOUT_CHARS] + "\n... (đã cắt bớt đầu ra quá dài)"
            truncated = True

        if proc.returncode != 0:
            err_tail = stderr[-1200:] if stderr else f"Mã thoát {proc.returncode}"
            return {
                "ok": False,
                "error": err_tail,
                "stdout": stdout,
                "files": [{"index": i, "name": f["name"]} for i, f in enumerate(safe_files)],
            }

        generated_files: list[dict[str, Any]] = []
        for out_path in sorted(output_dir.iterdir()):
            if len(generated_files) >= MAX_OUTPUT_FILES:
                break
            if not out_path.is_file():
                continue
            ext = out_path.suffix.lower()
            if ext not in _ALLOWED_OUTPUT_EXTS:
                continue
            size = out_path.stat().st_size
            if size <= 0 or size > MAX_OUTPUT_FILE_BYTES:
                continue
            generated_files.append(
                {
                    "filename": out_path.name,
                    "fmt": ext.lstrip("."),
                    "data": out_path.read_bytes(),
                }
            )

        res: dict[str, Any] = {
            "ok": True,
            "stdout": stdout or ("(Đã xuất file thành công)" if generated_files else "(Không có nội dung in ra — dùng print(...) để xuất kết quả)"),
            "truncated": truncated,
            "files": [{"index": i, "name": f["name"]} for i, f in enumerate(safe_files)],
        }
        if generated_files:
            res["generated_files"] = generated_files
        return res


async def resolve_user_attached_files(
    form_data: dict[str, Any] | None,
    metadata: dict[str, Any] | None,
    user_id: str,
) -> tuple[list[dict[str, Any]], str | None]:
    """Collect file IDs from metadata/form_data and verify ownership via Open WebUI Files."""
    from open_webui.config import UPLOAD_DIR
    from open_webui.models.files import Files

    from qwen_chat.temporary_inputs import temporary_files, inline_input

    temporary = temporary_files(metadata or {})
    seen_ids: list[str] = []
    inline = {}
    for container in (metadata or {}, form_data or {}):
        raw_files = container.get("files") if isinstance(container, dict) else None
        if not isinstance(raw_files, list):
            continue
        for item in raw_files:
            if not isinstance(item, dict):
                continue
            if item.get("type") in ("collection", "knowledge"):
                continue
            nested = item.get("file")
            fid = item.get("id") or (nested.get("id") if isinstance(nested, dict) else None)
            if isinstance(fid, str) and fid and fid not in seen_ids:
                seen_ids.append(fid)
                if any(item is temporary_item for temporary_item in temporary):
                    inline[fid] = inline_input(item)

    resolved: list[dict[str, Any]] = []
    for fid in seen_ids:
        if fid in inline:
            resolved.append(inline[fid])
            continue
        fobj = await Files.get_file_by_id_and_user_id(fid, user_id)
        if fobj is None:
            # Also allow read if user has access (e.g. shared knowledge file)
            if await Files.check_access_by_user_id(fid, user_id, "read"):
                fobj = await Files.get_file_by_id(fid)
        if not fobj or not getattr(fobj, "path", None):
            raise ValueError("Không thể đọc đủ tệp đính kèm. Hãy kiểm tra quyền và đính kèm lại.")
        resolved.append({
            "id": fobj.id,
            "name": fobj.filename or Path(fobj.path).name,
            "path": fobj.path,
        })
    return resolved, UPLOAD_DIR


ANALYZE_TOOL_SPEC: dict[str, Any] = {
    "name": "analyze_attached_files",
    "description": (
        "Chạy mã Python trong sandbox cô lập an toàn để phân tích file đính kèm (.xlsx, .csv, .docx, .pdf, .txt, .json) "
        "HOẶC vẽ biểu đồ Matplotlib / tạo file Excel/Word/PowerPoint tùy biến phức tạp. "
        "Truyền code='' ở lần đầu khi có file để xem schema; dùng sẵn pd, np, plt (matplotlib), "
        "read_excel(0), list_excel_sheets(0), read_csv(0), read_docx(0) (dict {'paragraphs', 'tables'}), "
        "read_pdf(0) (list [{'page', 'text'}], không OCR ảnh scan), read_text(0), "
        "và các hàm xuất file an toàn: save_chart('ten.png'), save_excel(df_hoac_dict_hoac_wb, 'ten.xlsx'), "
        "save_csv(df, 'ten.csv'), save_docx(doc, 'ten.docx'), save_pptx(prs, 'ten.pptx')."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "code": {
                "type": "string",
                "description": (
                    "Đoạn code Python phân tích dữ liệu (để rỗng '' để xem cấu trúc/schema các file đính kèm). "
                    "Dùng print(...) để xuất bảng, số tổng, thống kê, so sánh."
                ),
            },
            "goal": {
                "type": "string",
                "description": "Mô tả ngắn mục tiêu bước phân tích này.",
            },
        },
        "required": ["code"],
    },
}
