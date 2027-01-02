import unittest

from qwen_chat.budget import (
    ContextTooLong,
    ToolGuard,
    apply_default_thinking_budget,
    compact_sources,
    estimate_payload_tokens,
    fit_payload,
    stop_tools,
)
from qwen_chat.tool_selection import select_qwen_builtin_tools
from qwen_chat.office import office_hint

PROMPT = "em phân tích và đề xuất, viết giúp anh chương trình này, chương trình python, lưu dữ liệu ở sqlite"


class Routing(unittest.TestCase):
    def test_image_code(self):
        tools = dict.fromkeys(["search_web", "fetch_url", "execute_code", "query_chat_files", "get_current_timestamp"])
        for q in [PROMPT, "Viết code Python theo ảnh đính kèm", "dịch sang tiếng Anh"]:
            for content in [q, [{"type": "text", "text": q}, {"type": "image_url"}]]:
                self.assertFalse(office_hint([{"role": "user", "content": content}]))
            selected = select_qwen_builtin_tools(
                tools, query=q, has_files=True, has_data_files=False, features={"web_search": True}
            )
            # Image-only attachments must not enable file/code builtins or clock tool,
            # while web tools remain available for the model to decide natively.
            self.assertNotIn("execute_code", selected)
            self.assertNotIn("query_chat_files", selected)
            self.assertNotIn("get_current_timestamp", selected)
            self.assertIn("search_web", selected)

    def test_external_and_output(self):
        for q in ["Viết code theo tài liệu API mới nhất", "phân tích ảnh và tìm giá", "Tin hôm nay", "Qwen"]:
            self.assertIn("search_web", select_qwen_builtin_tools({"search_web": {}}, query=q))
        self.assertTrue(office_hint([{"role": "user", "content": "lưu thành file Excel"}]))
        self.assertTrue(office_hint([{"role": "user", "content": "tạo giúp tôi file Word hợp đồng mẫu"}]))
        for non_output in [
            "Một máy sản xuất 5 sản phẩm trong 5 phút. 100 máy sản xuất 100 sản phẩm trong bao lâu?",
            "Kiểm tra tồn kho, ghi thời điểm truy xuất và tách nhận định",
            "Dựa vào báo cáo sản xuất chưa được cung cấp, hãy cho biết lợi nhuận tháng trước",
        ]:
            self.assertFalse(office_hint([{"role": "user", "content": non_output}]), non_output)
        from qwen_chat.office import requested_doc_page_count
        self.assertEqual(requested_doc_page_count([{"role": "user", "content": "Tạo báo cáo Word 5 trang"}]), 5)
        self.assertIsNone(requested_doc_page_count([{"role": "user", "content": "Tạo báo cáo Word khoảng 5 trang"}]))

    def test_loop(self):
        for i, web, repeat, reason in [
            (3, 2, False, None),
            (6, 1, False, "rounds"),
            (3, 3, False, "web"),
            (2, 0, True, "repeat"),
        ]:
            body = {"tools": [1], "tool_choice": "auto"}
            self.assertEqual(stop_tools(body, i, 6, web, repeat), reason)
            self.assertEqual(bool(body), not reason)

    def test_repeated(self):
        g = ToolGuard()
        self.assertFalse(g.duplicate("execute_code", {"a": 1, "b": 2}))
        self.assertTrue(g.duplicate("execute_code", {"b": 2, "a": 1}))

        # Same error twice on execute_code/run_code triggers stop.
        g = ToolGuard()
        g.observe("execute_code", {"error": "blocked"})
        self.assertFalse(g.repeated)
        g.observe("execute_code", '{"error":"blocked"}')
        self.assertTrue(g.repeated)

        # Two different URLs timing out on fetch_url must NOT kill the whole turn;
        # a 3rd failure stops it.
        g_fetch = ToolGuard()
        g_fetch.observe("fetch_url", {"error": "timeout"}, {"url": "https://a.example"})
        g_fetch.observe("fetch_url", {"error": "timeout"}, {"url": "https://b.example"})
        self.assertFalse(g_fetch.repeated)
        g_fetch.observe("fetch_url", {"error": "timeout"}, {"url": "https://c.example"})
        self.assertTrue(g_fetch.repeated)

    def test_rag(self):
        sources = [
            {"source": {"name": "a.STEP"}, "document": ["#123= " * 50000]},
            {"source": {"name": "b.PDF"}, "document": ["abc " * 53000]},
            {"source": {"name": "temp.xlsx"}, "document": ["PK\x03\x04\x14\x00\x06\x00corrupted\ufffd\ufffd\ufffd"]},
        ]
        short = compact_sources(sources, "abc")
        self.assertNotIn("#123", short[0]["document"][0])
        self.assertIn("inspect_step", short[0]["document"][0])
        self.assertLess(len(short[1]["document"][0]), 12500)
        self.assertIn("Chat tạm", short[2]["document"][0])
        self.assertNotIn("PK\x03\x04", short[2]["document"][0])
        self.assertGreater(len(sources[0]["document"][0]), 25000)


async def measure(body):
    return sum(len(m["content"]) for m in body["messages"]) + (100 if body.get("tools") else 0)


class Context(unittest.IsolatedAsyncioTestCase):
    async def test_boundary(self):
        body = {"messages": [{"role": "user", "content": "a" * 23900}], "tools": [1], "tool_choice": "auto"}
        self.assertEqual(await fit_payload(body, measure), (23900, True))
        self.assertNotIn("tool_choice", body)
        self.assertLessEqual(body["max_tokens"] + 23900, 32768)

    async def test_fast_threshold_skips_remote_measure(self):
        calls = 0

        async def counting_measure(body):
            nonlocal calls
            calls += 1
            return await measure(body)

        body = {"messages": [{"role": "user", "content": "Xin chào Qwen"}]}
        count, stopped = await fit_payload(body, counting_measure, fast_threshold=14000)
        self.assertFalse(stopped)
        self.assertEqual(calls, 0)
        self.assertEqual(count, estimate_payload_tokens(body))

    async def test_tokenize_fallback_instead_of_503(self):
        async def broken_measure(_body):
            raise RuntimeError("vllm busy")

        body = {"messages": [{"role": "user", "content": "Viết hàm tính tổng"}]}
        count, stopped = await fit_payload(body, broken_measure)
        self.assertFalse(stopped)
        self.assertGreater(count, 0)
        self.assertGreaterEqual(body["max_tokens"], 1024)

    async def test_fifo_history_compaction_preserves_recent_turns(self):
        body = {
            "messages": [
                {"role": "system", "content": "rules"},
                {"role": "user", "content": "turn1 " * 4000},
                {"role": "assistant", "content": "ans1 " * 1000},
                {"role": "user", "content": "turn2 keep me"},
                {"role": "assistant", "content": "ans2 keep me"},
                {"role": "user", "content": "turn3 latest"},
            ]
        }
        await fit_payload(body, measure)
        contents = [m["content"] for m in body["messages"]]
        # Only turn 1 was dropped; turn 2 and turn 3 remain intact!
        self.assertEqual(contents[0], "rules")
        self.assertIn("turn2 keep me", contents)
        self.assertIn("turn3 latest", contents)
        self.assertFalse(any(c.startswith("turn1 ") for c in contents))

    async def test_history_and_tool(self):
        body = {
            "messages": [
                {"role": "system", "content": "rules"},
                {"role": "user", "content": "a" * 40000},
                {"role": "user", "content": "latest"},
                {"role": "assistant", "content": ""},
                {"role": "tool", "content": "data " * 10000},
            ],
            "max_tokens": 100,
        }
        await fit_payload(body, measure)
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user", "assistant", "tool"])
        self.assertEqual(body["max_tokens"], 100)

    async def test_unsplittable(self):
        with self.assertRaises(ContextTooLong):
            await fit_payload({"messages": [{"role": "user", "content": "a" * 53606}]}, measure)

    async def test_tool_chain_and_synthetic_user(self):
        messages = [
            {"role": "user", "content": "question"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "x"}]},
            {"role": "tool", "content": "x " * 26000, "tool_call_id": "x"},
            {"role": "user", "content": "Trả lời trực tiếp"},
        ]
        body = {"messages": messages, "tools": [1]}
        count, stopped = await fit_payload(body, measure)
        self.assertTrue(stopped)
        self.assertLess(count, 32768)
        self.assertEqual(body["messages"][0]["content"], "question")
        self.assertEqual(len(messages[2]["content"]), 52000)

    async def test_many_rag_chunks(self):
        sources = [{"document": ["z" * 2000] * 1000, "metadata": [{"page": i} for i in range(1000)]}]
        short = compact_sources(sources, "abc")[0]
        self.assertEqual(len(short["metadata"]), len(short["document"]))
        self.assertEqual(len(short["document"]), 24)
        self.assertEqual(short["metadata"][-1]["page"], 23)

    async def test_thinking_budget_respects_openai_reasoning_effort(self):
        b_default = {"messages": [{"role": "user", "content": "hi"}]}
        apply_default_thinking_budget(b_default)
        self.assertEqual(b_default["thinking_token_budget"], 768)

        b_none = {"messages": [{"role": "user", "content": "hi"}], "reasoning_effort": "minimal"}
        apply_default_thinking_budget(b_none)
        self.assertNotIn("thinking_token_budget", b_none)
        self.assertEqual(b_none["chat_template_kwargs"]["reasoning_effort"], "none")

        b_high = {"messages": [{"role": "user", "content": "hi"}], "reasoning_effort": "high"}
        apply_default_thinking_budget(b_high)
        self.assertNotIn("thinking_token_budget", b_high)
        self.assertEqual(b_high["chat_template_kwargs"]["reasoning_effort"], "high")

    async def test_max_output_tokens_cap_and_code_round_limit(self):
        body = {"messages": [{"role": "user", "content": "hi"}]}
        await fit_payload(body, measure)
        self.assertEqual(body["max_tokens"], 8192)

        g = ToolGuard()
        g.observe("run_code", {"ok": True, "outputs": [{"filename": "deck.pptx"}]})
        self.assertTrue(g.repeated)

        g2 = ToolGuard()
        g2.observe("run_code", {"ok": True})
        g2.observe("run_code", {"ok": True})
        self.assertFalse(g2.repeated)
        g2.observe("run_code", {"ok": True})
        self.assertTrue(g2.repeated)

class DeckProgressTests(unittest.TestCase):
    def test_intermediate_images_do_not_finish_deck(self):
        guard = ToolGuard()
        for filename in ("chart.png", "slides.pptx"):
            guard.observe("run_code", {"ok":True, "outputs":[{"filename":filename}]})
            self.assertEqual(guard.repeated, filename.endswith("pptx"))

    def test_requested_total_and_real_slide_parts(self):
        from io import BytesIO
        from zipfile import ZipFile
        from qwen_chat.reports import verified_slide_count
        from qwen_chat.office import requested_slide_count, deck_layout_hint
        def ask(*queries):
            return requested_slide_count([dict(role="user", content=q) for q in queries])
        self.assertIsNone(ask("tạo 15 slide", "sinh động hơn", "làm đi"))
        self.assertEqual(ask("tạo 15 slide", "rút xuống 8 slides"), 8)
        self.assertIsNone(ask("tạo 10–15 slide"))
        self.assertIsNone(ask("tạo 15 slide", "xuất Excel"))
        self.assertIn("10 phần tử sections", deck_layout_hint(15))
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            for n in range(1, 23):
                archive.writestr(f"ppt/slides/slide{n}.xml", "")
            archive.writestr("ppt/slides/_rels/slide1.xml.rels", "")
        self.assertEqual(verified_slide_count(stream.getvalue()), 22)
        with self.assertRaisesRegex(ValueError, "giảm 7"):
            verified_slide_count(stream.getvalue(), 15)

    def test_chart_and_text_share_one_page_only_when_needed(self):
        import importlib.util
        if not importlib.util.find_spec("pptx"):
            self.skipTest("requires python-pptx")
        from qwen_chat.reports import build_report_bytes, verified_slide_count
        kwargs = dict(fmt="pptx", sections=[{"heading":"Dự báo", "bullets":["Theo tháng"]}],
                      charts=[{"title":"Sản lượng", "labels":["T1","T2"], "values":[10,20], "after_section":1}])
        for target in (2, 3):
            data, _, _ = build_report_bytes(expected_slides=target, **kwargs)
            self.assertEqual(verified_slide_count(data), target)
