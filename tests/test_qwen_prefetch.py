import asyncio
import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from requests.exceptions import ReadTimeout

from qwen_chat.context import compact_web_messages
from qwen_chat.web import fetch_readable_page, run_qwen_chat_tools, QWEN_MODEL_ID


class PrefetchTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_is_terminal_but_non_timeout_can_fall_back(self):
        modules = {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get=AsyncMock(return_value=0))),
            "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=None, get_ssrf_safe_requests_session=None),
        }
        with patch.dict(sys.modules, modules):
            for exc in (TimeoutError(), ReadTimeout(), ValueError()):
                with patch("asyncio.to_thread", side_effect=exc):
                    result = await fetch_readable_page("https://example.org/slow")
                    if isinstance(exc, ValueError):
                        self.assertIsNone(result)
                    else:
                        self.assertIn("error", json.loads(result))

    async def test_rss_stream_timeout_is_terminal(self):
        from qwen_chat.news import News
        from urllib3.exceptions import ReadTimeoutError
        news = News()
        url = "https://example.org/stream"
        news.links[url] = "2026-12-17"
        wrapped = ConnectionError()
        wrapped.__context__ = ReadTimeoutError(None, url, "timed out")
        config = SimpleNamespace(Config=SimpleNamespace(get=AsyncMock(return_value=0)))
        with patch.dict(sys.modules, {"open_webui.models.config": config}), patch(
            "asyncio.to_thread", side_effect=wrapped
        ):
            self.assertIn("error", json.loads(await news.fetch(url)))

    async def test_skip_only_slow_optional_read(self):
        tools = {"fetch_url": {"type": "builtin", "tool_id": "builtin:fetch_url"}}
        calls = [{"id": n, "function": {"name": "fetch_url", "arguments": json.dumps({"url": str(n)})}}
                 for n in range(3)]
        cancelled = asyncio.Event()

        async def execute(call):
            if call["id"] == 2 and block:
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            return (call["id"], body)

        with patch.dict("os.environ", QWEN_EARLY_PREFETCH="1"):
            body = "Python documentation " * 60
            block = True
            result = await asyncio.wait_for(run_qwen_chat_tools(
                QWEN_MODEL_ID, calls, tools, execute, prefetch_query="Python documentation"), 2)
            self.assertTrue(cancelled.is_set())
            self.assertEqual(result[2][0], {"url": "2"})
            self.assertIn("error", json.loads(result[2][1]))
            for query, body in [("", body), ("Python documentation", "unrelated " * 120),
                                ("Python documentation", "Published (RSS, UTC+7): " + body)]:
                with self.assertRaises(TimeoutError):
                    await asyncio.wait_for(run_qwen_chat_tools(
                        QWEN_MODEL_ID, calls, tools, execute, prefetch_query=query), 0.6)
            block = False
            result = await run_qwen_chat_tools(QWEN_MODEL_ID, calls, tools, execute,
                                               prefetch_query="Python documentation")
            self.assertEqual([r[0] for r in result], [0, 1, 2])

    def test_duplicate_snippet_keeps_link_and_evidence(self):
        url = "https://example.org/a"
        msgs = [{"role": "assistant", "tool_calls": [
            {"id": "s", "function": {"name": "search_web"}},
            {"id": "f", "function": {"name": "fetch_url", "arguments": json.dumps({"url": url})}}]},
            {"role": "tool", "tool_call_id": "s", "content": json.dumps([{"link": url, "snippet": "abc"}])},
            {"role": "tool", "tool_call_id": "f", "content": "abc def"}]
        compact_web_messages(msgs, source_ids={url: 4})
        self.assertEqual(json.loads(msgs[1]["content"]), [{"link": url, "source_id": 4}])
        self.assertEqual(msgs[2]["content"], "source_id=4\nabc def")

    async def test_prefetch_timeout_drops_slow_straggler_without_blocking_fast_page(self):
        tools = {"fetch_url": {"type": "builtin", "tool_id": "builtin:fetch_url", "direct": False}}
        calls = [
            {"id": "c1", "function": {"name": "fetch_url", "arguments": json.dumps({"url": "https://fast.example/a"})}},
            {"id": "c2", "function": {"name": "fetch_url", "arguments": json.dumps({"url": "https://slow.example/b"})}},
        ]

        async def execute(call):
            url = json.loads(call["function"]["arguments"])["url"]
            if "slow" in url:
                await asyncio.sleep(5)
            return ({"url": url}, f"ok:{url}", tools["fetch_url"], "builtin", False)

        results = await asyncio.wait_for(
            run_qwen_chat_tools(QWEN_MODEL_ID, calls, tools, execute, prefetch_timeout=0.15),
            timeout=1.0,
        )
        self.assertEqual(results[0][1], "ok:https://fast.example/a")
        self.assertIn("timed out", results[1][1])


class FocusTests(unittest.TestCase):
    def test_compact_relevant_neighbours_without_losing_tail(self):
        from qwen_chat.context import select_relevant_excerpt
        filler = 'Background material that is unrelated to this specific lookup.\n' * 400
        body = 'Site | Docs\n' + filler + 'Release Alpha Beta version announcement.\nApplies from 2026.\n' + filler + 'Final qualification.'
        result = select_relevant_excerpt(body, 22000, 'Alpha Beta')
        for expected in ('Alpha Beta', 'Applies from 2026.', 'Final qualification.'):
            self.assertIn(expected, result)
        self.assertLess(len(result), 5000)
        self.assertGreater(len(select_relevant_excerpt(body, 22000, 'unavailable')), 20000)
        table_body = '| Col A | Col B |\n| --- | --- |\n' + filler + 'Release Alpha Beta.\n' + filler
        self.assertGreater(len(select_relevant_excerpt(table_body, 22000, 'Alpha Beta')), 10000)

    def test_output_tools_scoped_and_followup(self):
        from qwen_chat.tool_selection import offer_output_tools
        messages = [{"role": "user", "content": "Giải thích cấu tạo CPU"}]
        self.assertFalse(offer_output_tools(messages))
        self.assertTrue(offer_output_tools(messages, has_files=True))
        for text in ("Cho tôi biểu đồ", "Xuất Excel", "Create a chart", "Báo cáo PDF"):
            self.assertTrue(offer_output_tools([{"role": "user", "content": text},
                                                {"role": "assistant", "content": "Dùng dữ liệu nào?"},
                                                {"role": "user", "content": "Tháng trước"}]))
