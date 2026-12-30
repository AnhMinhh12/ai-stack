import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from erp_ai.agent import _encode_retrieval
from qwen_chat.tool_selection import configure_text_latency, restore_tool_reasoning
from qwen_chat.web import once_per_turn


class ChatLatencyTests(unittest.IsolatedAsyncioTestCase):
    def test_retrieval_preserves_full_fields_and_differences(self):
        hint = {"id": "a", "dimensions": ["d"], "metrics": ["m"]}
        ds = dict(hint, metrics=["m", "count"])
        seed = {"semantic_datasets": [ds, {"id": "b"}], "context_hints": {"recommended_datasets": [hint]}}
        compact = json.loads(_encode_retrieval(seed))
        self.assertEqual(compact["context_hints"], seed["context_hints"])
        self.assertEqual(compact["semantic_datasets"], [{"id": "a", "metrics": ["m", "count"]}, {"id": "b"}])
        self.assertEqual(ds["dimensions"], ["d"])

    def test_text_options(self):
        body = {}
        configure_text_latency(body, has_files=False, has_knowledge=False)
        self.assertEqual(body["chat_template_kwargs"]["reasoning_effort"], "none")
        for body in ({"reasoning_effort": "high"}, {"chat_template_kwargs": {"reasoning_effort": "low"}},
                     {"messages": [{"content": [{"type": "image_url"}]}]}):
            original = json.dumps(body)
            configure_text_latency(body, has_files=False, has_knowledge=False)
            self.assertEqual(original, json.dumps(body))
        for files, knowledge, enabled in [(True, False, "1"), (False, True, "1"), (False, False, "0")]:
            with patch.dict("os.environ", QWEN_FAST_TEXT=enabled):
                body = {}
                configure_text_latency(body, has_files=files, has_knowledge=knowledge)
                self.assertEqual(body, {})

    def test_follow_up_preserves_explicit_options(self):
        initial = {"chat_template_kwargs": {"option": "value"}}
        self.assertTrue(configure_text_latency(initial, has_files=False, has_knowledge=False))
        follow_up = dict(initial)
        restore_tool_reasoning(follow_up)
        self.assertEqual(follow_up["chat_template_kwargs"], {"option": "value"})
        self.assertEqual(initial["chat_template_kwargs"]["reasoning_effort"], "none")
        self.assertFalse(configure_text_latency(initial, has_files=False, has_knowledge=False))

    async def test_search_isolation(self):
        provider = AsyncMock(return_value="[]")
        search = once_per_turn(provider)
        await asyncio.gather(search(query="a", count=1), search(count=1, query="a"))
        self.assertEqual(provider.await_count, 1)
        await search(query="a", count=2)
        await once_per_turn(provider)(query="a", count=1)
        self.assertEqual(provider.await_count, 3)

    async def test_search_failure_can_retry(self):
        search = once_per_turn(AsyncMock(side_effect=[TimeoutError(), "[]"]))
        with self.assertRaises(TimeoutError):
            await search(query="a")
        self.assertEqual(await search(query="a"), "[]")

    async def test_stream_model_scope_and_first_delta(self):
        import ast
        import time
        from pathlib import Path
        tree = ast.parse((Path(__file__).parents[1] / "backend-patches/middleware.py").read_text())
        stream = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "stream_body_handler")
        # Execute the real nested queue with no selected_model_id event.
        parts = [n for n in stream.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and
                 n.name in ("queue_pending_delta_data", "flush_pending_delta_data",
                            "get_response_delta_key", "get_response_data_with_full_output_index")]
        if not any(n.name == "get_response_delta_key" for n in parts):
            top_fn = next(
                (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "get_response_delta_key"),
                None,
            )
            if top_fn is not None:
                parts.insert(0, top_fn)
        self.assertFalse(any(isinstance(n, ast.Name) and n.id == "model_id" and
                             isinstance(n.ctx, ast.Store) for n in ast.walk(stream)))
        module = ast.parse("""
async def run(model_id, event_emitter, save_current_response_stream):
    first_text_ms = last_delta_data = last_delta_type = last_delta_key = None
    turn_start_time = time.time()
    delta_count, delta_chunk_size, prior_output, stream_sequence = 0, 3, [], 0
    save_response_events = save_current_response_stream
    async def send():
        await queue_pending_delta_data(dict(type='response.output_text.delta', delta='A'), 'response.output_text.delta')
        return first_text_ms
    return await send()
""")
        module.body[0].body[-2].body[:0] = parts
        scope = {
            "time": time,
            "get_response_delta_key": lambda d: (d.get("type"), d.get("item_id"), d.get("output_index")),
        }
        exec(compile(module, "stream", "exec"), scope)
        for model, expected in [("qwen4-35b-a3b", 1), ("other", 0)]:
            sink = AsyncMock()
            elapsed = await scope["run"](model, sink, AsyncMock())
            self.assertEqual(sink.await_count, expected)
            self.assertEqual(elapsed is not None, bool(expected))

    async def test_stream_hidden_events(self):
        from qwen_chat.visibility import wrap_event_emitter_for_user
        sink = AsyncMock()
        emit = wrap_event_emitter_for_user(sink, model_id="qwen4-35b-a3b", user_role="user")
        for kind in ("reasoning_text", "output_text"):
            await emit({"type": "response:completion", "data": {"type": f"response.{kind}.delta", "delta": "A"}})
        self.assertEqual([c.args[0]["type"] for c in sink.await_args_list], ["status", "status", "response:completion"])

    def test_date_order_without_topic_or_snippet_assumptions(self):
        from qwen_chat.web import rank_dated_results
        rows = [{"title": "16/12/2026", "snippet": "17/12/2026"}, {"title": "Live"},
                {"title": "Weather 2026-12-17"}, {"link": "https://example.org/17-12-2026"}]
        self.assertEqual(rank_dated_results("weather 17/12/2026", rows), [rows[i] for i in [2, 3, 1, 0]])
        for q in ["weather", "31/02/2026", "16/12/2026 - 17/12/2026"]:
            self.assertEqual(rank_dated_results(q, rows), rows)

    def test_ranked_reads_respect_authorization_and_order(self):
        from qwen_chat.web import plan_web_reads
        tools = {name: dict(type="builtin", tool_id="builtin:" + name) for name in ("search_web", "fetch_url")}
        urls = ["https://a.example/1", "https://a.example/2", "https://b.example/1",
                "https://c.example/1", "https://d.example/1"]
        tools["search_web"]["validated_links"] = set(urls)
        calls = [{"function": {"name": "search_web"}}] * 2
        groups = [["https://unverified.example", urls[0], urls[1], urls[3]], [urls[2], urls[4]]]
        results = [({}, json.dumps([{"link": u} for u in group])) for group in groups]

        def read(mode="full"):
            ids = iter(range(10))
            return plan_web_reads(calls, results, tools, approval_mode=mode, make_id=lambda p: p+str(next(ids)))

        reads = read()
        self.assertEqual([json.loads(r["function"]["arguments"])["url"] for r in reads],
                         [urls[2], urls[0], urls[4]])
        self.assertEqual(len({r["id"] for r in reads}), 3)
        self.assertFalse(read("ask"))
        with patch.dict("os.environ", QWEN_WEB_PREFETCH="0"):
            self.assertFalse(read())
        tools["fetch_url"]["direct"] = True
        self.assertFalse(read())
        tools.pop("fetch_url")
        self.assertFalse(read())

    def test_plan_web_reads_demotes_homepages(self):
        from qwen_chat.web import plan_web_reads
        urls = ["https://home.example/", "https://a.example/post", "https://b.example/post", "https://c.example/post"]
        tools = {
            "search_web": {"type": "builtin", "tool_id": "builtin:search_web", "validated_links": set(urls)},
            "fetch_url": {"type": "builtin", "tool_id": "builtin:fetch_url"},
        }
        calls = [{"function": {"name": "search_web"}}]
        results = [({}, json.dumps([{"link": u, "title": "TIMO 2026"} for u in urls]))]
        ids = iter(range(10))
        reads = plan_web_reads(calls, results, tools, approval_mode="full", make_id=lambda p: p + str(next(ids)), query="TIMO 2026")
        self.assertEqual([json.loads(r["function"]["arguments"])["url"] for r in reads], urls[1:])

    def test_plan_web_reads_allows_same_host_rss(self):
        from qwen_chat.web import plan_web_reads
        rss_urls = ["https://news.example.org/a", "https://news.example.org/b",
                    "https://news.example.org/a", "https://news.example.org/c", "https://news.example.org/d"]
        tools = {
            "search_web": {"type": "builtin", "tool_id": "builtin:search_web", "validated_links": set(rss_urls)},
            "fetch_url": {"type": "builtin", "tool_id": "builtin:fetch_url"},
        }
        calls = [{"function": {"name": "search_web"}}]
        results = [({}, json.dumps([{"link": u, "evidence": "rss"} for u in rss_urls]))]
        ids = iter(range(10))
        reads = plan_web_reads(calls, results, tools, approval_mode="full", make_id=lambda p: p + str(next(ids)))
        self.assertEqual([json.loads(r["function"]["arguments"])["url"] for r in reads],
                         ["https://news.example.org/a", "https://news.example.org/b", "https://news.example.org/c"])

    def test_search_cache_boundaries(self):
        from qwen_chat.web import search_cache_key
        def key(user, domains=None):
            return search_cache_key(user, "public", 3, "auto", domains)
        self.assertIsNone(key(None))
        self.assertNotEqual(key("a"), key("b"))
        self.assertNotEqual(key("a"), key("a", ["example.org"]))
        self.assertNotIn("public", key("a"))

    async def test_cache_rechecks_urls_and_skips_failed_queries(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock
        from qwen_chat.cache import TTLCache
        from qwen_chat.web import qwen_web_search

        cfg = {"web.search.engine": "duckduckgo", "web.search.ddgs_backend": "provider",
                              "web.search.domain.filter_list": [], "web.search.concurrent_requests": 1}
        page = SimpleNamespace(link="https://example.org/page", title="Example", snippet="public")
        provider = Mock(return_value=[page])
        validate = Mock()
        modules = {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get_many=AsyncMock(return_value=cfg))),
            "open_webui.routers.retrieval": SimpleNamespace(
                search_duckduckgo=provider),
            "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=validate),
        }
        with patch.dict(sys.modules, modules), patch("qwen_chat.cache.SEARCH_CACHE", TTLCache()), \
                patch("qwen_chat.web._search_searxng_sync", return_value=[]):
            for uid in ["a", "a", "b"]:
                urls = set()
                await qwen_web_search("public", 1, user_id=uid, validated_links=urls)
                self.assertEqual(urls, {page.link})
            self.assertEqual(provider.call_count, 2)
            self.assertEqual(validate.call_count, 3)
            validate.side_effect = ValueError()
            urls = set()
            result = await qwen_web_search("public", 1, user_id="a", validated_links=urls)
            self.assertFalse(urls)
            self.assertIn("error", json.loads(result))
            self.assertEqual(provider.call_count, 3)
            for _ in range(2):
                await qwen_web_search("other", 1, user_id="b")
            self.assertEqual(provider.call_count, 5)

    async def test_auto_uses_local_results_and_falls_back_when_unavailable(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock
        from qwen_chat.web import qwen_web_search
        cfg = {"web.search.engine": "duckduckgo", "web.search.ddgs_backend": "auto",
                              "web.search.domain.filter_list": ["example.org"], "web.search.concurrent_requests": 1}
        provider = Mock(return_value=[SimpleNamespace(link="https://example.org/b", title="other", snippet="")])
        row = {"link": "https://example.org/a", "title": "local", "snippet": ""}
        modules = {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get_many=AsyncMock(return_value=cfg))),
            "open_webui.routers.retrieval": SimpleNamespace(
                search_duckduckgo=provider),
            "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=Mock()),
        }
        with patch.dict(sys.modules, modules), patch.dict("os.environ", {"HTMP_SEARXNG_URL": "http://test"}), \
                patch("qwen_chat.web._search_searxng_sync", side_effect=[[row], []]) as local:
            self.assertEqual(json.loads(await qwen_web_search("public", 1)), [row])
            local.assert_called_once_with("public", 1, ["example.org"])
            provider.assert_not_called()
            self.assertEqual(json.loads(await qwen_web_search("public", 1))[0]["title"], "other")
            provider.assert_called_once()

    async def test_slow_url_never_enters_results_or_discards_valid_links(self):
        from qwen_chat.web import validated_rows
        rows = [{"link": item} for item in ["slow", "ok", "blocked", "next"]]
        async def check(url):
            if url == "slow":
                await asyncio.Event().wait()
            return url != "blocked"

        for minimum in (2, 3):
            valid = await asyncio.wait_for(
                validated_rows(rows, check, minimum, grace=0.01, timeout=0.03 if minimum == 3 else 5), 1)
            self.assertEqual(valid, [rows[1], rows[3]])

        called = []
        async def track(url):
            called.append(url)
            return True
        same_host = [{"link": "https://example.org/a"}, {"link": "https://example.org/b"}, {"link": "https://other.org/c"}]
        res = await validated_rows(same_host, track, 3)
        self.assertEqual(res, same_host)
        self.assertEqual(len(called), 2)

    def test_web_budget_scope(self):
        from qwen_chat.context import apply_web_budget
        def run(*names, **body):
            apply_web_budget(body, [{"tool_calls": [{"function": {"name": n}} for n in names]}])
            return body
        with patch.dict("os.environ", QWEN_WEB_THINKING_TOKENS="32"):
            self.assertEqual(run("search_web", "fetch_url"), {"thinking_token_budget": 32})
            self.assertEqual(run("get_current_timestamp", "search_web", "fetch_url"), {"thinking_token_budget": 32})
            self.assertEqual(run("calculate_timestamp", "fetch_url"), {"thinking_token_budget": 32})
            self.assertEqual(run("search_web"), {})
            self.assertEqual(run("fetch_url", "analyze_attached_files"), {})
            self.assertEqual(run("fetch_url", "search_knowledge_bases"), {})
            self.assertEqual(run("fetch_url", thinking_token_budget=81), {"thinking_token_budget": 81})
            self.assertFalse(configure_text_latency({"thinking_token_budget": 81}, has_files=False, has_knowledge=False))
        for disabled in ("0", "-1", "abc", "999999"):
            with patch.dict("os.environ", QWEN_WEB_THINKING_TOKENS=disabled):
                self.assertEqual(run("fetch_url"), {})

    def test_selective_language_cleanup(self):
        from qwen_chat.language import cleanup_input, merge_cleanup
        raw = "Giá [1]\r\n  **变化** 12,5 [1]  \r\nhttps://example.org\n|速度| 10 |"
        self.assertEqual(cleanup_input(raw), "**变化** 12,5 [1]\n|速度| 10 |")
        fixed = "**Thay đổi** 12,5 [1]\n|Tốc độ| 10 |"
        self.assertEqual(merge_cleanup(raw, fixed), raw.replace("变化", "Thay đổi").replace("速度", "Tốc độ"))
        for bad in (fixed.replace("12", "13"), fixed.replace("[1]", "[2]"), fixed.splitlines()[0],
                    fixed.replace("Tốc độ", "https://example.net"), raw, None):
            self.assertIsNone(merge_cleanup(raw, bad))

        gloss_raw = "Cạnh tranh về 海军 (hải quân) và **Rủi ro核 (Hạt nhân):** mức 1."
        gloss_fixed = "Cạnh tranh về hải quân và **Rủi ro hạt nhân:** mức 1."
        self.assertEqual(merge_cleanup(gloss_raw, gloss_fixed), gloss_fixed)
        self.assertIsNone(merge_cleanup(gloss_raw, gloss_fixed.replace("1.", "2.")))

    def test_short_multiturn_followup_keeps_default_reasoning(self):
        cited_followup = {
            "messages": [
                {"role": "user", "content": "bé lớp 2 thi TIMO 2026-2027 được 56 điểm đạt giải gì"},
                {"role": "assistant", "content": "Chưa rõ vòng thi [1]."},
                {"role": "user", "content": "vòng quốc gia"},
            ]
        }
        self.assertIsNone(configure_text_latency(cited_followup, has_files=False, has_knowledge=False))
        self.assertNotIn("chat_template_kwargs", cited_followup)

        question_followup = {
            "messages": [
                {"role": "user", "content": "Giải thích RAM"},
                {"role": "assistant", "content": "RAM là bộ nhớ tạm."},
                {"role": "user", "content": "còn SSD thì sao?"},
            ]
        }
        self.assertIsNone(configure_text_latency(question_followup, has_files=False, has_knowledge=False))

        casual_followup = {
            "messages": [
                {"role": "user", "content": "Xin chào"},
                {"role": "assistant", "content": "Chào bạn!"},
                {"role": "user", "content": "cảm ơn bạn"},
            ]
        }
        self.assertTrue(configure_text_latency(casual_followup, has_files=False, has_knowledge=False))
        self.assertEqual(casual_followup["chat_template_kwargs"]["reasoning_effort"], "none")

        long_followup = {
            "messages": [
                {"role": "user", "content": "Xin chào"},
                {"role": "assistant", "content": "Chào bạn"},
                {"role": "user", "content": "Hãy phân tích chi tiết giúp tôi sự khác nhau giữa PostgreSQL và MySQL về mặt hiệu năng ghi, khóa giao dịch và sao lưu dữ liệu."},
            ]
        }
        self.assertTrue(configure_text_latency(long_followup, has_files=False, has_knowledge=False))
        self.assertEqual(long_followup["chat_template_kwargs"]["reasoning_effort"], "none")

    def test_context_query_and_table_passage_grouping(self):
        from qwen_chat.context import build_context_query, select_relevant_excerpt
        msgs = [
            {"role": "user", "content": "bé lớp 2 thi timo 2026-2027 được 56 điểm"},
            {"role": "assistant", "content": "Bạn hỏi vòng nào?"},
            {"role": "user", "content": "vòng quốc gia"},
        ]
        self.assertIn("timo", build_context_query(msgs).lower())
        self.assertIn("vòng quốc gia", build_context_query(msgs).lower())

        table_text = "\n".join([
            "Giới thiệu chung về kỳ thi rất dài " + ("abc " * 60),
            "Khối", "Vàng", "Bạc", "Đồng",
            "Lớp 1", "80", "60", "24",
            "Lớp 2", "76", "56", "24",
            "Kết luận chung " + ("xyz " * 60),
        ])
        excerpt = select_relevant_excerpt(table_text, 220, "lớp 2 56 điểm")
        self.assertIn("Lớp 2", excerpt)
        self.assertIn("56", excerpt)
        self.assertIn("Bạc", excerpt)

    def test_flattened_html_table_extraction(self):
        import importlib.util
        from qwen_chat.web import html_to_readable_text
        if importlib.util.find_spec("bs4") is None:
            return
        html = (
            "<html><body><nav>Menu</nav><main><h1>Bảng điểm</h1>"
            "<table><tr><th>Khối</th><th>Vàng</th><th>Bạc</th></tr>"
            "<tr><td>Lớp 2</td><td>76</td><td>56</td></tr></table></main></body></html>"
        )
        text = html_to_readable_text(html)
        self.assertIn("Khối | Vàng | Bạc", text)
        self.assertIn("Lớp 2 | 76 | 56", text)
        self.assertNotIn("Menu", text)
