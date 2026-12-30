import json
import sqlite3
import unittest

from scripts.register_qwen_chat import OLD_WEB_POLICY, WEB_POLICY, QWEN, ERP, configure_web


class QwenChatTests(unittest.TestCase):
    def test_update_preserves_custom_settings_and_other_models(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE model(id,params,meta,updated_at,base_model_id)")
        for model in [QWEN, ERP, "gpt-5.6-luna"]:
            db.execute("INSERT INTO model VALUES(?,?,?,0,NULL)", (
                model, json.dumps({"system": "Custom\n" + OLD_WEB_POLICY, "temperature": 0.4}),
                json.dumps({"defaultFeatureIds": ["memory"]})))
        configure_web(db, 1)
        configure_web(db, 2)
        self.assertEqual(db.execute("SELECT id,updated_at FROM model WHERE updated_at>0").fetchall(),
                         [(QWEN, 1)])
        params, meta = map(json.loads, db.execute("SELECT params,meta FROM model WHERE id=?", (QWEN,)).fetchone())
        self.assertEqual(params["system"], "Custom\n" + WEB_POLICY)
        self.assertEqual(params["temperature"], 0.4)
        self.assertEqual(meta["defaultFeatureIds"], ["memory", "web_search"])
        self.assertEqual(params["function_calling"], "native")

    def test_update_deduplicates_stacked_policies_and_lowers_default_temp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE model(id,params,meta,updated_at,base_model_id)")
        stacked = "Hôm nay là {{CURRENT_DATE}}. Bản cũ 1.\nHôm nay là {{CURRENT_DATE}}. Bản cũ 2.\n" + WEB_POLICY
        db.execute("INSERT INTO model VALUES(?,?,?,0,NULL)", (
            QWEN, json.dumps({"system": stacked, "temperature": 0.3}), json.dumps({})))
        configure_web(db, 1)
        params = json.loads(db.execute("SELECT params FROM model WHERE id=?", (QWEN,)).fetchone()[0])
        self.assertEqual(params["system"], WEB_POLICY)
        self.assertEqual(params["system"].count("Hôm nay là {{CURRENT_DATE}}."), 1)
        self.assertEqual(params["temperature"], 0.2)


class WebResultsTests(unittest.IsolatedAsyncioTestCase):
    async def test_retry_relative_urls_and_respect_provider_policy(self):
        import ast
        import asyncio
        import logging
        import sys
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        source = Path(__file__).resolve().parents[1] / "backend-patches/middleware.py"
        tree = ast.parse(source.read_text())
        fn = next(f for f in tree.body if getattr(f, "name", "") == "qwen_web_search")
        scope = dict(asyncio=asyncio, json=json, log=logging.getLogger(__name__))
        exec(compile(ast.Module([fn], []), str(source), "exec"), scope)
        cfg = {"web.search.engine": "duckduckgo", "web.search.ddgs_backend": "auto",
                              "web.search.domain.filter_list": ["example.org"], "web.search.concurrent_requests": 2}
        calls = []

        def provider(query, count, domains, concurrent_requests, backend):
            calls.append((backend, count, domains))
            urls = ["/go/v1/invalid"] if backend == "auto" else [
                "https://blocked.example", "https://example.org/0#fragment",
                *[f"https://example.org/{n}" for n in range(12)]]
            return [SimpleNamespace(link=url, title="Title", snippet="Body") for url in urls]

        def validate(url):
            if "blocked" in url:
                raise ValueError

        with patch.dict(sys.modules, {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get_many=AsyncMock(return_value=cfg))),
            "open_webui.routers.retrieval": SimpleNamespace(
                search_duckduckgo=provider),
            "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=validate),
        }):
            search = scope["qwen_web_search"]
            rows = json.loads(await search("public", 100))
            self.assertEqual(len(rows), 10)
            self.assertEqual(len({r["link"].split("#")[0] for r in rows}), 10)
            self.assertTrue(all(r["link"].startswith("https://example.org/") for r in rows))
            self.assertEqual(calls, [(p, 10, ["example.org"]) for p in ("auto", "duckduckgo,google,yahoo,mojeek")])
            cfg["web.search.engine"] = "other"
            self.assertIsNone(await search("public"))

    def test_compact_web_only_preserves_links_and_tool_pairs(self):
        import ast
        import re
        from pathlib import Path

        source = Path(__file__).resolve().parents[1] / "backend-patches/middleware.py"
        tree = ast.parse(source.read_text())
        fn = next(f for f in tree.body if getattr(f, "name", "") == "compact_qwen_web_messages")
        scope = dict(json=json, re=re)
        exec(compile(ast.Module([fn], []), str(source), "exec"), scope)
        calls = [{"id": str(i), "function": {"name": name}}
                 for i, name in enumerate(["search_web", "fetch_url", "fetch_url", "other"])]
        link = "https://example.org/article"
        values = [json.dumps([{"link": link, "snippet": "s"*500}]), "short", "x"*26960, "y"*19000]
        messages = [{"role": "assistant", "tool_calls": calls}] + [
            {"role": "tool", "tool_call_id": str(i), "content": v} for i, v in enumerate(values)]
        calls[2]["function"]["arguments"] = json.dumps({"url": link})
        scope["compact_qwen_web_messages"](messages, source_ids={link: 7})
        self.assertEqual(json.loads(messages[1]["content"])[0]["source_id"], 7)
        self.assertTrue(messages[3]["content"].startswith("source_id=7\n"))
        self.assertEqual(json.loads(messages[1]["content"])[0]["link"], link)
        self.assertEqual(messages[2]["content"], "short")
        self.assertLess(len(messages[3]["content"]), 15500)
        self.assertTrue(messages[3]["content"].endswith("[trích đoạn]"))
        self.assertEqual(messages[4]["content"], values[3])

        # The URL may have a search ID before fetch_url fails or runs out of room.
        for error in ('timeout', 'blocked', 'empty'):
            failed = json.dumps({'error': error})
            messages[3]['content'] = failed
            scope['compact_qwen_web_messages'](messages, source_ids={link: 7})
            self.assertEqual(messages[3]['content'], failed)
            self.assertEqual(json.loads(messages[1]['content'])[0]['source_id'], 7)
        for body in ('{"title":"ok"}', '{plain text'):
            messages[3]['content'] = body
            scope['compact_qwen_web_messages'](messages, source_ids={link: 7})
            self.assertEqual(messages[3]['content'], 'source_id=7\n' + body)
        messages[3]['content'] = 'good but no room'
        scope['compact_qwen_web_messages'](messages, budget=0, source_ids={link: 7})
        self.assertNotIn('source_id', messages[3]['content'])

        links = {f'https://example.org/{n}': n for n in range(1, 5)}
        results = [dict(evidence='rss', link=url, snippet='unread', title=str(n))
                   for url, n in links.items()]
        rss = [{'role': 'assistant', 'tool_calls': [calls[0]]},
               {'role': 'tool', 'tool_call_id': '0', 'content': json.dumps(results)}]
        scope['compact_qwen_web_messages'](rss, source_ids=links)
        self.assertNotIn('source_id', rss[1]['content'])
        self.assertNotIn('unread', rss[1]['content'])
        for url, n in links.items():
            rss[0]['tool_calls'].append(dict(id=str(n), function=dict(
                name='fetch_url', arguments=json.dumps(dict(url=url)))))
            rss.append(dict(role='tool', tool_call_id=str(n), content=(
                'Published (RSS, UTC+7): date\nbody' if n < 4 else '{"error":"timeout"}')))
        scope['compact_qwen_web_messages'](rss, source_ids=links)
        self.assertEqual([x['source_id'] for x in json.loads(rss[1]['content'])], [1, 2, 3])

    async def test_web_parallelism_is_bounded_ordered_and_scoped(self):
        import ast
        import asyncio
        from pathlib import Path

        source = Path(__file__).resolve().parents[1] / "backend-patches/middleware.py"
        fn = next(f for f in ast.parse(source.read_text()).body if getattr(f, "name", "") == "run_chat_tools")
        scope = {"asyncio": asyncio}
        exec(compile(ast.Module([fn], []), str(source), "exec"), scope)
        calls = [{"id": n, "function": {"name": "fetch_url" if n % 2 else "search_web"}} for n in range(5)]
        tools = {n: {"type": "builtin", "tool_id": "builtin:" + n} for n in ("search_web", "fetch_url")}

        async def execute(call):
            nonlocal peak, active
            active += 1
            peak = max(active, peak)
            await asyncio.sleep(0.002 if call["id"] == 0 else 0)
            active -= 1
            return call["id"]

        for model, direct, expected in [(QWEN, False, 3), (QWEN, True, 1), (ERP, False, 1),
                                        ("gpt-5.6-luna", False, 1)]:
            active = peak = 0
            tools["fetch_url"]["direct"] = direct
            result = await scope["run_chat_tools"](model, calls, tools, execute)
            self.assertEqual(result, list(range(5)))
            self.assertEqual(peak, expected)
