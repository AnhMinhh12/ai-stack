import io
import json
import unittest

from qwen_chat.office.handoff import register_handoff, resolve_handoff, clear_handoffs
from qwen_chat.reports import build_report_bytes, _normalize_charts
from qwen_chat.office.tables import chart_from_table_ref


class TableContract(unittest.TestCase):
    def setUp(self):
        self.table = dict(headers=["Tên", "Nhiệt độ", "SL A", "SL B"],
                          rows=[["Tổng công ty A", 21, 5, 6], ["B", 22, 4, "N/A"], ["C", 24, 0, 3]])

    def test_no_partial_multi_series(self):
        with self.assertRaisesRegex(ValueError, "Thiếu điểm"):
            chart_from_table_ref(dict(table_index=1, value_cols=[2,3]), [self.table])
        labels, values, _ = chart_from_table_ref(dict(table_index=1, value_cols=["SL A"]), [self.table])
        self.assertEqual(labels, ["Tổng công ty A", "B", "C"])
        self.assertEqual(values, [5,4,0])

    def test_ambiguous_data_rejected(self):
        for overrides in (dict(value_cols=["SL"]), dict(value_cols=[2,2]), dict(label_col="tê"),
                          dict(value_cols=[True]), dict(table_index=0), dict(labels=["X"], values=[0])):
            with self.subTest(overrides), self.assertRaises(ValueError):
                _normalize_charts([dict({"table_index":1, "value_cols":[2]}, **overrides)], [self.table])
        with self.assertRaises(ValueError):
            _normalize_charts([dict(labels=["A"], series=[dict(values=[1]), dict(values=[])])])

    def test_only_explicit_sum_and_no_guessed_charts(self):
        import openpyxl
        def book(table):
            raw = build_report_bytes(fmt="xlsx", tables=[table])[0]
            return openpyxl.load_workbook(io.BytesIO(raw))
        sheet = book(self.table).active
        self.assertFalse(sheet._charts)
        self.assertFalse(any(c.data_type == "f" for row in sheet for c in row))
        self.addCleanup(clear_handoffs)
        payload = json.dumps(dict(tables=[dict(self.table, sum_cols=["SL A"])]))
        info = register_handoff("u","c",payload.encode())
        table = resolve_handoff("u","c",info["data_ref"])["tables"][0]
        sheet = book(table).active
        self.assertEqual([c.value for row in sheet for c in row if c.data_type == "f"], ["=SUM(C6:C8)"])
        for spec in [0, "SL", "SL B", 8]:
            with self.assertRaises(ValueError):
                book(dict(self.table, sum_cols=[spec]))
        with self.assertRaises(ValueError):
            book(dict(headers=["STT","Tên","SL"], rows=[[1,"A",5],["","Tổng cộng",5]], sum_cols=["SL"]))

    def test_word_reflow_requires_verified_pages(self):
        from unittest.mock import patch
        from qwen_chat.office.pagination import fit_pages
        count = lambda pdf: int(pdf)
        with patch("qwen_chat.office.pagination.section_breaks",return_value=b"reflowed") as layout:
            self.assertEqual(fit_pages(b"original",b"4",5,count=count,render=lambda _: b"6"),
                             (b"original",b"4",4))
            self.assertLessEqual(layout.call_count, 3)
            self.assertEqual(fit_pages(b"original",b"4",5,count=count,render=lambda _: b"5"),
                             (b"reflowed",b"5",5))

    def test_followup_does_not_confuse_tool_availability_with_report_intent(self):
        from qwen_chat.followup import prepare_followup
        for ready, status, expected in [(False,"completed",768),(True,"failed",768),(True,"completed",128)]:
            body = dict(tools=[dict(function=dict(name="generate_report_file"))], thinking_token_budget=768)
            msgs = []
            result = prepare_followup(body, msgs, history=[], query="Hỏi đáp", files={}, artifacts={},
                                      statuses={"x":status}, has_images=False, has_attachments=False,
                                      has_citations=False, web_rounds=0, calls=[{"call_id":"x"}],data_ready=ready)
            self.assertIsNone(result)
            self.assertEqual(body["thinking_token_budget"],expected)
            self.assertFalse(msgs)

    def test_report_writer_receives_facts_instead_of_just_chart_titles(self):
        from qwen_chat.office.deck_parallel import _deck_context_brief
        chart = dict(title="Chi phí", labels=["T4","T5","T6"],values=[540,620,650])
        text = _deck_context_brief(dict(charts=[chart], tables=[dict(headers=["M"],rows=[[i] for i in range(12)])]))
        self.assertIn('"values":[540,620,650]', text)
        self.assertIn("tăng liên tục", text)
        self.assertIn("T4→T5: +80", text)
        self.assertIn("trích 8/12",text)
        rev_chart = dict(title="Biên LN", unit="%", labels=["T1","T2","T3","T4"], values=[10.0, 16.1, 14.8, 16.9])
        rev_text = _deck_context_brief(dict(charts=[rev_chart]))
        self.assertIn("có đảo chiều", rev_text)
        self.assertIn("T2→T3: -1.3", rev_text)
        self.assertIn("T3→T4: +2.1", rev_text)
        text = _deck_context_brief(dict(charts=[dict(chart, title="x"*6000)]))
        self.assertNotIn("540",text)
        self.assertIn("chưa có đủ dữ liệu",text)

    def test_deck_parallel_blocks_cjk_and_preserves_docx_paragraphs(self):
        import asyncio
        from qwen_chat.office.deck_parallel import _call_vllm_json_array, _clean_expanded_docx_section

        captured = []

        class FakeResp:
            def raise_for_status(self): pass
            def json(self):
                return {"choices": [{"message": {"content": json.dumps({
                    "sections": [{"heading": "A", "paragraphs": ["P1", "P2"], "bullets": ["B1", "B2"]}]
                })}}]}

        class FakeClient:
            async def post(self, url, json):
                captured.append(json)
                return FakeResp()

        res = asyncio.run(_call_vllm_json_array(FakeClient(), "Báo cáo sản xuất T1-T6", expected_count=1, max_paragraphs=3))
        self.assertEqual(len(res), 1)
        self.assertEqual(captured[0].get("vllm_xargs"), {"block_cjk": 1})
        schema = captured[0]["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"]["sections"]["items"]["properties"]["paragraphs"]["maxItems"], 3)

        long_para = ("Doanh thu tháng này tăng trưởng mạnh với 437 sản phẩm đạt chuẩn. " * 16).strip()
        cleaned = _clean_expanded_docx_section({"heading": "H", "paragraphs": [long_para], "bullets": ["B1"]}, {})
        self.assertTrue(cleaned["paragraphs"][0].endswith("."))
        self.assertLessEqual(len(cleaned["paragraphs"][0]), 900)

    def test_followup_adds_run_code_grounding_hint(self):
        from qwen_chat.followup import prepare_followup
        body = dict(tools=[dict(function=dict(name="run_code"))], thinking_token_budget=768)
        msgs = []
        result = prepare_followup(
            body, msgs, history=[], query="Tính năng suất", files={}, artifacts={},
            statuses={"c1": "completed"}, has_images=False, has_attachments=False,
            has_citations=False, web_rounds=0, calls=[{"call_id": "c1", "name": "run_code"}],
            data_ready=False,
        )
        self.assertIsNone(result)
        self.assertEqual(len(msgs), 1)
        self.assertIn("stdout của run_code", msgs[0]["content"])
