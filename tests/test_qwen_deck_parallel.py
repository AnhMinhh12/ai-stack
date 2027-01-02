import json
import os
import unittest
from unittest.mock import patch

from qwen_chat.office.deck_parallel import (
    estimate_pptx_slides,
    needs_parallel_expand,
    prepare_pptx_plan,
)
from qwen_chat.office import deck_layout_hint
from qwen_chat.tool_selection import select_qwen_builtin_tools


class _FakeResponse:
    def __init__(self, content: str):
        self._content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


class _FakeClient:
    def __init__(self, handler):
        self._handler = handler
        self.calls = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, json=None):
        self.calls += 1
        prompt = json["messages"][-1]["content"]
        return _FakeResponse(self._handler(prompt, self.calls))


class DeckParallelTests(unittest.IsolatedAsyncioTestCase):
    def _outline_plan(self, n_sections: int = 10):
        return {
            "fmt": "pptx",
            "theme": "executive",
            "title": "Báo cáo ngành Cà phê Specialty 2026",
            "subtitle": "Dữ liệu minh họa",
            "summary": "Thị trường tăng trưởng mạnh.",
            "kpis": [{"label": "Quy mô", "value": "1.2 tỷ USD", "delta": "+18%"}],
            "sections": [
                {"heading": f"Mục {i}", "paragraphs": [], "bullets": [f"Ý chính {i}"]}
                for i in range(1, n_sections)
            ]
            + [{"heading": "Khuyến nghị hành động", "paragraphs": [], "bullets": ["Hành động trọng tâm"]}],
            "charts": [
                {"title": "Doanh thu", "chart_type": "bar", "labels": ["A", "B"], "values": [10, 20], "after_section": 2},
                {"title": "Tăng trưởng", "chart_type": "line", "labels": ["A", "B"], "values": [15, 25], "after_section": n_sections},
            ],
            "tables": [],
        }

    def test_estimate_and_needs_expand(self):
        plan = self._outline_plan(10)
        self.assertEqual(estimate_pptx_slides(plan), 14)
        self.assertTrue(needs_parallel_expand(plan))

        detailed = self._outline_plan(10)
        for sec in detailed["sections"]:
            sec["paragraphs"] = ["Đoạn phân tích chi tiết khá dài để mô phỏng slide đã viết đầy đủ nội dung ngay từ đầu."]
            sec["bullets"] = [
                "Gạch đầu dòng thứ nhất nêu rõ số liệu và tác động vận hành.",
                "Gạch đầu dòng thứ hai nêu rõ nguyên nhân và hướng xử lý.",
                "Gạch đầu dòng thứ ba nêu mốc triển khai cụ thể.",
            ]
        self.assertFalse(needs_parallel_expand(detailed))

    async def test_parallel_expand_and_fill_missing_slides(self):
        plan = self._outline_plan(7)
        self.assertEqual(estimate_pptx_slides(plan), 11)

        def fake_handler(prompt, _call_no):
            if "thiếu đúng 3 slide" in prompt:
                return json.dumps(
                    [
                        {
                            "heading": f"Mục bổ sung {i}",
                            "paragraphs": [f"Nhận định bổ sung {i}"],
                            "bullets": [f"Ý A{i}", f"Ý B{i}", f"Ý C{i}"],
                        }
                        for i in range(1, 4)
                    ],
                    ensure_ascii=False,
                )
            start = prompt.find("Danh sách cần mở rộng:\n") + len("Danh sách cần mở rộng:\n")
            end = prompt.find("\nTrả về JSON array")
            items = json.loads(prompt[start:end])
            return json.dumps(
                [
                    {
                        "heading": item["heading"],
                        "paragraphs": [f"Nhận định mở rộng cho {item['heading']}"],
                        "bullets": ["Ý chi tiết 1", "Ý chi tiết 2", "Ý chi tiết 3"],
                    }
                    for item in items
                ],
                ensure_ascii=False,
            )

        client = _FakeClient(fake_handler)
        updated, stats = await prepare_pptx_plan(
            plan,
            expected_slides=14,
            client_factory=lambda: client,
        )
        self.assertTrue(stats["expanded"])
        self.assertEqual(stats["auto_filled"], 3)
        self.assertGreaterEqual(stats["batches"], 2)
        self.assertEqual(estimate_pptx_slides(updated), 14)
        self.assertEqual(len(updated["sections"]), 10)
        # Closing slide stays last, and chart after_section=7 shifted to 10.
        self.assertEqual(updated["sections"][-1]["heading"], "Khuyến nghị hành động")
        self.assertEqual(updated["charts"][1]["after_section"], 10)
        self.assertEqual(len(updated["sections"][0]["bullets"]), 3)

    async def test_rollback_flag_and_no_api_key_noop(self):
        plan = self._outline_plan(8)
        with patch.dict(os.environ, {"QWEN_DECK_PARALLEL": "0"}, clear=False):
            self.assertFalse(needs_parallel_expand(plan))
            updated, stats = await prepare_pptx_plan(plan, expected_slides=15)
            self.assertFalse(stats["expanded"])
            self.assertEqual(stats["auto_filled"], 0)
            self.assertEqual(len(updated["sections"]), 8)

        with patch.dict(os.environ, {"QWEN_DECK_PARALLEL": "1", "VLLM_API_KEY": ""}, clear=False):
            updated, stats = await prepare_pptx_plan(plan, expected_slides=15)
            self.assertFalse(stats["expanded"])
            self.assertEqual(stats["auto_filled"], 0)

    def test_prunes_openwebui_0143_builtins_and_long_deck_hint(self):
        tools_0143 = {
            name: {"tool_id": f"builtin:{name}"}
            for name in (
                "search_web",
                "fetch_url",
                "manage_note",
                "manage_calendar_event",
                "list_calendars",
                "manage_canvas",
                "search_canvases",
                "manage_artifact",
                "search_artifacts",
                "render_visualization",
                "manage_task",
                "search_tasks",
                "write_todos",
                "manage_automation",
                "manage_tool",
                "manage_model",
                "kb_exec",
                "display_file",
                "run_program",
                "search_users",
                "send_message",
                "read_skill_file",
                "grep_skill_files",
                "create_skill",
                "generate_video",
                "play_animation",
            )
        }
        selected = select_qwen_builtin_tools(
            tools_0143,
            query="tạo báo cáo 15 slide, nội dung chủ đề ngẫu nhiên, trình bày đẹp",
            features={"web_search": True},
        )
        self.assertEqual(set(selected.keys()), {"search_web", "fetch_url"})

        with_canvas = select_qwen_builtin_tools(tools_0143, query="mở canvas để chỉnh sơ đồ")
        self.assertIn("manage_canvas", with_canvas)
        self.assertNotIn("manage_tool", with_canvas)

        hint_15 = deck_layout_hint(15)
        self.assertIn("mở rộng chi tiết song song", hint_15)
        self.assertNotIn("mở rộng chi tiết song song", deck_layout_hint(5))

    def test_insert_before_closing_cluster_and_renumbers_consistently(self):
        from qwen_chat.office.deck_parallel import _insert_reconciled_sections

        plan = {
            "sections": [
                {"heading": "1. Bức tranh tổng thể", "paragraphs": ["a"], "bullets": []},
                {"heading": "2. Kỳ họp Quốc hội", "paragraphs": ["b"], "bullets": []},
                {"heading": "3. Kết quả chất vấn", "paragraphs": ["c"], "bullets": []},
                {"heading": "4. Hàm ý và kiến nghị hành động", "paragraphs": [], "bullets": ["x"]},
                {"heading": "Nguồn tham khảo", "paragraphs": ["src"], "bullets": []},
            ],
            "charts": [],
        }
        _insert_reconciled_sections(
            plan,
            [
                {"heading": "An ninh mạng", "paragraphs": ["p1"], "bullets": ["b1", "b2"]},
                {"heading": "Hợp tác lập pháp", "paragraphs": ["p2"], "bullets": ["b3", "b4"]},
            ],
        )
        headings = [s["heading"] for s in plan["sections"]]
        self.assertEqual(
            headings,
            [
                "1. Bức tranh tổng thể",
                "2. Kỳ họp Quốc hội",
                "3. Kết quả chất vấn",
                "4. An ninh mạng",
                "5. Hợp tác lập pháp",
                "6. Hàm ý và kiến nghị hành động",
                "Nguồn tham khảo",
            ],
        )

    def test_stop_tools_preserves_output_tools_after_web_fetch_403s(self):
        from qwen_chat.budget import ToolGuard, stop_tools

        guard = ToolGuard()
        for i in range(3):
            guard.observe("fetch_url", {"error": "Page returned HTTP 403."}, {"url": f"https://example.com/{i}"})
        self.assertTrue(guard.repeated)
        self.assertFalse(guard.output_failed)

        body = {
            "tools": [
                {"type": "function", "function": {"name": "search_web"}},
                {"type": "function", "function": {"name": "fetch_url"}},
                {"type": "function", "function": {"name": "generate_report_file"}},
            ]
        }
        reason = stop_tools(body, 1, 5, 1, guard.repeated, preserve_output_tools=True)
        self.assertEqual(reason, "repeat_web_only")
        self.assertEqual([t["function"]["name"] for t in body["tools"]], ["generate_report_file"])

        # Output tool failure still stops all tools.
        guard.observe("generate_report_file", {"error": "bad"}, {})
        guard.observe("generate_report_file", {"error": "bad"}, {})
        self.assertTrue(guard.output_failed)
        body2 = {"tools": [{"type": "function", "function": {"name": "generate_report_file"}}]}
        reason2 = stop_tools(body2, 2, 5, 1, guard.repeated, preserve_output_tools=not guard.output_failed)
        self.assertEqual(reason2, "repeat")
        self.assertNotIn("tools", body2)

    def test_extract_evidence_brief_skips_errors_and_keeps_grounded_snippets(self):
        from qwen_chat.office.deck_parallel import extract_evidence_brief

        msgs = [
            {"role": "tool", "content": '{"error": "Page returned HTTP 403."}'},
            {"role": "tool", "content": "Thông cáo số 24, Kỳ họp thứ Hai, Quốc hội khóa XVI diễn ra ngày 30/12/2026 tại Hà Nội."},
        ]
        brief = extract_evidence_brief(msgs)
        self.assertIn("Quốc hội khóa XVI", brief)
        self.assertNotIn("HTTP 403", brief)

    def test_apply_output_tool_thinking_budget_caps_after_tool_round(self):
        from qwen_chat.budget import apply_output_tool_thinking_budget

        body = {
            "tools": [{"type": "function", "function": {"name": "generate_report_file"}}],
            "thinking_token_budget": 768,
        }
        self.assertFalse(apply_output_tool_thinking_budget(body, after_tool_round=False))
        self.assertEqual(body["thinking_token_budget"], 768)

        with patch.dict(os.environ, {"QWEN_OUTPUT_TOOL_THINKING_BUDGET": "128"}):
            self.assertTrue(apply_output_tool_thinking_budget(body, after_tool_round=True))
            self.assertEqual(body["thinking_token_budget"], 128)

        body_zero = {"tools": [{"type": "function", "function": {"name": "generate_report_file"}}]}
        with patch.dict(os.environ, {"QWEN_OUTPUT_TOOL_THINKING_BUDGET": "0"}):
            self.assertTrue(apply_output_tool_thinking_budget(body_zero, after_tool_round=True))
            self.assertEqual(body_zero["chat_template_kwargs"]["reasoning_effort"], "none")
            self.assertNotIn("thinking_token_budget", body_zero)

    def test_doc_layout_hint_uses_compact_outline_for_long_word_reports(self):
        from qwen_chat.office import doc_layout_hint

        with patch.dict(os.environ, {"QWEN_DECK_PARALLEL": "1"}):
            hint_long = doc_layout_hint(5)
            self.assertIn("dàn ý gọn", hint_long)
            self.assertIn("paragraphs=[]", hint_long)
            hint_short = doc_layout_hint(3)
            self.assertNotIn("dàn ý gọn", hint_short)

        with patch.dict(os.environ, {"QWEN_DECK_PARALLEL": "0"}):
            hint_disabled = doc_layout_hint(5)
            self.assertNotIn("dàn ý gọn", hint_disabled)

    async def test_shared_office_vllm_semaphore_reused_across_calls(self):
        from qwen_chat.office.concurrency import get_office_vllm_semaphore

        with patch.dict(os.environ, {"QWEN_OFFICE_BG_CONCURRENCY": "3"}):
            s1 = get_office_vllm_semaphore()
            s2 = get_office_vllm_semaphore()
            self.assertIs(s1, s2)
            self.assertEqual(s1._value, 3)

    def test_chart_table_index_binding_skips_total_row(self):
        from qwen_chat.reports import _normalize_charts, _normalize_tables

        tables = _normalize_tables([
            {
                "title": "Doanh thu theo quý",
                "headers": ["Quý", "Kế hoạch", "Thực tế"],
                "rows": [
                    ["Q1", "100", "110"],
                    ["Q2", "120", "130"],
                    ["Tổng cộng", "220", "240"],
                ],
            }
        ])
        charts = _normalize_charts(
            [
                {
                    "title": "So sánh kế hoạch và thực tế",
                    "chart_type": "grouped_bar",
                    "table_index": 1,
                    "label_col": "Quý",
                    "value_cols": ["Kế hoạch", "Thực tế"],
                }
            ],
            tables=tables,
        )
        self.assertEqual(len(charts), 1)
        self.assertEqual(charts[0]["labels"], ["Q1", "Q2"])
        self.assertEqual(charts[0]["series"][0]["name"], "Kế hoạch")
        self.assertEqual(charts[0]["series"][0]["values"], [100, 120])
        self.assertEqual(charts[0]["series"][1]["values"], [110, 130])


if __name__ == "__main__":
    unittest.main()
