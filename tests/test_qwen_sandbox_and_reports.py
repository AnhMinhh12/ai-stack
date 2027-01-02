"""Unit tests for Qwen isolated Python sandbox, report generator, and chart renderer."""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qwen_chat.reports import build_chart_png_bytes, build_report_bytes
from qwen_chat.sandbox import run_sandbox_analysis, validate_sandbox_code


class TestQwenSandbox(unittest.TestCase):
    def test_validate_sandbox_code_blocks_unsafe_constructs(self):
        self.assertIsNotNone(validate_sandbox_code("import os\nprint(os.listdir('.'))"))
        self.assertIsNotNone(validate_sandbox_code("import subprocess"))
        self.assertIsNotNone(validate_sandbox_code("from pathlib import Path"))
        self.assertIsNotNone(validate_sandbox_code("open('/etc/passwd').read()"))
        self.assertIsNotNone(validate_sandbox_code("x = ().__class__.__bases__"))
        self.assertIsNotNone(validate_sandbox_code("df.to_csv('/tmp/x.csv')"))

    def test_validate_sandbox_code_allows_safe_data_analysis(self):
        safe = (
            "import math\n"
            "df = read_excel(0)\n"
            "print(df.groupby('nhom')['so_luong'].sum())\n"
        )
        self.assertIsNone(validate_sandbox_code(safe))

    def test_run_sandbox_analysis_on_csv_and_enforces_allowed_root(self):
        if not importlib.util.find_spec("pandas"):
            self.skipTest("pandas not installed in host Python")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "don-hang.csv"
            csv_path.write_text("ma_sp,nhom,so_luong\nA01,Nhua,10\nA02,Nhua,15\nB01,Khuon,5\n", encoding="utf-8")

            # 1. Inspect mode (empty code)
            res_inspect = run_sandbox_analysis(
                [{"name": "don-hang.csv", "path": str(csv_path)}],
                code="",
                allowed_root=root,
            )
            self.assertTrue(res_inspect["ok"], res_inspect)
            info = json.loads(res_inspect["stdout"])
            self.assertEqual(info[0]["rows"], 3)
            self.assertEqual(info[0]["columns"], ["ma_sp", "nhom", "so_luong"])

            # 2. Groupby calculation
            res_calc = run_sandbox_analysis(
                [{"name": "don-hang.csv", "path": str(csv_path)}],
                code="df = read_csv(0)\nprint(df.groupby('nhom')['so_luong'].sum().to_dict())",
                allowed_root=root,
            )
            self.assertTrue(res_calc["ok"], res_calc)
            self.assertIn("'Nhua': 25", res_calc["stdout"])
            self.assertIn("'Khuon': 5", res_calc["stdout"])

            # 3. Path outside allowed_root is rejected
            with tempfile.TemporaryDirectory() as other:
                outside = Path(other) / "secret.csv"
                outside.write_text("a\n1\n", encoding="utf-8")
                res_bad = run_sandbox_analysis(
                    [{"name": "secret.csv", "path": str(outside)}],
                    code="",
                    allowed_root=root,
                )
                self.assertFalse(res_bad["ok"])

    def test_sandbox_rollback_flag(self):
        with patch.dict(os.environ, {"QWEN_SANDBOX_ENABLED": "0"}):
            res = run_sandbox_analysis([{"name": "a.csv", "path": "/tmp/a.csv"}], code="")
            self.assertFalse(res["ok"])


class TestQwenReportsAndCharts(unittest.TestCase):
    def test_build_csv_report(self):
        data, fname, fmt = build_report_bytes(
            filename="tong-hop.csv",
            title="Báo cáo kiểm tra",
            tables=[{"title": "Bảng 1", "headers": ["Mã", "Số lượng"], "rows": [["VT01", 12], ["VT02", 8]]}],
        )
        self.assertEqual(fmt, "csv")
        self.assertEqual(fname, "tong-hop.csv")
        text = data.decode("utf-8-sig")
        self.assertIn("Số lượng", text)
        self.assertIn("VT01,12", text)

    def test_build_xlsx_docx_pdf_pptx_when_libs_available(self):
        sample_kwargs = dict(
            title="Báo cáo sản lượng tháng 12/2026",
            summary="Tổng sản lượng đạt 1.250 sản phẩm.",
            sections=[{"heading": "Nhận xét", "paragraphs": ["Tiến độ ổn định."], "bullets": ["Tỷ lệ OK đạt 98,5%"]}],
            tables=[{"title": "Theo máy", "headers": ["Máy", "Sản lượng", "NG"], "rows": [["M01", 700, 10], ["M02", 550, 9]]}],
        )
        if importlib.util.find_spec("openpyxl"):
            data, fname, fmt = build_report_bytes(filename="bao-cao.xlsx", **sample_kwargs)
            self.assertEqual(fmt, "xlsx")
            self.assertTrue(data.startswith(b"PK"))
            self.assertTrue(fname.endswith(".xlsx"))
        if importlib.util.find_spec("docx"):
            data, fname, fmt = build_report_bytes(filename="bao-cao.docx", **sample_kwargs)
            self.assertEqual(fmt, "docx")
            self.assertTrue(data.startswith(b"PK"))
        if importlib.util.find_spec("fpdf"):
            data, fname, fmt = build_report_bytes(filename="bao-cao.pdf", **sample_kwargs)
            self.assertEqual(fmt, "pdf")
            self.assertTrue(data.startswith(b"%PDF"))
        if importlib.util.find_spec("pptx"):
            data, fname, fmt = build_report_bytes(filename="bao-cao.pptx", **sample_kwargs)
            self.assertEqual(fmt, "pptx")
            self.assertTrue(data.startswith(b"PK"))

    def test_build_chart_png_all_types(self):
        if not importlib.util.find_spec("PIL"):
            self.skipTest("Pillow not installed in host Python")
        for ctype in ("bar", "barh", "line", "pie"):
            png = build_chart_png_bytes(
                chart_type=ctype,
                title=f"Biểu đồ sản lượng ({ctype})",
                labels=["Máy 01", "Máy 02", "Máy 03"],
                values=[120, 95, 140],
                unit="PCS",
            )
            self.assertTrue(png.startswith(b"\x89PNG"), f"Invalid PNG for {ctype}")
            self.assertGreater(len(png), 2000)

    def test_format_aliases_normalize_to_modern_office_formats(self):
        from qwen_chat.reports import _normalize_format

        self.assertEqual(_normalize_format("ppt", None), "pptx")
        self.assertEqual(_normalize_format("powerpoint", None), "pptx")
        self.assertEqual(_normalize_format(None, "bao-cao.ppt"), "pptx")
        self.assertEqual(_normalize_format("doc", None), "docx")
        self.assertEqual(_normalize_format("xls", None), "xlsx")

    def test_build_chart_png_multiseries_and_donut(self):
        if not importlib.util.find_spec("PIL") and not importlib.util.find_spec("matplotlib"):
            self.skipTest("Neither Pillow nor Matplotlib installed in host Python")
        png_donut = build_chart_png_bytes(
            chart_type="donut",
            title="Cơ cấu sản lượng",
            labels=["Nhựa", "Khuôn", "Lắp ráp"],
            values=[550, 300, 150],
            unit="PCS",
        )
        self.assertTrue(png_donut.startswith(b"\x89PNG"))
        for ctype in ("grouped_bar", "stacked_bar", "combo", "line"):
            png = build_chart_png_bytes(
                chart_type=ctype,
                title=f"So sánh kế hoạch vs thực tế ({ctype})",
                labels=["T10", "T11", "T12"],
                series=[
                    {"name": "Kế hoạch", "values": [1000, 1100, 1200]},
                    {"name": "Thực tế", "values": [950, 1180, 1250]},
                ],
                unit="PCS",
            )
            self.assertTrue(png.startswith(b"\x89PNG"))
            self.assertGreater(len(png), 2000)

    def test_build_reports_with_kpis_charts_and_excel_sum_formula(self):
        kwargs = dict(
            title="Báo cáo điều hành tháng 12/2026",
            subtitle="Phòng Sản xuất HTMP",
            summary="Sản lượng vượt kế hoạch 4,2% nhờ tối ưu chu kỳ ép.",
            kpis=[
                {"label": "Tổng sản lượng", "value": "1.250 PCS", "delta": "+4,2%"},
                {"label": "Tỷ lệ OK", "value": "98,5%", "delta": "+0,8%"},
            ],
            sections=[{"heading": "Điểm nổi bật", "paragraphs": ["Duy trì ổn định 3 ca."], "bullets": ["Giảm phế phẩm 0,8%"]}],
            tables=[{"title": "Sản lượng theo máy", "sum_cols": ["Sản lượng","NG"], "headers": ["Máy", "Sản lượng", "NG"], "rows": [["M01", 700, 10], ["M02", 550, 9]]}],
            charts=[{"chart_type": "bar", "title": "Sản lượng theo máy", "labels": ["M01", "M02"], "values": [700, 550], "unit": "PCS"}],
        )
        if importlib.util.find_spec("openpyxl"):
            import io
            import openpyxl

            data, _, fmt = build_report_bytes(filename="kpi-report.xlsx", **kwargs)
            self.assertEqual(fmt, "xlsx")
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
            self.assertIn("Bieu_do", wb.sheetnames)
            tbl_ws = wb["Sản lượng theo máy"]
            formulas = [
                cell.value
                for row in tbl_ws.iter_rows()
                for cell in row
                if isinstance(cell.value, str) and cell.value.startswith("=SUM(")
            ]
            self.assertGreaterEqual(len(formulas), 1)
        if importlib.util.find_spec("docx"):
            data, _, _ = build_report_bytes(filename="kpi-report.docx", **kwargs)
            self.assertTrue(data.startswith(b"PK"))
        if importlib.util.find_spec("pptx"):
            data, _, _ = build_report_bytes(filename="kpi-report.pptx", **kwargs)
            self.assertTrue(data.startswith(b"PK"))
        if importlib.util.find_spec("fpdf"):
            data, _, _ = build_report_bytes(filename="kpi-report.pdf", **kwargs)
            self.assertTrue(data.startswith(b"%PDF"))

    def test_sandbox_save_chart_and_csv_outputs(self):
        if not importlib.util.find_spec("pandas") or not importlib.util.find_spec("matplotlib"):
            self.skipTest("pandas/matplotlib not installed in host Python")
        code = (
            "df = pd.DataFrame({'may': ['M01', 'M02'], 'sl': [700, 550]})\n"
            "save_csv(df, 'tong-hop.csv')\n"
            "fig, ax = plt.subplots(figsize=(6, 4))\n"
            "ax.bar(df['may'], df['sl'])\n"
            "ax.set_title('San luong')\n"
            "save_chart('san-luong.png', fig)\n"
            "print('DONE')\n"
        )
        res = run_sandbox_analysis([], code=code, allow_empty_files=True)
        self.assertTrue(res["ok"], res)
        names = [f["filename"] for f in res.get("generated_files") or []]
        self.assertIn("tong-hop.csv", names)
        self.assertIn("san-luong.png", names)


if __name__ == "__main__":
    unittest.main()
