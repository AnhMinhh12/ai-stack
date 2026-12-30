import asyncio
import json
import os
import unittest
from unittest.mock import patch

from qwen_chat.citations import (
    build_evidence_map,
    extract_citation_ids,
    strip_missing_citations,
    verify_citations,
)
from qwen_chat.tool_selection import select_qwen_builtin_tools
from qwen_chat.web import QWEN_MODEL_ID, run_qwen_chat_tools


class QwenCitationsTests(unittest.TestCase):
    def test_extract_ignores_markdown_links_and_code_blocks(self):
        text = (
            "Xem [tài liệu](https://example.org) và câu trả lời [1][2, 3].\n"
            "```python\narr = items[99]\n```\n"
            "Kết luận [4]."
        )
        self.assertEqual(extract_citation_ids(text), [1, 2, 3, 4])

    def test_inline_lists_and_indentation_survive_citation_cleanup(self):
        code = "Ví dụ `[3, 1, 2]` và ``xs[9]``\n```python\n    print(xs[9])\n```"
        self.assertEqual(extract_citation_ids(code + " [9]"), [9])
        self.assertEqual(strip_missing_citations(code + "[9]", {})[0], code)

    def test_verify_citations_supports_article_and_flags_missing_and_mismatch(self):
        messages = [
            {
                "role": "tool",
                "content": json.dumps(
                    [
                        {
                            "source_id": 1,
                            "title": "Python 3.13",
                            "snippet": "Free threading PEP 703",
                            "link": "https://docs.python.org/3.13/whatsnew/3.13.html",
                        },
                        {
                            "source_id": 2,
                            "title": "Snippet only",
                            "snippet": "VnExpress headline",
                            "link": "https://vnexpress.net/demo",
                        },
                    ],
                    ensure_ascii=False,
                ),
            },
            {
                "role": "tool",
                "content": (
                    "source_id=1\n"
                    "Python 3.13 introduces experimental free-threaded mode (PEP 703) "
                    "and an experimental JIT compiler (PEP 744), both disabled by default."
                ),
            },
        ]
        evidence = build_evidence_map(messages)
        self.assertEqual(evidence[1]["kind"], "article")
        self.assertEqual(evidence[2]["kind"], "snippet")

        good_answer = "Python 3.13 hỗ trợ PEP 703 và PEP 744 tắt mặc định [1]."
        good_report = verify_citations(good_answer, evidence)
        self.assertTrue(good_report["valid"])
        self.assertEqual(good_report["missing_ids"], [])
        self.assertEqual(good_report["unsupported_claims"], [])

        bad_answer = (
            "Python 3.13 hỗ trợ PEP 703 [1]. "
            "Hiệu năng tăng 450% theo báo cáo năm 2029 [1]. "
            "Thông tin thêm từ nguồn chưa đọc [2] và nguồn ảo [9]."
        )
        cleaned, bad_report = strip_missing_citations(bad_answer, evidence)
        self.assertFalse(bad_report["valid"])
        self.assertEqual(bad_report["missing_ids"], [9])
        self.assertEqual(bad_report["snippet_only_ids"], [2])
        self.assertEqual(len(bad_report["unsupported_claims"]), 1)
        self.assertIn("450%", bad_report["unsupported_claims"][0]["unmatched_tokens"])
        self.assertNotIn("[9]", cleaned)
        self.assertIn("[1]", cleaned)


class QwenToolSelectionTests(unittest.TestCase):
    def _all_sample_builtins(self):
        names = [
            "search_web", "fetch_url", "get_current_timestamp", "calculate_timestamp",
            "list_chat_files", "query_chat_files", "view_file",
            "list_knowledge_bases", "query_knowledge_bases",
            "search_chats", "view_chat",
            "search_memories", "add_memory",
            "execute_code", "generate_image",
            "search_notes", "write_note",
            "search_channels", "search_calendar_events",
            "create_tasks", "create_automation", "delegate_task", "ask_user",
        ]
        return {name: {"tool_id": f"builtin:{name}"} for name in names}

    def test_prunes_unused_builtins_for_simple_or_web_queries(self):
        tools = self._all_sample_builtins()
        selected = select_qwen_builtin_tools(
            tools, query="tin tức công nghệ hôm nay", features={"web_search": True}
        )
        self.assertEqual(
            set(selected.keys()),
            {"search_web", "fetch_url"},
        )

    def test_keeps_files_knowledge_history_and_custom_tools_when_relevant(self):
        tools = self._all_sample_builtins()
        tools["custom_mcp_tool"] = {"tool_id": "mcp:custom"}

        with_files = select_qwen_builtin_tools(tools, query="phân tích bảng này", has_files=True)
        self.assertIn("query_chat_files", with_files)
        self.assertIn("execute_code", with_files)
        self.assertIn("custom_mcp_tool", with_files)
        self.assertNotIn("search_notes", with_files)

        with_kb = select_qwen_builtin_tools(tools, query="tra quy trình công ty về nghỉ phép")
        self.assertIn("query_knowledge_bases", with_kb)

        with_history = select_qwen_builtin_tools(tools, query="tiếp tục hội thoại trước về Python")
        self.assertIn("search_chats", with_history)
        self.assertIn("view_chat", with_history)

        with_memory = select_qwen_builtin_tools(
            tools, query="tôi làm ở phòng mua hàng, nhớ nhé", features={"memory": True}
        )
        self.assertIn("add_memory", with_memory)
        self.assertIn("search_memories", with_memory)

        from qwen_chat.tool_selection import has_attached_files, has_non_image_files

        self.assertTrue(
            has_attached_files(
                {"messages": [{"role": "user", "content": '<file id="f1" name="bao_cao.xlsx"/>'}]},
                {},
            )
        )
        self.assertFalse(has_attached_files({"messages": [{"role": "user", "content": "hello"}]}, {}))

        image_only = {"files": [{"type": "file", "name": "image.png", "content_type": "image/png"}]}
        self.assertTrue(has_attached_files({}, image_only))
        self.assertFalse(has_non_image_files({}, image_only))

        image_only_selected = select_qwen_builtin_tools(
            tools,
            query="em phân tích và viết giúp anh chương trình python lưu sqlite",
            has_files=True,
            has_data_files=False,
        )
        self.assertNotIn("execute_code", image_only_selected)
        self.assertNotIn("query_chat_files", image_only_selected)

        sheet_meta = {"files": [{"type": "file", "name": "bao_cao.xlsx", "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}]}
        self.assertTrue(has_non_image_files({}, sheet_meta))

    def test_env_flag_disables_pruning_for_rollback(self):
        tools = self._all_sample_builtins()
        with patch.dict(os.environ, {"QWEN_TOOL_SELECTION_ENABLED": "0"}):
            selected = select_qwen_builtin_tools(tools, query="2+3 bằng mấy?")
            self.assertEqual(set(selected.keys()), set(tools.keys()))


class QwenWebGlobalConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_global_semaphore_caps_concurrent_batches(self):
        tools = {
            "fetch_url": {"type": "builtin", "tool_id": "builtin:fetch_url", "direct": False}
        }
        active = 0
        peak = 0

        async def execute(call):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return call["id"]

        batches = [
            [{"id": f"b{b}-{i}", "function": {"name": "fetch_url"}} for i in range(3)]
            for b in range(4)
        ]
        results = await asyncio.gather(
            *(run_qwen_chat_tools(QWEN_MODEL_ID, batch, tools, execute, max_per_batch=3, max_global=4) for batch in batches)
        )
        self.assertEqual(len(results), 4)
        self.assertLessEqual(peak, 4)

    async def test_searxng_fallback_triggers_when_ddgs_returns_empty(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from qwen_chat.web import qwen_web_search

        cfg = {
            "web.search.engine": "duckduckgo",
            "web.search.ddgs_backend": "auto",
            "web.search.domain.filter_list": [],
            "web.search.concurrent_requests": 1,
        }

        def failing_ddgs(*args, **kwargs):
            raise RuntimeError("ddgs rate limited")

        def fake_searxng(query, limit, domains):
            return [
                {"title": "Python 3.13", "link": "https://docs.python.org/3.13/", "snippet": "Official"},
                {"title": "Blocked", "link": "https://blocked.example/", "snippet": "Nope"},
            ]

        def validate(url):
            if "blocked" in url:
                raise ValueError("blocked")

        with patch.dict(
            sys.modules,
            {
                "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get_many=AsyncMock(return_value=cfg))),
                "open_webui.routers.retrieval": SimpleNamespace(
                    search_duckduckgo=failing_ddgs,
                ),
                "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=validate),
            },
        ), patch("qwen_chat.web._search_searxng_sync", side_effect=fake_searxng):
            rows = json.loads(await qwen_web_search("Python 3.13 release notes", 5))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["link"], "https://docs.python.org/3.13/")

    async def test_qwen_web_search_prefers_serper_and_falls_back_to_searxng(self):
        import os
        import sys
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from qwen_chat.web import qwen_web_search

        cfg = {
            "web.search.engine": "duckduckgo",
            "web.search.ddgs_backend": "auto",
            "web.search.domain.filter_list": [],
            "web.search.concurrent_requests": 2,
        }
        serper_rows = [
            {"title": f"KQ {i}", "link": f"https://vn{i}.example/quang-minh", "snippet": "Thoi tiet Quang Minh"}
            for i in range(1, 6)
        ]
        searx_calls = []

        def fake_searxng(query, limit, domains=None):
            searx_calls.append(query)
            return [{"title": "SearX", "link": "https://searx.example/ok", "snippet": "Fallback"}]

        with patch.dict(
            os.environ,
            {"SERPER_API_KEY": "test-serper-key", "QWEN_SERPER_ENABLED": "1"},
            clear=False,
        ), patch.dict(
            sys.modules,
            {
                "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get_many=AsyncMock(return_value=cfg))),
                "open_webui.routers.retrieval": SimpleNamespace(
                    search_duckduckgo=lambda *a, **k: [],
                ),
                "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=lambda u: None),
            },
        ), patch("qwen_chat.web._search_serper_sync", return_value=serper_rows), patch(
            "qwen_chat.web._search_searxng_sync", side_effect=fake_searxng
        ):
            rows = json.loads(await qwen_web_search("thoi tiet thi tran quang minh ha noi", 5))
            self.assertEqual(len(rows), 5)
            self.assertEqual(rows[0]["link"], "https://vn1.example/quang-minh")
            self.assertEqual(searx_calls, [])

        with patch.dict(
            os.environ,
            {"SERPER_API_KEY": "test-serper-key", "QWEN_SERPER_ENABLED": "1"},
            clear=False,
        ), patch.dict(
            sys.modules,
            {
                "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get_many=AsyncMock(return_value=cfg))),
                "open_webui.routers.retrieval": SimpleNamespace(
                    search_duckduckgo=lambda *a, **k: [],
                ),
                "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=lambda u: None),
            },
        ), patch("qwen_chat.web._search_serper_sync", side_effect=RuntimeError("quota")), patch(
            "qwen_chat.web._search_searxng_sync", side_effect=fake_searxng
        ):
            rows = json.loads(await qwen_web_search("thoi tiet ha noi fallback", 5))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["link"], "https://searx.example/ok")
            self.assertEqual(len(searx_calls), 1)
