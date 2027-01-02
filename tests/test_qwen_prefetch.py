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
    async def test_rejected_or_timed_out_pages_are_terminal(self):
        modules = {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get=AsyncMock(return_value=0))),
            "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=None, get_ssrf_safe_requests_session=None),
        }
        with patch.dict(sys.modules, modules):
            for exc in (TimeoutError(), ReadTimeout(), ValueError(), UnicodeError(), RuntimeError()):
                with patch("asyncio.to_thread", side_effect=exc):
                    result = await fetch_readable_page("https://example.org/slow")
                    if isinstance(exc, RuntimeError):
                        self.assertIsNone(result)
                    else:
                        self.assertIn("error", json.loads(result))

    async def test_fetch_readable_page_does_not_retry_http_errors_or_short_html_but_falls_back_on_pdf(self):
        from unittest.mock import MagicMock
        from requests.exceptions import ConnectionError as RequestsConnectionError
        from qwen_chat.cache import ARTICLE_CACHE

        ARTICLE_CACHE.clear()
        session = MagicMock()
        session.__enter__.return_value = session
        resp = session.get.return_value.__enter__.return_value
        modules = {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get=AsyncMock(return_value=0))),
            "open_webui.retrieval.web.utils": SimpleNamespace(
                validate_url=MagicMock(),
                get_ssrf_safe_requests_session=MagicMock(return_value=session),
            ),
        }
        with patch.dict(sys.modules, modules):
            resp.status_code = 403
            resp.headers = {"content-type": "text/html"}
            out = await fetch_readable_page("https://example.org/403")
            self.assertIn("HTTP 403", json.loads(out)["error"])
            self.assertIsNone(ARTICLE_CACHE.get("readable:https://example.org/403"))

            resp.status_code = 200
            resp.headers = {"content-type": "text/html"}
            resp.iter_content.return_value = [b"<html><body>Enable JS</body></html>"]
            with patch("qwen_chat.web.html_to_readable_text", return_value="Enable JS"):
                out = await fetch_readable_page("https://example.org/short")
            self.assertIn("no readable text", json.loads(out)["error"])

            resp.status_code = 200
            resp.headers = {"content-type": "application/pdf"}
            self.assertIsNone(await fetch_readable_page("https://example.org/doc.pdf"))

            session.get.side_effect = RequestsConnectionError("reset")
            out = await fetch_readable_page("https://example.org/down")
            self.assertIn("error", json.loads(out))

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
        from qwen_chat.turn import prepare_turn
        for text in ("Cho tôi biểu đồ", "Xuất Excel", "Create a chart", "Báo cáo PDF", "Đóng gói để gửi sếp"):
            messages = [{"role": "user", "content": text},
                        {"role": "assistant", "content": "Dùng dữ liệu nào?"},
                        {"role": "user", "content": "Tháng trước"}]
            turn = prepare_turn({"messages": messages}, {}, {}, user_id="u", features={},
                                has_knowledge=False, is_note_chat=False, event_emitter=None)
            self.assertIn("generate_report_file", turn.tools)
            self.assertIn("create_chart_image", turn.tools)
            self.assertNotIn("edit_office_file", turn.tools)
            self.assertNotIn("search_web", turn.tools)

    def test_plan_web_reads_skips_social_login_walls_and_google_redirects(self):
        from qwen_chat.web import plan_web_reads, _is_google_redirect_url

        fb_url = "https://www.facebook.com/example/posts/123"
        goto_url = "https://www.google.com/goto?url=CAESwAEBxCJF"
        gov_url = "https://melinh.hanoi.gov.vn/tin-tuc/sap-nhap-truong-hoc.htm"
        news_url = "https://dantri.com.vn/giao-duc/truong-tieu-hoc-me-linh.htm"
        self.assertTrue(_is_google_redirect_url(goto_url))
        self.assertFalse(_is_google_redirect_url(gov_url))

        rows = [
            {"title": "Trường Tiểu học Mê Linh sáp nhập", "link": fb_url, "snippet": "Trường Tiểu học Mê Linh điểm trường"},
            {"title": "Trường Tiểu học Mê Linh", "link": goto_url, "snippet": "Trường Tiểu học Mê Linh"},
            {"title": "Xã Mê Linh sắp xếp trường học", "link": gov_url, "snippet": "Trường Tiểu học Mê Linh"},
            {"title": "Trường Tiểu học Mê Linh sáp nhập từ 3 trường", "link": news_url, "snippet": "Tráng Việt"},
        ]
        tools = {
            "search_web": {
                "type": "builtin",
                "tool_id": "builtin:search_web",
                "direct": False,
                "validated_links": {r["link"] for r in rows},
            },
            "fetch_url": {"type": "builtin", "tool_id": "builtin:fetch_url", "direct": False},
        }
        calls = [{"id": "s1", "function": {"name": "search_web", "arguments": '{"query":"Trường Tiểu học Mê Linh"}'}}]
        results = [(None, json.dumps(rows, ensure_ascii=False))]
        ids = iter(range(1, 10))
        reads = plan_web_reads(
            calls,
            results,
            tools,
            approval_mode="full",
            make_id=lambda p: f"{p}_{next(ids)}",
            query="Trường Tiểu học Mê Linh điểm trường",
        )
        urls = [json.loads(r["function"]["arguments"])["url"] for r in reads]
        self.assertEqual(urls, [gov_url, news_url])

    def test_html_to_readable_text_strips_site_header_when_no_article_tag(self):
        import importlib.util
        if importlib.util.find_spec("bs4") is None:
            self.skipTest("bs4 not installed on host")
        from qwen_chat.web import html_to_readable_text

        gov_html = """
        <html><body>
          <header><div class="menu">Trang chủ Giới thiệu Thời tiết 63 tỉnh thành</div></header>
          <div class="content"><h1>Xã Mê Linh công bố quyết định</h1><p>Nội dung chính bài viết về trường học.</p></div>
        </body></html>
        """
        text = html_to_readable_text(gov_html)
        self.assertNotIn("Thời tiết 63 tỉnh thành", text)
        self.assertIn("Nội dung chính bài viết về trường học.", text)

        article_html = """
        <html><body>
          <header><div>Site Top Nav</div></header>
          <article>
            <header><h1>Tiêu đề bài báo quan trọng</h1></header>
            <p>""" + ("Đoạn văn nội dung bài báo dài đủ 300 ký tự để được chọn làm article chính. " * 6) + """</p>
          </article>
        </body></html>
        """
        article_text = html_to_readable_text(article_html)
        self.assertNotIn("Site Top Nav", article_text)
        self.assertIn("Tiêu đề bài báo quan trọng", article_text)

    def test_plan_prefetch_backfill_replaces_failed_and_short_pages(self):
        from qwen_chat.web import plan_prefetch_backfill, plan_web_reads

        rows = [
            {"title": "Python 3.15 release notes", "link": "https://host1.example/py315", "snippet": "Python release"},
            {"title": "Python 3.15 download", "link": "https://host2.example/py315", "snippet": "Python release"},
            {"title": "Python 3.15 features", "link": "https://host3.example/py315", "snippet": "Python release"},
            {"title": "Python 3.15 mirror", "link": "https://host2.example/other", "snippet": "Python release"},
            {"title": "Python 3.15 docs", "link": "https://host4.example/py315", "snippet": "Python release"},
            {"title": "Python 3.15 guide", "link": "https://host5.example/py315", "snippet": "Python release"},
        ]
        tools = {
            "search_web": {
                "type": "builtin",
                "tool_id": "builtin:search_web",
                "direct": False,
                "validated_links": {r["link"] for r in rows},
            },
            "fetch_url": {"type": "builtin", "tool_id": "builtin:fetch_url", "direct": False},
        }
        calls = [{"id": "s1", "function": {"name": "search_web", "arguments": '{"query":"Python 3.15 release"}'}}]
        results = [(None, json.dumps(rows, ensure_ascii=False))]
        ids = iter(range(1, 20))
        reads = plan_web_reads(
            calls, results, tools, approval_mode="full",
            make_id=lambda p: f"{p}_{next(ids)}", query="Python 3.15 release",
        )
        good_body = "Python 3.15 official release documentation. " * 15
        fetched = [
            ({"url": "https://host1.example/py315"}, good_body, tools["fetch_url"], "builtin", False),
            ({"url": "https://host2.example/py315"}, json.dumps({"error": "Page timed out."}), tools["fetch_url"], "builtin", False),
            ({"url": "https://host3.example/py315"}, "Too short", tools["fetch_url"], "builtin", False),
        ]
        backfill = plan_prefetch_backfill(
            calls, results, tools, reads, fetched, approval_mode="full",
            make_id=lambda p: f"{p}_{next(ids)}", query="Python 3.15 release",
        )
        urls = [json.loads(r["function"]["arguments"])["url"] for r in backfill]
        # host2.example is excluded because it already failed; picks host4 and host5.
        self.assertEqual(urls, ["https://host4.example/py315", "https://host5.example/py315"])

        # Early-skipped 3rd read after 2 usable pages should NOT trigger backfill.
        fetched_early = [
            ({"url": "https://host1.example/py315"}, good_body, tools["fetch_url"], "builtin", False),
            ({"url": "https://host2.example/py315"}, good_body, tools["fetch_url"], "builtin", False),
            ({"url": "https://host3.example/py315"}, json.dumps({"error": "Optional read skipped. Fetch explicitly if needed."}), tools["fetch_url"], "builtin", False),
        ]
        self.assertEqual(
            plan_prefetch_backfill(
                calls, results, tools, reads, fetched_early, approval_mode="full",
                make_id=lambda p: f"{p}_{next(ids)}", query="Python 3.15 release",
            ),
            [],
        )

        # Kill switch disables backfill cleanly.
        with patch.dict("os.environ", {"QWEN_PREFETCH_BACKFILL": "0"}):
            self.assertEqual(
                plan_prefetch_backfill(
                    calls, results, tools, reads, fetched, approval_mode="full",
                    make_id=lambda p: f"{p}_{next(ids)}", query="Python 3.15 release",
                ),
                [],
            )

    def test_validate_url_cached_reuses_positive_host_and_never_caches_errors(self):
        from qwen_chat import web as qweb

        qweb._HOST_VALIDATE_CACHE.clear()
        calls = []

        def fake_validate(url):
            calls.append(url)
            if "blocked" in url:
                raise ValueError("SSRF blocked")

        qweb.validate_url_cached("https://ok.example/page1", fake_validate)
        qweb.validate_url_cached("https://ok.example/page2", fake_validate)
        self.assertEqual(len(calls), 1)

        with self.assertRaises(ValueError):
            qweb.validate_url_cached("https://blocked.example/a", fake_validate)
        with self.assertRaises(ValueError):
            qweb.validate_url_cached("https://blocked.example/a", fake_validate)
        self.assertEqual(len(calls), 3)

    def test_news_feed_catalog_cache_reuses_parsed_catalog(self):
        from qwen_chat import news as qnews

        qnews._FEED_CATALOG_CACHE = None
        first = qnews._load_feed_catalog()
        second = qnews._load_feed_catalog()
        self.assertIs(first, second)
        self.assertIsInstance(first, list)
