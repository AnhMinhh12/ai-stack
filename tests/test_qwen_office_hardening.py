"""Regression tests for Office data_ref handoff, fast-path summary, chart/budget/constraint hardening, and LO concurrency."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from qwen_chat.answer_constraints import constraints, has_format_constraint
from qwen_chat.budget import apply_output_tool_thinking_budget
from qwen_chat.office.artifacts import (
    collect,
    render_office_fast_summary,
    should_use_office_fast_summary,
)
from qwen_chat.office.concurrency import (
    get_libreoffice_thread_semaphore,
    libreoffice_concurrency,
)
from qwen_chat.office.handoff import (
    clear_handoffs,
    is_handoff_filename,
    register_handoff,
    resolve_handoff,
)
from qwen_chat.reports import _chart_from_table_ref


class TestOfficeHandoff(unittest.TestCase):
    def setUp(self):
        clear_handoffs()

    def tearDown(self):
        clear_handoffs()

    def test_register_and_resolve_scoped(self):
        payload = {
            "tables": [
                {
                    "title": "Doanh thu theo xưởng",
                    "headers": ["Xưởng", "Doanh thu", "Ghi chú"],
                    "rows": [
                        ["Xưởng A", 1250000, "=CMD|' /C calc'!A0"],
                        ["Xưởng B", 980000, "Ổn định"],
                    ],
                }
            ],
            "kpis": [{"label": "Tổng doanh thu", "value": "2,23 triệu", "delta": "+8.5%"}],
        }
        info = register_handoff("u1", "c1", json.dumps(payload).encode("utf-8"), filename="report_data.json")
        self.assertIsNotNone(info)
        self.assertEqual(info["data_ref"], "rc_1")
        self.assertEqual(info["kpi_count"], 1)
        self.assertEqual(info["tables"][0]["table_index"], 1)
        self.assertEqual(info["tables"][0]["row_count"], 2)

        # Strict user/chat scoping
        self.assertIsNone(resolve_handoff("u2", "c1", "rc_1"))
        self.assertIsNone(resolve_handoff("u1", "c2", "rc_1"))

        resolved = resolve_handoff("u1", "c1", "rc_1")
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved["tables"][0]["rows"][0][1], 1250000)
        # Formula injection prefix neutralized
        self.assertTrue(str(resolved["tables"][0]["rows"][0][2]).startswith("'="))

    def test_handoff_filename_detection(self):
        self.assertTrue(is_handoff_filename("report_data.json"))
        self.assertTrue(is_handoff_filename("handoff_q4.json"))
        self.assertFalse(is_handoff_filename("export_customers.json"))


class TestOfficeFastSummary(unittest.TestCase):
    def test_collect_and_render_fast_summary(self):
        files: dict[str, str] = {}
        meta: dict[str, dict] = {}
        url = "/api/v1/files/12345678-1234-1234-1234-123456789abc/content"
        collect(
            files,
            "generate_report_file",
            {
                "ok": True,
                "filename": "dashboard-q4.xlsx",
                "format": "xlsx",
                "download_url": url,
                "version": 2,
                "metric_checks": 6,
                "file_only": True,
                "visual_review": {"ok": True},
            },
            meta=meta,
        )
        self.assertIn(url, files)
        self.assertIn(url, meta)
        self.assertTrue(should_use_office_fast_summary(meta))
        self.assertFalse(
            should_use_office_fast_summary(meta, has_web_citations=True)
        )
        self.assertFalse(
            should_use_office_fast_summary(meta, has_format_constraint=True)
        )
        self.assertFalse(
            should_use_office_fast_summary({url: dict(meta[url], file_only=False)})
        )
        self.assertFalse(should_use_office_fast_summary({url: dict(meta[url], warning="Thiếu trang")}))
        self.assertFalse(should_use_office_fast_summary({url: {}}))
        summary = render_office_fast_summary(meta)
        self.assertIn("dashboard-q4.xlsx", summary)
        self.assertIn("v2", summary)
        self.assertIn("6 chỉ số", summary)


class TestChartTableRefHardening(unittest.TestCase):
    def test_stt_column_total_row_filtered(self):
        tables = [
            {
                "headers": ["STT", "Bộ phận", "Sản lượng"],
                "rows": [
                    [1, "Ép nhựa", 1200],
                    [2, "Lắp ráp", 1500],
                    ["", "Tổng cộng", 2700],
                    ["-", "Total", 2700],
                ],
            }
        ]
        labels, values, series = _chart_from_table_ref(
            {"table_index": 1, "label_col": "Bộ phận", "value_cols": ["Sản lượng"]},
            tables,
        )
        self.assertEqual(labels, ["Ép nhựa", "Lắp ráp"])
        self.assertEqual(values, [1200.0, 1500.0])
        self.assertIsNone(series)

    def test_missing_cells_skipped_instead_of_fake_zero(self):
        tables = [
            {
                "headers": ["Tháng", "OEE (%)"],
                "rows": [
                    ["T1", "82.5%"],
                    ["T2", "N/A"],
                    ["T3", "-"],
                    ["T4", "85.0%"],
                ],
            }
        ]
        labels, values, _ = _chart_from_table_ref(
            {"table_index": 1, "chart_type": "line"},
            tables,
        )
        self.assertEqual(labels, ["T1", "T4"])
        self.assertEqual(values, [82.5, 85.0])

    def test_explicit_columns_avoid_mixing_pct_and_counts(self):
        tables = [
            {
                "headers": ["Xưởng", "Sản lượng", "Tỷ lệ NG"],
                "rows": [
                    ["X1", 50000, "1.5%"],
                    ["X2", 42000, "2.1%"],
                ],
            }
        ]
        with self.assertRaisesRegex(ValueError, "value_cols"):
            _chart_from_table_ref({"table_index": 1, "chart_type": "bar"}, tables)
        with self.assertRaisesRegex(ValueError, "tách"):
            _chart_from_table_ref({"table_index": 1, "value_cols": [1, 2]}, tables)
        labels, values, series = _chart_from_table_ref({"table_index": 1, "value_cols": [1]}, tables)
        self.assertEqual(labels, ["X1", "X2"])
        self.assertEqual(values, [50000.0, 42000.0])
        self.assertIsNone(series)

        # Combo chart keeps both series
        labels_c, values_c, series_c = _chart_from_table_ref({"table_index": 1, "chart_type": "combo", "value_cols": [1, 2]}, tables)
        self.assertEqual(labels_c, ["X1", "X2"])
        self.assertIsNone(values_c)
        self.assertEqual(len(series_c), 2)


class TestBudgetAndConstraintHardening(unittest.TestCase):
    def test_output_budget_not_lowered_when_tool_failed(self):
        body = {
            "tools": [{"type": "function", "function": {"name": "generate_report_file"}}],
            "thinking_token_budget": 768,
        }
        changed = apply_output_tool_thinking_budget(body, after_tool_round=True, last_round_ok=False)
        self.assertFalse(changed)
        self.assertEqual(body["thinking_token_budget"], 768)

        changed_ok = apply_output_tool_thinking_budget(body, after_tool_round=True, last_round_ok=True)
        self.assertTrue(changed_ok)
        self.assertEqual(body["thinking_token_budget"], 128)

    def test_sticky_constraint_reset(self):
        msgs = [
            {"role": "user", "content": "Từ giờ mọi câu trả lời kết thúc bằng câu đúng 10 chữ."},
            {"role": "assistant", "content": "Đã rõ."},
            {"role": "user", "content": "Phân tích tồn kho tháng 12."},
        ]
        self.assertTrue(has_format_constraint("Phân tích tồn kho tháng 12.", messages=msgs))
        c1 = constraints("Phân tích tồn kho tháng 12.", messages=msgs)
        self.assertIn("10 từ", c1.hint)

        msgs_reset = [
            *msgs,
            {"role": "assistant", "content": "..."},
            {"role": "user", "content": "Thôi bỏ quy tắc 10 chữ đi, viết bình thường về kế hoạch Q1."},
        ]
        self.assertFalse(
            has_format_constraint("Thôi bỏ quy tắc 10 chữ đi, viết bình thường về kế hoạch Q1.", messages=msgs_reset)
        )
        c2 = constraints("Thôi bỏ quy tắc 10 chữ đi, viết bình thường về kế hoạch Q1.", messages=msgs_reset)
        self.assertNotIn("10 từ", c2.hint)


class TestLibreOfficeConcurrency(unittest.TestCase):
    def test_libreoffice_semaphore_bounds(self):
        with patch.dict(os.environ, {"QWEN_LO_CONCURRENCY": "2"}):
            self.assertEqual(libreoffice_concurrency(), 2)
            s1 = get_libreoffice_thread_semaphore()
            s2 = get_libreoffice_thread_semaphore()
            self.assertIs(s1, s2)
        with patch.dict(os.environ, {"QWEN_LO_CONCURRENCY": "99"}):
            self.assertEqual(libreoffice_concurrency(), 4)


class TestColloquialSingleSlideDeck(unittest.TestCase):
    def test_single_slide_never_hard_gates_and_tool_spec_exposes_targets(self):
        from qwen_chat.reports import GENERATE_REPORT_TOOL_SPEC
        from qwen_chat.office import (
            deck_layout_hint,
            requested_doc_page_count,
            requested_slide_count,
        )

        props = GENERATE_REPORT_TOOL_SPEC["parameters"]["properties"]
        self.assertIn("target_slides", props)
        self.assertIn("target_pages", props)

        msgs = [{"role": "user", "content": "tạo cho t 1 slide pp về tình hình kinh tế thế giới gần đây, trang trí đầy đủ"}]
        self.assertIsNone(requested_slide_count(msgs))
        self.assertIsNone(requested_slide_count([{"role": "user", "content": "Tạo chỉ 1 slide tóm tắt dự án"}]))
        self.assertIsNone(requested_doc_page_count([{"role": "user", "content": "Tạo báo cáo Word 1 trang"}]))
        self.assertEqual(deck_layout_hint(1), "")

        # Multi-slide / multi-page targets still work as soft fallback
        self.assertEqual(requested_slide_count([{"role": "user", "content": "Tạo PowerPoint 15 slide báo cáo quý 4"}]), 15)
        self.assertEqual(requested_doc_page_count([{"role": "user", "content": "Tạo báo cáo Word 5 trang"}]), 5)


if __name__ == "__main__":
    unittest.main()
