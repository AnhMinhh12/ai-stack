"""Isolated ephemeral Python execution & static-verification service for Qwen chat.

Runs inside a hardened, network-isolated container (`internal: true`, read-only rootfs,
non-root UID, dropped Linux capabilities, tmpfs /tmp). Every request executes in a fresh
temporary directory deleted immediately after completion.
"""

from __future__ import annotations

import base64
import json
import os
import re
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="HTMP Qwen Code Sandbox", docs_url=None, redoc_url=None, openapi_url=None)

MAX_CODE_CHARS = 40000
MAX_STDOUT_CHARS = 12000
MAX_STDERR_CHARS = 4000
MAX_INPUT_FILES = 10
MAX_INPUT_FILE_BYTES = 15 * 1024 * 1024  # 15 MiB
MAX_OUTPUT_FILES = 5
MAX_OUTPUT_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_TIMEOUT_S = 25
ALLOWED_OUTPUT_EXTS = frozenset(
    {".py", ".zip", ".png", ".xlsx", ".docx", ".pptx", ".pdf", ".csv", ".json", ".txt", ".sql", ".html", ".md"}
)


class InputFile(BaseModel):
    name: str
    content_b64: str


class ExecuteRequest(BaseModel):
    code: str = ""
    test_code: str = ""
    mode: str = Field(default="verify", pattern="^(verify|analyze)$")
    files: list[InputFile] = Field(default_factory=list)
    timeout_s: int = Field(default=15, ge=1, le=MAX_TIMEOUT_S)
    run_static: bool = True


def _safe_filename(raw: str, default: str = "file.txt") -> str:
    name = Path(str(raw or default)).name
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", name).strip(".-")
    return (clean or default)[:120]


def _make_preexec(timeout_s: int):
    def _limits():
        cpu = max(2, min(MAX_TIMEOUT_S, int(timeout_s)))
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        except Exception:
            pass
        try:
            resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024 * 1024, 32 * 1024 * 1024))
        except Exception:
            pass
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except Exception:
            pass

    return _limits


def _minimal_env(workdir: Path) -> dict[str, str]:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(workdir),
        "TMPDIR": str(workdir),
        "MPLCONFIGDIR": str(workdir / ".mpl"),
        "RUFF_CACHE_DIR": str(workdir / ".ruff_cache"),
        "MYPY_CACHE_DIR": str(workdir / ".mypy_cache"),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "OPENBLAS_NUM_THREADS": "2",
        "OMP_NUM_THREADS": "2",
        "MKL_NUM_THREADS": "2",
    }


def _run_static_checks(solution_path: Path, workdir: Path, env: dict[str, str]) -> dict[str, list[str]]:
    ruff_issues: list[str] = []
    mypy_issues: list[str] = []

    try:
        r = subprocess.run(
            ["ruff", "check", "--select", "E9,F63,F7,F82,F821,F823,F841,E711,E712", "--output-format", "concise", str(solution_path)],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if line and not line.startswith(("Found ", "[*]", "All checks passed")):
                ruff_issues.append(line.replace(str(solution_path), "solution.py"))
                if len(ruff_issues) >= 12:
                    break
    except Exception as exc:
        ruff_issues.append(f"ruff_unavailable: {type(exc).__name__}")

    try:
        m = subprocess.run(
            [
                "mypy",
                "--no-color-output",
                "--no-error-summary",
                "--ignore-missing-imports",
                "--check-untyped-defs",
                "--cache-dir",
                str(workdir / ".mypy_cache"),
                str(solution_path),
            ],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        for line in (m.stdout or "").splitlines():
            line = line.strip()
            if line and ": error:" in line:
                mypy_issues.append(line.replace(str(solution_path), "solution.py"))
                if len(mypy_issues) >= 12:
                    break
    except Exception as exc:
        mypy_issues.append(f"mypy_unavailable: {type(exc).__name__}")

    return {"ruff": ruff_issues, "mypy": mypy_issues}


_ANALYZE_PRELUDE = r'''
import csv, json, math, os, re, shutil, statistics, sys
from pathlib import Path

WORK_DIR = Path(os.environ["SANDBOX_WORK_DIR"])
INPUT_DIR = WORK_DIR / "input"
OUTPUT_DIR = WORK_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
_FILES = json.loads((WORK_DIR / "manifest.json").read_text(encoding="utf-8"))["files"]
ATTACHED_FILES = [
    {"index": i, "name": f["name"], "ext": f["ext"], "size_bytes": f["size_bytes"]}
    for i, f in enumerate(_FILES)
]
_ALLOWED_EXTS = {".py", ".zip", ".png", ".xlsx", ".docx", ".pptx", ".pdf", ".csv", ".json", ".txt", ".sql", ".html", ".md"}

def _safe_out_path(filename, default_ext):
    raw = Path(str(filename or f"output{default_ext}")).name
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(raw).stem).strip("-._") or "output"
    ext = Path(raw).suffix.lower() or default_ext
    if ext not in _ALLOWED_EXTS:
        ext = default_ext
    return OUTPUT_DIR / f"{stem[:80]}{ext}"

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
    wb = openpyxl.load_workbook(_get_file(file_index)["path"], read_only=True, data_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()

def read_excel(file_index=0, sheet_name=0):
    import pandas as pd
    return pd.read_excel(_get_file(file_index)["path"], sheet_name=sheet_name)

def read_csv(file_index=0, **kwargs):
    import pandas as pd
    kwargs.pop("filepath_or_buffer", None)
    return pd.read_csv(_get_file(file_index)["path"], **kwargs)

def read_docx(file_index=0):
    import docx
    doc = docx.Document(_get_file(file_index)["path"])
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    tables = [[[cell.text.strip() for cell in row.cells] for row in tbl.rows] for tbl in doc.tables if tbl.rows]
    return {"paragraphs": paragraphs, "tables": tables}

def _ocr_pdf_page(pdf_path, page_num_1based, lang="vie+eng"):
    """Render a single PDF page via pdftoppm and run offline Tesseract OCR."""
    import subprocess
    img_prefix = WORK_DIR / f"_ocr_p{page_num_1based}"
    subprocess.run(
        ["pdftoppm", "-png", "-r", "200", "-f", str(page_num_1based), "-l", str(page_num_1based),
         "-singlefile", str(pdf_path), str(img_prefix)],
        check=True,
        capture_output=True,
        timeout=8,
    )
    img_file = Path(f"{img_prefix}.png")
    if not img_file.is_file():
        return ""
    try:
        proc = subprocess.run(
            ["tesseract", str(img_file), "stdout", "-l", lang, "--psm", "6"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return (proc.stdout or "").strip()
    finally:
        try:
            img_file.unlink()
        except OSError:
            pass

def read_pdf(file_index=0, max_pages=50, ocr_scanned=True, max_ocr_pages=10):
    from pypdf import PdfReader
    f = _get_file(file_index)
    reader = PdfReader(f["path"])
    pages = []
    ocr_used = 0
    for i, p in enumerate(reader.pages[:int(max_pages)]):
        text = (p.extract_text() or "").strip()
        used_ocr = False
        if ocr_scanned and len(text) < 20 and ocr_used < int(max_ocr_pages):
            try:
                ocr_text = _ocr_pdf_page(f["path"], i + 1)
                if ocr_text:
                    text = ocr_text
                    used_ocr = True
                    ocr_used += 1
            except Exception:
                pass
        item = {"page": i + 1, "text": text}
        if used_ocr:
            item["ocr"] = True
        pages.append(item)
    return pages

def read_text(file_index=0, max_chars=200000):
    return Path(_get_file(file_index)["path"]).read_text(encoding="utf-8", errors="replace")[:int(max_chars)]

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

def save_file(filename, content):
    target = _safe_out_path(filename, ".txt")
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(str(content), encoding="utf-8")
    return target.name

def inspect_step(file_index=0, render_views=True):
    """Parse CAD STEP (.step/.stp) geometry using OpenCASCADE (cascadio) + trimesh."""
    import cascadio
    import trimesh

    f = _get_file(file_index)
    path = Path(f["path"])
    header_text = path.read_text(encoding="latin-1", errors="ignore")[:32768]

    declared_unit = "mm"
    if re.search(r"CONVERSION_BASED_UNIT\s*\(\s*'INCH'", header_text, re.I):
        declared_unit = "inch"
    elif re.search(r"SI_UNIT\s*\(\s*\$\s*,\s*\.METRE\.\s*\)", header_text, re.I):
        declared_unit = "m"

    products = re.findall(r"PRODUCT\s*\(\s*'([^']*)'\s*,\s*'([^']*)'", header_text, re.I)
    product_names = list(dict.fromkeys(p[1] or p[0] for p in products if (p[1] or p[0]).strip()))[:15]

    glb_path = WORK_DIR / f"{path.stem}.glb"
    rc = cascadio.step_to_glb(str(path), str(glb_path), tol_linear=0.1, tol_angular=0.5)
    if rc != 0 or not glb_path.is_file():
        return {"ok": False, "file": f["name"], "error": f"Không chuyển đổi được tệp STEP (mã lỗi {rc})."}

    loaded = trimesh.load(str(glb_path))
    named_meshes = []
    if isinstance(loaded, trimesh.Scene):
        for gname, g in loaded.geometry.items():
            if isinstance(g, trimesh.Trimesh) and len(g.vertices) > 0:
                named_meshes.append((str(gname), g))
        meshes = [g for _, g in named_meshes]
        combined = trimesh.util.concatenate(meshes) if meshes else None
    elif isinstance(loaded, trimesh.Trimesh):
        if len(loaded.vertices) > 0:
            named_meshes.append((f["name"], loaded))
            meshes = [loaded]
            combined = loaded
        else:
            meshes = []
            combined = None
    else:
        meshes = []
        combined = None

    if combined is None:
        return {"ok": False, "file": f["name"], "error": "Không trích xuất được hình học 3D từ tệp STEP."}

    # glTF coordinates are in meters; convert cleanly to millimeters (mm / mm^2 / cm^3).
    combined.apply_scale(1000.0)
    combined.merge_vertices()
    expanded_meshes = []
    for bname, m in named_meshes:
        m.apply_scale(1000.0)
        m.merge_vertices()
        parts = m.split(only_watertight=False)
        if len(parts) > 1:
            for p_idx, part in enumerate(parts):
                expanded_meshes.append((f"{bname}#{p_idx + 1}", part))
        else:
            expanded_meshes.append((bname, m))
    meshes = [m for _, m in expanded_meshes]
    bodies_info = []
    total_body_volume_mm3 = 0.0
    all_bodies_watertight = True
    for idx, (bname, m) in enumerate(expanded_meshes):
        b_ext = [round(float(x), 3) for x in m.extents]
        b_area = round(float(m.area), 3)
        b_wt = bool(m.is_watertight)
        b_vol = round(float(abs(m.volume)), 3) if b_wt else None
        if b_vol is not None:
            total_body_volume_mm3 += b_vol
        else:
            all_bodies_watertight = False
        if idx < 25:
            bodies_info.append(
                {
                    "index": idx,
                    "name": bname,
                    "is_watertight": b_wt,
                    "bounding_box_mm": {"dx": b_ext[0], "dy": b_ext[1], "dz": b_ext[2]},
                    "surface_area_mm2": b_area,
                    "volume_cm3": round(b_vol / 1000.0, 3) if b_vol is not None else None,
                }
            )

    extents = [round(float(x), 3) for x in combined.extents]
    bounds_min = [round(float(x), 3) for x in combined.bounds[0]]
    bounds_max = [round(float(x), 3) for x in combined.bounds[1]]
    area_mm2 = round(float(combined.area), 3)
    volume_mm3 = round(total_body_volume_mm3, 3) if (meshes and all_bodies_watertight) else (
        round(float(abs(combined.volume)), 3) if combined.is_watertight else None
    )
    watertight_count = sum(1 for m in meshes if m.is_watertight)

    info = {
        "ok": True,
        "file": f["name"],
        "declared_step_unit": declared_unit,
        "reported_unit": "mm",
        "products": product_names,
        "body_count": len(meshes),
        "watertight_bodies": watertight_count,
        "is_watertight": bool(all_bodies_watertight and meshes) or bool(combined.is_watertight),
        "vertices": int(len(combined.vertices)),
        "faces": int(len(combined.faces)),
        "bounding_box_mm": {"dx": extents[0], "dy": extents[1], "dz": extents[2]},
        "bounds_min_mm": bounds_min,
        "bounds_max_mm": bounds_max,
        "surface_area_mm2": area_mm2,
        "volume_mm3": volume_mm3,
        "volume_cm3": round(volume_mm3 / 1000.0, 3) if volume_mm3 is not None else None,
        "bodies": bodies_info,
    }

    if render_views and len(combined.vertices) > 0:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        verts = combined.vertices
        step_n = max(1, len(verts) // 8000)
        pts = verts[::step_n]

        fig = plt.figure(figsize=(10, 8), dpi=160)
        fig.suptitle(f"CAD STEP: {f['name']} ({extents[0]} x {extents[1]} x {extents[2]} mm)", fontsize=11, fontweight="bold")
        views = [
            (221, pts[:, 0], pts[:, 1], "Top (X-Y)", "X", "Y"),
            (222, pts[:, 0], pts[:, 2], "Front (X-Z)", "X", "Z"),
            (223, pts[:, 1], pts[:, 2], "Side (Y-Z)", "Y", "Z"),
        ]
        for pos, x, y, title, xl, yl in views:
            ax = fig.add_subplot(pos)
            ax.scatter(x, y, s=1.5, alpha=0.75, color="#1E3A8A")
            ax.set_title(title, fontsize=9)
            ax.set_xlabel(f"{xl} (mm)", fontsize=8)
            ax.set_ylabel(f"{yl} (mm)", fontsize=8)
            ax.set_aspect("equal", adjustable="datalim")
            ax.grid(True, linestyle="--", alpha=0.35)

        ax3d = fig.add_subplot(224, projection="3d")
        ax3d.scatter(pts[:, 0], pts[:, 1], pts[:, 2], s=1.5, alpha=0.7, color="#0F766E")
        ax3d.set_title("Isometric 3D", fontsize=9)
        ax3d.set_xlabel("X", fontsize=8)
        ax3d.set_ylabel("Y", fontsize=8)
        ax3d.set_zlabel("Z", fontsize=8)

        fig.tight_layout()
        out_name = save_chart(f"{Path(f['name']).stem}-views.png", fig=fig, dpi=160)
        info["views_image"] = out_name

    return info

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
                item["first_page_preview"] = pages[0]["text"][:500] if pages else ""
            elif ext in (".step", ".stp"):
                item["cad_step"] = inspect_step(i, render_views=True)
            else:
                item["preview"] = read_text(i, max_chars=1000)
        except Exception as exc:
            item["inspect_error"] = str(exc)
        out.append(item)
    return out
'''


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True}


@app.post("/execute")
def execute(req: ExecuteRequest) -> dict[str, Any]:
    t0 = time.monotonic()
    if len(req.code) > MAX_CODE_CHARS or len(req.test_code) > MAX_CODE_CHARS:
        return {"ok": False, "error": f"Mã vượt quá giới hạn {MAX_CODE_CHARS} ký tự."}

    with tempfile.TemporaryDirectory(prefix="run_", dir="/tmp") as tmpdir:
        work = Path(tmpdir)
        input_dir = work / "input"
        output_dir = work / "output"
        input_dir.mkdir(parents=True, exist_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)

        _RESERVED_WORK_NAMES = frozenset(
            {"input", "output", "manifest.json", "solution.py", "test_solution.py", "user_code.py", "analyze_runner.py"}
        )
        manifest_files: list[dict[str, Any]] = []
        for idx, f in enumerate(req.files[:MAX_INPUT_FILES]):
            safe_name = _safe_filename(f.name, f"file_{idx}")
            raw_bytes = base64.b64decode(f.content_b64.encode("ascii"), validate=False)
            if len(raw_bytes) > MAX_INPUT_FILE_BYTES:
                return {"ok": False, "error": f"Tệp '{safe_name}' vượt quá giới hạn 15 MiB."}
            dest = input_dir / safe_name
            dest.write_bytes(raw_bytes)
            # Expose attached files by basename in the working directory as read-only
            # symlinks so standard calls like pd.read_excel("Book1.xlsx") work seamlessly
            # alongside read_excel(0) and INPUT_DIR.
            orig_base = Path(str(f.name or "")).name
            for alias in dict.fromkeys([safe_name, orig_base]):
                if not alias or alias in (".", "..") or alias in _RESERVED_WORK_NAMES or "/" in alias or "\\" in alias:
                    continue
                link_path = work / alias
                if not link_path.exists():
                    try:
                        link_path.symlink_to(dest)
                    except OSError:
                        pass
            manifest_files.append(
                {
                    "name": f.name,
                    "path": str(dest),
                    "ext": Path(safe_name).suffix.lower(),
                    "size_bytes": len(raw_bytes),
                }
            )
        (work / "manifest.json").write_text(json.dumps({"files": manifest_files}, ensure_ascii=False), encoding="utf-8")

        env = _minimal_env(work)
        env["SANDBOX_WORK_DIR"] = str(work)
        env["OUTPUT_DIR"] = str(output_dir)
        env["INPUT_DIR"] = str(input_dir)

        static_check: dict[str, list[str]] = {"ruff": [], "mypy": []}
        solution_path = work / "solution.py"

        if req.mode == "verify":
            solution_path.write_text(req.code, encoding="utf-8")
            if req.run_static and req.code.strip():
                static_check = _run_static_checks(solution_path, work, env)
            if req.test_code.strip():
                test_path = work / "test_solution.py"
                test_path.write_text(req.test_code, encoding="utf-8")
                cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", str(test_path)]
            else:
                cmd = [sys.executable, str(solution_path)]
        else:
            runner_path = work / "analyze_runner.py"
            body = req.code.strip() or "print(json.dumps(inspect_all_files(), ensure_ascii=False, indent=2))"
            user_script = work / "user_code.py"
            user_script.write_text(body, encoding="utf-8")
            runner_code = (
                _ANALYZE_PRELUDE
                + "\nimport pandas as pd, numpy as np\n"
                + "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
                + "plt.rcParams['font.family'] = 'DejaVu Sans'\n"
                + "exec(compile(Path(r'"
                + str(user_script)
                + "').read_text(encoding='utf-8'), 'user_code.py', 'exec'), globals())\n"
            )
            runner_path.write_text(runner_code, encoding="utf-8")
            cmd = [sys.executable, str(runner_path)]

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(work),
                env=env,
                capture_output=True,
                text=True,
                timeout=req.timeout_s,
                preexec_fn=_make_preexec(req.timeout_s),
            )
            exit_code = proc.returncode
            stdout = (proc.stdout or "").strip()
            stderr = (proc.stderr or "").strip()
            timed_out = False
        except subprocess.TimeoutExpired as exc:
            exit_code = 124
            stdout = (exc.stdout or b"").decode("utf-8", "replace").strip() if isinstance(exc.stdout, bytes) else (exc.stdout or "").strip()
            stderr = f"Quá thời gian thực thi ({req.timeout_s}s)."
            timed_out = True

        if len(stdout) > MAX_STDOUT_CHARS:
            stdout = stdout[:MAX_STDOUT_CHARS] + "\n... (đã cắt bớt đầu ra quá dài)"
        if len(stderr) > MAX_STDERR_CHARS:
            stderr = stderr[-MAX_STDERR_CHARS:]

        generated_files: list[dict[str, Any]] = []
        for out_path in sorted(output_dir.iterdir()):
            if len(generated_files) >= MAX_OUTPUT_FILES:
                break
            if not out_path.is_file():
                continue
            ext = out_path.suffix.lower()
            if ext not in ALLOWED_OUTPUT_EXTS:
                continue
            size = out_path.stat().st_size
            if size <= 0 or size > MAX_OUTPUT_FILE_BYTES:
                continue
            generated_files.append(
                {
                    "filename": out_path.name,
                    "fmt": ext.lstrip("."),
                    "data_b64": base64.b64encode(out_path.read_bytes()).decode("ascii"),
                }
            )

        duration_ms = int((time.monotonic() - t0) * 1000)
        ok = (exit_code == 0) and not timed_out
        res: dict[str, Any] = {
            "ok": ok,
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "static_check": static_check,
            "duration_ms": duration_ms,
        }
        if not ok:
            if stderr:
                res["error"] = stderr[-500:]
            elif stdout:
                # pytest reports assertion failures on stdout; include the failure summary so
                # distinct test failures are distinguishable from stalled identical loops.
                summary_lines = [ln.strip() for ln in stdout.splitlines() if ln.strip()][-4:]
                res["error"] = " | ".join(summary_lines)[:500]
            else:
                res["error"] = f"Chương trình thoát với mã lỗi {exit_code}."
        elif req.mode == "verify" and not static_check["ruff"] and not static_check["mypy"]:
            res["note"] = "Đã kiểm chứng thành công (ruff=0, mypy=0, chạy đạt). Không cần gọi run_code lại; hãy trình bày lời giải và mã đã kiểm chứng cho người dùng."
        if generated_files:
            res["generated_files"] = generated_files
        return res
