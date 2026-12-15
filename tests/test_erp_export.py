"""Check downloadable ERP files, including spreadsheet text safety."""

import importlib.util
import asyncio
from io import BytesIO
import json
from pathlib import Path
import shutil
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from erp_ai.agent import Limits
from erp_ai.agent_backend import ReportBackend
from erp_ai.agent_runtime import _attach_complete_excel
from erp_ai.export_files import blocks_from_rows, build_downloads, requested_formats
from erp_ai.rich_ui import render_erp_embed
from erp_ai.semantic_model import load_erp_config


BLOCKS = [{
    "type": "table", "title": "Nhập kho", "columns": [
        {"key": "so_ct", "label": "Số chứng từ"},
        {"key": "sl_nhap", "label": "Số lượng"},
    ],
    "rows": [{"so_ct": "=1+1", "sl_nhap": 2}],
    "total_rows": 9, "has_more": True,
}]


class ExportTests(unittest.TestCase):
    def test_report_excel_requires_named_grant_and_preserves_preview(self):
        root = Path(__file__).resolve().parents[1]
        config = load_erp_config(root)
        report_id = "warehouse_stock_by_location"
        tool = "query_warehouse_stock_by_location"
        grant = {"erp_user_id": 11, "reports": [report_id]}
        user = {"id": "named-user"}
        args = {"warehouse": "KHOTP00", "date_from": "2026-12-01", "date_to": "2026-12-07"}
        rows = [
            {"ma_vt": f"VT{i:05d}", "ma_vi_tri": "VT01", "dvt": "PCS", "ton_dau": 1,
             "sl_nhap": 2, "sl_xuat": 0, "ton_cuoi": 3, "total_lines": 9376}
            for i in range(9376)
        ]
        db = AsyncMock(side_effect=lambda sql, params, limits: rows[:limits.rows + 1])
        shared = ReportBackend(root, config, {"*": grant}, db)
        self.assertIsNone(shared.report_for_tool(tool, user))
        backend = ReportBackend(root, config, {"named-user": grant}, db)
        limits = Limits(**config["limits"])
        preview = asyncio.run(backend.execute(tool, args, user, limits))
        table = dict(BLOCKS[0], rows=preview["rows"], total_rows=9376,
                     source_ids=[source["id"] for source in preview["sources"]])
        result = {"status": "answered", "blocks": [table],
                  "verified_results": [{"tool": tool, "arguments": args, "result": preview}]}
        asyncio.run(_attach_complete_excel(result, "Xuất toàn bộ danh sách ra Excel", user, backend, limits))
        self.assertEqual(len(table["rows"]), 50)
        self.assertEqual(len(table["excel_rows"]), 9376)
        self.assertEqual(table["excel_rows"][:50], preview["rows"])
        self.assertEqual(db.await_args.args[1], ("KHOTP00", "2026-12-01", "2026-12-07", 11, "KHOTP00", "KHOTP00", 9377))

    @unittest.skipUnless(importlib.util.find_spec("openpyxl"), "Excel library unavailable")
    def test_full_excel_uses_explicit_grant_and_keeps_chat_preview(self):
        from openpyxl import load_workbook

        dataset = "warehouse_master"
        cfg = load_erp_config(Path(__file__).resolve().parents[1])
        contract = cfg["semantic_contracts"][dataset]
        rows = [{"warehouse": f"K{i:03d}", "warehouse_count": 1} for i in range(53)]
        table = dict(BLOCKS[0], rows=rows[:50], total_rows=53, source_ids=["records:1"], columns=[
            {"key": "warehouse", "label": "Kho"}, {"key": "warehouse_count", "label": "Số lượng"},
        ])
        preview = {"rows": rows[:50], "total_rows": 53, "has_more": True, "contract_id": dataset,
                   "contract_version": contract["version"], "sources": [{"id": "records:1"}]}
        plan = {"dataset": dataset, "dimensions": ["warehouse"], "metrics": ["warehouse_count"], "limit": 50,
                "order_by": [{"field": "warehouse", "direction": "asc"}]}
        result = {"status": "partial", "blocks": [table], "verified_results": [
            {"tool": "query_semantic_plan", "arguments": {"plan_json": plan}, "result": preview},
        ]}
        grant = {"erp_user_id": 42, "semantic_datasets": [dataset]}
        db = AsyncMock(return_value=[dict(row, __total_rows=53) for row in rows])
        backend = SimpleNamespace(config=cfg, grants={"*": grant}, grant=lambda _: grant, db=db)
        question = "Xuất toàn bộ danh sách kho ra Excel"
        asyncio.run(_attach_complete_excel(result, question, {"id": "u"}, backend, Limits()))
        db.assert_not_awaited()
        backend.grants = {"u": grant}
        asyncio.run(_attach_complete_excel(result, question, {"id": "u"}, backend, Limits()))
        db.assert_awaited_once()
        self.assertIn(42, db.await_args.args[1])
        self.assertEqual(len(table["rows"]), 50)
        downloads = build_downloads([table], ("xlsx",))
        sheet = load_workbook(BytesIO(downloads[0]["data"])).active
        self.assertEqual([sheet.cell(i, 1).value for i in range(2, 55)], [row["warehouse"] for row in rows])
        self.assertIn("File Excel có đủ 53 dòng", render_erp_embed(result, downloads))

    def test_large_excel_requires_explicit_request_and_contract_limit(self):
        dataset = "warehouse_empty_locations"
        cfg = load_erp_config(Path(__file__).resolve().parents[1])
        contract = cfg["semantic_contracts"][dataset]
        rows = [{"location": f"TEST-{i:04d}", "empty_location_count": 1} for i in range(300)]
        filters = [{"field": "warehouse", "op": "eq", "value": "TEST-KHO"}]
        plan = {"dataset": dataset, "dimensions": ["location"], "metrics": ["empty_location_count"],
                "filters": filters, "order_by": [{"field": "location", "direction": "asc"}], "limit": 50}
        table = dict(BLOCKS[0], rows=rows[:50], total_rows=len(rows), source_ids=["records:1"])
        preview = {"rows": rows[:50], "total_rows": len(rows), "applied_filters": filters, "contract_id": dataset,
                   "contract_version": contract["version"], "sources": [{"id": "records:1"}]}
        result = {"status": "partial", "blocks": [table], "verified_results": [
            {"tool": "query_semantic_plan", "arguments": {"plan_json": plan}, "result": preview},
        ]}
        grant = {"erp_user_id": 42, "semantic_datasets": [dataset]}
        db = AsyncMock(return_value=[dict(row, __total_rows=len(rows)) for row in rows])
        backend = SimpleNamespace(config=cfg, grants={"u": grant}, grant=lambda _: grant, db=db)
        question = "Liệt kê toàn bộ vị trí trống trong kho TEST-KHO"
        asyncio.run(_attach_complete_excel(result, question, {"id": "u"}, backend, Limits()))
        db.assert_not_awaited()
        asyncio.run(_attach_complete_excel(result, question + " và xuất Excel", {"id": "u"}, backend, Limits()))
        db.assert_awaited_once()
        self.assertEqual(table["excel_rows"], rows)
        self.assertEqual(table["rows"], rows[:50])

    def test_complete_list_exports_verified_rows_across_semantic_datasets(self):
        from openpyxl import load_workbook

        cfg = load_erp_config(Path(__file__).resolve().parents[1])
        cases = (
            ("sales_delivery_lines", "doc_no", "quantity", "Liệt kê các dòng phiếu xuất bán"),
            ("inventory_movements", "doc_type", "in_qty", "Tổng số lượng nhập kho theo loại chứng từ và đơn vị tính là bao nhiêu?"),
            ("mes_material_usage", "machine", "used_qty", "Tổng SL sử dụng NVL theo mã máy và đơn vị tính trong tháng 10/2026?"),
        )
        for dataset, dimension, metric, question in cases:
            with self.subTest(dataset=dataset):
                rows = [{dimension: f"TEST-{i:03d}", "unit": "PCS", metric: i} for i in range(53)]
                columns = [{"key": key, "label": key} for key in (dimension, "unit", metric)]
                table = dict(BLOCKS[0], rows=rows[:50], columns=columns, total_rows=53, source_ids=["records:1"])
                filters = [{"field": "day", "op": "gte", "value": "2026-10-01"},
                           {"field": "day", "op": "lte", "value": "2026-10-10"}]
                plan = {"dataset": dataset, "dimensions": [dimension, "unit"], "metrics": [metric], "filters": filters,
                        "limit": 50, "order_by": [{"field": dimension, "direction": "asc"}]}
                preview = {"rows": rows[:50], "total_rows": 53, "has_more": True, "contract_id": dataset,
                           "contract_version": cfg["semantic_contracts"][dataset]["version"],
                           "applied_filters": filters, "sources": [{"id": "records:1"}]}
                result = {"status": "partial", "blocks": [table], "verified_results": [
                    {"tool": "query_semantic_plan", "arguments": {"plan_json": plan}, "result": preview},
                ]}
                grant = {"erp_user_id": 42, "semantic_datasets": [dataset]}
                db = AsyncMock(return_value=[dict(row, __total_rows=53) for row in rows])
                backend = SimpleNamespace(config=cfg, grants={"u": grant}, grant=lambda _: grant, db=db)
                for limited in ("Top 5 kết quả cao nhất", "Liệt kê 5 dòng"):
                    asyncio.run(_attach_complete_excel(result, limited, {"id": "u"}, backend, Limits()))
                db.assert_not_awaited()
                asyncio.run(_attach_complete_excel(result, question, {"id": "u"}, backend, Limits()))
                db.assert_awaited_once()
                xlsx, = build_downloads(result["blocks"], ("xlsx",))
                with BytesIO(xlsx["data"]) as data:
                    workbook = load_workbook(data, read_only=True)
                    self.assertEqual(list(workbook.active.values)[1:-2], [(r[dimension], r["unit"], r[metric]) for r in rows])
                    workbook.close()
                self.assertEqual(table["rows"], rows[:50])
                self.assertEqual(result["status"], "partial")

    def test_forecast_and_delivery_charts_compare_each_metric_separately(self):
        blocks = blocks_from_rows({"rows": [
            {"chi_tieu": "FCST", "hien_tai": 821040, "ban_truoc": 827580},
            {"chi_tieu": "DO", "hien_tai": 120, "ban_truoc": 420},
        ]})
        charts = [block for block in blocks if block["type"] == "chart"]
        self.assertEqual(len(charts), 2)
        self.assertEqual([p["quantity"] for p in charts[0]["points"]], [827580, 821040])
        self.assertEqual([p["quantity"] for p in charts[1]["points"]], [420, 120])
        self.assertTrue(all(c["allowed_chart_types"] == ["bar", "line"] for c in charts))
        html = render_erp_embed({"blocks": blocks})
        self.assertEqual(html.count('data-chart-kind="line"'), 2)
        self.assertNotIn('data-chart-kind="pie"', html)
        compact = render_erp_embed({"blocks": blocks}, show_table=False)
        self.assertNotIn('<table>', compact)
        self.assertIn('So sánh FCST với bản trước', compact)

    def test_requested_formats(self):
        self.assertEqual(requested_formats("xem báo cáo"), ("xlsx", "docx", "pdf"))
        self.assertEqual(requested_formats("xuất Word và PDF"), ("xlsx", "docx", "pdf"))

    def test_blocks_from_verified_rows(self):
        blocks = blocks_from_rows({"rows": [{"ma_vt": "A", "sl": 2}], "truncated": True})
        self.assertTrue(blocks[0]["has_more"])
        self.assertEqual(blocks[0]["columns"][0]["key"], "ma_vt")
        self.assertEqual(blocks_from_rows({"rows": ["unstructured"]}), [])
        self.assertEqual(blocks_from_rows({"status": "invalid_result", "rows": [{"dvt": "PCS"}]}), [])

    def test_partial_table_is_explicitly_marked_in_ui(self):
        blocks = blocks_from_rows({"rows": [{"so_ct": "A"}], "total_rows": 5, "truncated": True})
        html = render_erp_embed({"blocks": blocks})
        self.assertIn('Chỉ hiển thị 1 dòng trên tổng 5 dòng', html)
        html_with_file = render_erp_embed({"blocks": blocks}, build_downloads(blocks, ("xlsx",)))
        self.assertIn('File tải xuống chứa các dòng đang hiển thị.', html_with_file)

    def test_blocks_from_rows_cleans_trailing_zeros(self):
        payload = {
            "status": "success",
            "summary": {
                "tong_so_luong": "229140.00000000000000000000",
                "tong_doanh_thu": "457656389.82400000000000000000",
            },
            "rows": [{
                "ma_vt": "QC7-5146-000",
                "so_luong": "229140.00000000000000000000",
                "doanh_thu": "175446405.12000000000000000000",
                "total": 1,
            }],
        }
        blocks = blocks_from_rows(payload)
        self.assertEqual(blocks[0]["text"], "Thống kê ERP — Tổng số lượng: 229140, Tổng doanh thu: 457656389.824")
        self.assertEqual(blocks[1]["rows"][0]["so_luong"], "229140")
        self.assertEqual(blocks[1]["rows"][0]["doanh_thu"], "175446405.12")
        self.assertNotIn("total", [c["key"] for c in blocks[1]["columns"]])

    def test_existing_erp_report_shows_summary_and_receipt_chart(self):
        payload = {
            "status": "success", "report": {"title": "Bảng kê phiếu nhập kho"},
            "summary": {"total_records": 3, "total_quantity": 9},
            "rows": [
                {"ngay_ct": "2026-10-20", "sl_nhap": 2, "dvt": "cái"},
                {"ngay_ct": "2026-10-21", "sl_nhap": 3, "dvt": "cái"},
            ], "total_rows": 3,
        }
        blocks = blocks_from_rows(payload)
        self.assertEqual([block["type"] for block in blocks], ["summary", "table", "chart"])
        self.assertIn("Tổng số lượng: 9", blocks[0]["text"])
        self.assertEqual(blocks[1]["title"], "Bảng kê phiếu nhập kho")
        self.assertEqual(blocks[2]["scope"], "2 dòng đang hiển thị")
        self.assertEqual(blocks[2]["points"][1]["quantity"], 3)
        html = render_erp_embed({"blocks": blocks})
        self.assertIn("Số lượng nhập theo ngày", html)
        self.assertIn("Tổng số lượng: 9", html)

    @unittest.skipUnless(importlib.util.find_spec("openpyxl") and importlib.util.find_spec("docx"), "Office libraries unavailable")
    def test_wide_office_layout(self):
        from docx import Document
        from docx.shared import Mm
        columns = [dict(key=str(i), label=f"Cột {i}") for i in range(12)]
        block = dict(type="table", columns=columns, rows=[{"0": "ABC-1234-123456"}])
        document = Document(BytesIO(build_downloads([block], ("docx",))[0]["data"]))
        self.assertAlmostEqual(document.sections[0].page_width.mm, Mm(420).mm, places=1)
        self.assertEqual(document.tables[0].cell(1, 0).text, "ABC-1234-123456")

    @unittest.skipUnless(importlib.util.find_spec("openpyxl") and importlib.util.find_spec("docx"), "Office libraries unavailable")
    def test_office_files_and_embed(self):
        from openpyxl import load_workbook
        from docx import Document

        downloads = build_downloads(BLOCKS, ("xlsx", "docx"))
        self.assertEqual([item["name"] for item in downloads], ["bao-cao-erp.xlsx", "bao-cao-erp.docx"])
        sheet = load_workbook(BytesIO(downloads[0]["data"])).active
        self.assertEqual(sheet["A2"].value, "=1+1")
        self.assertEqual(sheet["A2"].data_type, "s")
        self.assertIn("Chỉ xuất 1 dòng", sheet["A4"].value)
        document = Document(BytesIO(downloads[1]["data"]))
        self.assertEqual(document.tables[0].cell(1, 0).text, "=1+1")
        html = render_erp_embed({"blocks": BLOCKS}, downloads)
        self.assertIn("Tải XLSX", html)
        self.assertIn("Tải DOCX", html)
        self.assertIn("data-download-index", html)

    @unittest.skipUnless(importlib.util.find_spec("docx") and shutil.which("libreoffice"), "PDF converter unavailable")
    def test_pdf_file(self):
        downloads = build_downloads(BLOCKS, ("pdf",))
        self.assertEqual(downloads[0]["name"], "bao-cao-erp.pdf")
        self.assertTrue(downloads[0]["data"].startswith(b"%PDF-"))

    @unittest.skipUnless(importlib.util.find_spec("openpyxl") and importlib.util.find_spec("docx"), "Office libraries unavailable")
    def test_pipe_generates_downloads_and_embeds_for_verified_table(self):
        import asyncio
        import sys
        import types
        from unittest.mock import AsyncMock, patch

        if "fastapi" not in sys.modules:
            fastapi_mod = types.ModuleType("fastapi")
            responses_mod = types.ModuleType("fastapi.responses")
            responses_mod.HTMLResponse = object
            fastapi_mod.responses = responses_mod
            sys.modules["fastapi"] = fastapi_mod
            sys.modules["fastapi.responses"] = responses_mod

        source = Path(__file__).resolve().parents[1] / "functions" / "htmp_erp_agent_pipe.py"
        spec = importlib.util.spec_from_file_location("erp_pipe_export_test", source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        pipe = module.Pipe()
        emitted = []

        async def emitter(event):
            emitted.append(event)

        fake_result = {
            "status": "answered",
            "answer": "Có 1 dòng nhập kho.",
            "blocks": [
                {"type": "summary", "text": "Có 1 dòng nhập kho.", "source_ids": ["records:1"]},
                {"type": "table", "title": "Nhập kho", "columns": [
                    {"key": "so_ct", "label": "Số chứng từ", "type": "text"},
                    {"key": "sl_nhap", "label": "Số lượng", "type": "number"},
                ], "rows": [{"so_ct": "PN-1", "sl_nhap": 2}], "total_rows": 1, "has_more": False, "source_ids": ["records:1"]},
            ],
        }
        with patch.object(module, "answer", AsyncMock(return_value=fake_result)):
            reply = asyncio.run(pipe.pipe(
                {"messages": [{"role": "user", "content": "liệt kê nhập kho"}]},
                __user__={"id": "u1"},
                __event_emitter__=emitter,
            ))
        self.assertEqual(reply, "Có 1 dòng nhập kho.")
        embeds = [ev["data"]["embeds"][0] for ev in emitted if ev.get("type") == "embeds"]
        self.assertEqual(len(embeds), 1)
        self.assertIn("Tải XLSX", embeds[0])
        self.assertIn("PN-1", embeds[0])
        embed_idx = next(i for i, ev in enumerate(emitted) if ev.get("type") == "embeds")
        done_indices = [
            i for i, ev in enumerate(emitted)
            if ev.get("type") == "status" and ev.get("data", {}).get("done") is True
        ]
        self.assertEqual(len(done_indices), 1)
        self.assertGreater(done_indices[0], embed_idx)

    def test_pipe_reports_partial_file_export_failures_without_hiding_them(self):
        import sys
        import types
        from unittest.mock import patch
        from erp_ai import export_files

        if "fastapi" not in sys.modules:
            fastapi_mod = types.ModuleType("fastapi")
            responses_mod = types.ModuleType("fastapi.responses")
            responses_mod.HTMLResponse = object
            fastapi_mod.responses = responses_mod
            sys.modules["fastapi"] = fastapi_mod
            sys.modules["fastapi.responses"] = responses_mod

        source = Path(__file__).resolve().parents[1] / "functions" / "htmp_erp_agent_pipe.py"
        spec = importlib.util.spec_from_file_location("erp_pipe_export_fail_test", source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        pipe = module.Pipe()
        emitted = []

        async def emitter(event):
            emitted.append(event)

        fake_result = {
            "status": "answered",
            "answer": "Có 1 dòng nhập kho.",
            "blocks": [
                {"type": "summary", "text": "Có 1 dòng nhập kho.", "source_ids": ["records:1"]},
                {"type": "table", "title": "Nhập kho", "columns": [
                    {"key": "so_ct", "label": "Số chứng từ", "type": "text"},
                    {"key": "sl_nhap", "label": "Số lượng", "type": "number"},
                ], "rows": [{"so_ct": "PN-1", "sl_nhap": 2}], "total_rows": 1, "has_more": False, "source_ids": ["records:1"]},
            ],
        }
        with patch.object(module, "answer", AsyncMock(return_value=fake_result)), \
             patch.object(export_files, "_pdf", side_effect=RuntimeError("libreoffice crashed")):
            asyncio.run(pipe.pipe(
                {"messages": [{"role": "user", "content": "liệt kê nhập kho"}]},
                __user__={"id": "u1"},
                __event_emitter__=emitter,
            ))
        self.assertEqual(fake_result["export_delivery"]["failed"], ["pdf"])
        self.assertIn("bao-cao-erp.xlsx", fake_result["export_delivery"]["created"])
        self.assertTrue(any(
            b.get("type") == "warning" and "PDF" in b.get("text", "")
            for b in fake_result["blocks"]
        ))
        done_status = [
            ev["data"]["description"] for ev in emitted
            if ev.get("type") == "status" and ev.get("data", {}).get("done") is True
        ]
        self.assertEqual(len(done_status), 1)
        self.assertIn("PDF", done_status[0])

    def test_vietnamese_date_format_and_natural_single_row_summary(self):
        from decimal import Decimal
        from openpyxl import load_workbook
        from erp_ai.presentation import receipt_blocks

        cfg = {
            "semantic_contracts": {
                "mes_production_output": {
                    "title": "Sản lượng sản xuất MES theo máy, ca, lệnh SX (mes_oi_confirm)",
                    "metrics": {"complete_qty": {"unit_dimension": "unit"}},
                },
                "sales_prices_current": {
                    "title": "Danh mục bảng giá bán tổng hợp",
                    "metrics": {"unit_price_orig": {"unit_dimension": "currency"}},
                },
            }
        }
        mes_item = {
            "tool": "query_semantic_plan",
            "arguments": {
                "dataset": "mes_production_output",
                "dimensions": ["unit"],
                "metrics": ["complete_qty"],
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-11-01"},
                    {"field": "day", "op": "lte", "value": "2026-11-30"},
                    {"field": "material", "op": "eq", "value": "RC6-3027-000"},
                ],
            },
            "result": {
                "status": "complete",
                "contract_id": "mes_production_output",
                "applied_filters": [
                    {"field": "day", "op": "gte", "value": "2026-11-01"},
                    {"field": "day", "op": "lte", "value": "2026-11-30"},
                    {"field": "material", "op": "eq", "value": "RC6-3027-000"},
                ],
                "rows": [{"unit": "PCS", "complete_qty": 19046}],
                "total_rows": 1,
                "has_more": False,
                "sources": [{"id": "records:mes"}],
            },
        }
        blocks = receipt_blocks("mã RC6-3027-000 tháng 11/2026", [mes_item], "answered", config=cfg)
        summary = blocks[0]["text"]
        self.assertNotIn("mes_oi_confirm", summary)
        self.assertIn("tháng 11/2026", summary)
        self.assertIn("19,046 PCS", summary)
        self.assertNotIn("2026-11-01", summary)

        price_item = {
            "tool": "query_semantic_plan",
            "arguments": {
                "dataset": "sales_prices_current",
                "dimensions": ["material", "currency", "valid_from", "valid_to"],
                "metrics": ["unit_price_orig"],
                "filters": [
                    {"field": "material", "op": "eq", "value": "RC6-3027-000"},
                    {"field": "valid_to", "op": "gte", "value": "2026-12-15"},
                ],
            },
            "result": {
                "status": "complete",
                "contract_id": "sales_prices_current",
                "applied_filters": [
                    {"field": "material", "op": "eq", "value": "RC6-3027-000"},
                    {"field": "valid_to", "op": "gte", "value": "2026-12-15"},
                ],
                "rows": [{
                    "material": "RC6-3027-000",
                    "currency": "USD",
                    "valid_from": "2026-10-24",
                    "valid_to": "2026-12-31",
                    "unit_price_orig": Decimal("0.21023"),
                }],
                "total_rows": 1,
                "has_more": False,
                "sources": [{"id": "records:price"}],
            },
        }
        pblocks = receipt_blocks("giá còn hiệu lực", [price_item], "answered", config=cfg)
        psummary = pblocks[0]["text"]
        self.assertIn("Hiệu lực đến từ 15/12/2026", psummary)
        self.assertIn("24/10/2026", psummary)
        self.assertIn("31/12/2026", psummary)
        self.assertIn("0.21023 USD", psummary)

        # Embed without duplicate summary omits intro and <p class="summary">, and renders DD/MM/YYYY in table cells.
        html = render_erp_embed({"blocks": pblocks}, include_summary=False)
        self.assertNotIn("Dưới đây là kết quả tra cứu ERP", html)
        self.assertNotIn('<p class="summary">', html)
        self.assertIn("24/10/2026", html)
        self.assertIn("31/12/2026", html)
        self.assertNotIn("2026-10-24", html)

        # XLSX export also formats ISO dates as DD/MM/YYYY.
        xlsx_bytes = build_downloads(pblocks, ("xlsx",))[0]["data"]
        wb = load_workbook(BytesIO(xlsx_bytes))
        ws = wb.active
        row_vals = [cell.value for cell in ws[2]]
        self.assertIn("24/10/2026", row_vals)
        self.assertIn("31/12/2026", row_vals)


if __name__ == "__main__":
    unittest.main()
