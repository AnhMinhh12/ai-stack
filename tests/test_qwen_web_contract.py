"""Check the WebUI bridge with recorded tool shapes and no external requests."""
import ast
import itertools
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from qwen_chat.context import compact_web_messages
from qwen_chat.web import prefetch_pages


class WebContract(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rows = [dict(link=f"https://site{i}.org/article", title="Title", snippet="Text")
                     for i in range(4)]
        self.tools = {name: dict(type="builtin", tool_id="builtin:" + name)
                      for name in ("search_web", "fetch_url")}
        self.tools["search_web"]["validated_links"] = {r["link"] for r in self.rows}

    async def test_search_fetch_and_ui_share_numbers(self):
        path = Path(__file__).resolve().parents[1] / "backend-patches/middleware.py"
        tree = ast.parse(path.read_text())
        names = {"tool_result_content", "get_citation_ids", "get_citation_source_from_tool_result",
                 "tool_result_with_citations"}
        tree.body = [n for n in tree.body if getattr(n, "name", "") in names or
                     isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in
                     ("CITATION_TOOL_NAMES", "PARAGRAPH_IDS_KEY")]
        scope = dict(JSONCodec=json, Any=object)
        exec(compile(tree, str(path), "exec"), scope)
        render = scope["tool_result_with_citations"]
        ids, emit = {"previous": 4}, AsyncMock()
        url = self.rows[0]["link"]
        rows = [self.rows[0], dict(self.rows[1], evidence="rss"), dict(link="https://bad.example", snippet="x")]
        tool = self.tools["search_web"]
        args = ("search_web", {}, json.dumps(rows), tool, {}, ids, "", emit)
        await render(*args)
        await render(*args[:4], {"info": {"meta": {"capabilities": {"citations": False}}}},
                     ids, "", emit, qwen_web=True)
        emit.assert_not_awaited()
        search = await render(*args, qwen_web=True)
        params = {"url": url}
        page = await render("fetch_url", params, "Full article", self.tools["fetch_url"],
                            {}, ids, "", emit, qwen_web=True)
        self.assertEqual([c.args[0]["data"]["citation_ids"] for c in emit.await_args_list], [[5], [5]])
        calls = [dict(id=k, function=dict(name=k, arguments=json.dumps(params))) for k in self.tools]
        messages = [dict(role="assistant", tool_calls=calls),
                    dict(role="tool", tool_call_id="search_web", content=search),
                    dict(role="tool", tool_call_id="fetch_url", content=page)]
        compact_web_messages(messages, source_ids=ids)
        first, rss, unknown = json.loads(messages[1]["content"])
        self.assertEqual(first["source_id"], 5)
        self.assertNotIn("source_id", rss)
        self.assertNotIn("source_id", unknown)
        self.assertTrue(messages[2]["content"].startswith("source_id=5\n"))

    @patch.dict("os.environ", QWEN_WEB_PREFETCH="1", QWEN_PREFETCH_BACKFILL="1")
    async def test_stage_before_fetch_and_backfill_once(self):
        staged = []
        async def stage(batch):
            staged.append([call["id"] for call in batch])

        async def execute(call):
            self.assertIn(call["id"], staged[-1])
            return call["id"], "x" * 350 if call["id"] else '{"error":"timeout"}'

        args = ([{"function": {"name": "search_web"}}], [({}, json.dumps(self.rows))], self.tools)
        options = dict(make_id=lambda _: next(counter), query="", stage=stage, execute=execute)
        counter = itertools.count()
        for mode in ("auto", "ask"):
            self.assertEqual(await prefetch_pages(*args, approval_mode=mode, **options), ([], []))
        reads, results = await prefetch_pages(*args, approval_mode="full", **options)
        self.assertEqual(staged, [[0, 1, 2], [3]])
        self.assertEqual([r["id"] for r in reads], [r[0] for r in results])

    async def test_page_and_feed_request_only_identity_encoding(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from qwen_chat.news import download
        from qwen_chat.web import fetch_readable_page

        factory = MagicMock()
        session = factory.return_value
        session.__enter__.return_value = session
        session.headers = {"Accept-Encoding": "gzip, deflate"}
        response = session.get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"content-type": "text/html"}
        response.iter_content.return_value = [b"data"]
        modules = {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get=AsyncMock(return_value=0))),
            "open_webui.retrieval.web.utils": SimpleNamespace(
                validate_url=MagicMock(), get_ssrf_safe_requests_session=factory),
        }
        with patch.dict(sys.modules, modules), patch("qwen_chat.cache.ARTICLE_CACHE.get", return_value=None), \
                patch("qwen_chat.cache.ARTICLE_CACHE.set"), patch("qwen_chat.web.html_to_readable_text", return_value="a"*300):
            self.assertEqual(download("https://example.org/feed", 100), b"data")
            self.assertEqual(session.headers["Accept-Encoding"], "identity")
            session.headers.clear()
            self.assertEqual(await fetch_readable_page("https://example.org/page"), "a"*300)
            self.assertEqual(session.headers["Accept-Encoding"], "identity")
        self.assertEqual(factory.call_count, 2)
        factory.assert_called_with(store_cookies=False)
        self.assertEqual([c.kwargs["allow_redirects"] for c in session.get.call_args_list], [False, True])
