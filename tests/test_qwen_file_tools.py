import io
import json
import unittest
from unittest.mock import AsyncMock, patch

from qwen_chat.file_tools import finish_sandbox_result, register_file_tools
from qwen_chat.office.handoff import clear_handoffs, register_handoff, resolve_handoff
from qwen_chat.reports import build_report_bytes


class FileToolsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        clear_handoffs()
        self.addCleanup(clear_handoffs)

    async def handoff(self, payload):
        item = dict(fmt="json", filename="report_data.json", data=json.dumps(payload).encode())
        return json.loads(await finish_sandbox_result(dict(ok=True, generated_files=[item]), "u", "c"))

    async def test_lossless_excel(self):
        import openpyxl
        rows = [[f"ID{i}", i] for i in range(10000)]
        kpis = [dict(label=f"K{i}", value=i, delta=0) for i in range(6)]
        kpis[-1]["label"] = "=1+1"
        result = await self.handoff(dict(tables=[dict(headers=["ID", "SL"], rows=rows)], kpis=kpis))
        ref = result["data_refs"][0]
        self.assertEqual(ref["tables"][0]["row_count"], len(rows))
        payload = resolve_handoff("u", "c", ref["data_ref"])
        self.assertEqual(payload["tables"][0]["rows"], rows)
        data, _, _ = build_report_bytes(fmt="xlsx", **payload)
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
        try:
            ws = wb.active
            self.assertEqual((ws["A5"].value, ws["A6"].value, ws["F5"].value), ("0", "0", "5"))
            self.assertEqual(ws["F4"].data_type, "s")
            actual = [list(row[:2]) for row in ws.values if str(row[0]).startswith("ID") and row[0] != "ID"]
            self.assertEqual(actual, rows)
        finally:
            wb.close()

    async def test_no_partial_reference(self):
        table = dict(headers=["v"], rows=[[0]])
        for payload in [
            dict(tables=[dict(table, rows=[[0]] * 10001)]),
            dict(tables=[table] * 21), dict(tables=[dict(headers=["A"]*41, rows=[])]),
            dict(tables=[table, dict(table, rows=[[0, 1]])]),
            dict(tables=[table], kpis=[dict(label="NG", value=0)]*7),
            dict(kpis=[dict(label="NG", value=None)]),
        ]:
            result = await self.handoff(payload)
            self.assertFalse(result["ok"])
            self.assertTrue(result["error"])
            self.assertNotIn("data_refs", result)
            self.assertNotIn("outputs", result)
        self.assertIsNone(resolve_handoff("u", "c", "rc_1"))

    async def test_registered_tool_preserves_source_and_intent(self):
        tools = {}
        result = await self.handoff(dict(tables=[dict(headers=["NG"], rows=[[0]])]))
        ref = result["data_refs"][0]["data_ref"]
        with patch("qwen_chat.office.versions.publish", new_callable=AsyncMock, return_value={"ok": True}) as publish:
            register_file_tools(tools, user_id="u", form_data={"messages":[{"role":"user","content":"Word 5 trang"}]},
                                metadata={"chat_id":"c"}, has_data_files=False, outputs=True,
                                temporary_analysis=False, office_ids=[], event_emitter=None)
            generate = tools["generate_report_file"]["callable"]
            for args in [dict(tables=[{"rows":[[9]]}]), dict(target_pages=True), dict(target_slides=61)]:
                self.assertFalse(json.loads(await generate(data_ref=ref, **args))["ok"])
            publish.assert_not_awaited()
            self.assertFalse(json.loads(await generate(data_ref=ref))["file_only"])
            self.assertIsNone(publish.await_args.args[1]["expected_pages"])
            self.assertEqual(publish.await_args.args[1]["tables"][0]["rows"], [[0]])
            self.assertTrue(json.loads(await generate(target_pages=4, response_mode="file_only"))["file_only"])
            self.assertEqual(publish.await_args.args[1]["expected_pages"], 4)

    def test_no_empty_scope_or_eviction_on_read(self):
        raw = b'{"kpis":[{"label":"NG","value":0}]}'
        with self.assertRaises(ValueError):
            register_handoff("u", "", raw)
        for _ in range(64):
            register_handoff("u", "c", raw)
        self.assertEqual(resolve_handoff("u", "c", "rc_1")["kpis"][0]["value"], "0")

    def test_turn_isolation(self):
        from qwen_chat.turn import prepare_turn
        shared = {name: {"callable": AsyncMock(), "spec": {"name": name}}
                  for name in ("search_web", "fetch_url")}
        def turn(meta):
            return prepare_turn({"messages":[{"role":"user","content":"Tra web tin mới nhất"}]},
                                meta, shared, user_id="u", features={"web_search":True},
                                has_knowledge=False, is_note_chat=False, event_emitter=None)
        private = turn({"chat_id":"temporary-1","files":[dict(type="text", id="1", name="a.txt", content="private")]})
        self.assertIn("private", private.temporary_text)
        self.assertNotIn("search_web", private.tools)
        self.assertNotIn("fetch_url", private.tools)
        first = turn({"chat_id":"a"})
        second = turn({"chat_id":"b"})
        self.assertIsNot(first.tools["search_web"]["validated_links"], second.tools["search_web"]["validated_links"])
        self.assertNotIn("validated_links", shared["search_web"])

    async def test_corrupt_or_failed_batch_cannot_publish(self):
        from qwen_chat.code_sandbox import run_isolated_code
        bad = dict(filename="report_data.json", fmt="json", data_b64="!!!")
        with patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(
                dict(ok=True, generated_files=[dict(bad, data_b64="e30="), bad])).encode()
            result = await run_isolated_code(code="print(1)")
        self.assertFalse(result["ok"])
        self.assertNotIn("generated_files", result)
        failed = dict(ok=False, error="failed", generated_files=[dict(fmt="xlsx", data=b"x", filename="x.xlsx")])
        with patch("qwen_chat.reports.save_generated_file_for_user") as save:
            self.assertFalse(json.loads(await finish_sandbox_result(failed, "u", "c"))["ok"])
            save.assert_not_called()

    def test_intermediate_files_with_reference_allow_report(self):
        from qwen_chat.budget import ToolGuard
        guard = ToolGuard()
        guard.observe("run_code", dict(ok=True, outputs=[dict(filename="chart.png")], data_refs=[dict(data_ref="rc_1")]))
        self.assertFalse(guard.repeated)

    def test_report_availability_never_enables_unsandboxed_execution(self):
        from qwen_chat.turn import prepare_turn
        with patch.dict("os.environ", QWEN_CODE_SANDBOX_ENABLED="0"):
            turn = prepare_turn({"messages":[dict(role="user",content="Tạo bảng Excel")]},
                                {"chat_id":"c"}, {}, user_id="u", features={},
                                has_knowledge=False, is_note_chat=False, event_emitter=None)
        self.assertIn("generate_report_file", turn.tools)
        self.assertNotIn("run_code", turn.tools)
        self.assertNotIn("analyze_attached_files", turn.tools)

    def test_force_file_read_only_for_sandbox_only_input(self):
        from qwen_chat.turn import prepare_turn
        def needs_file(meta, q):
            turn = prepare_turn({"messages":[dict(role="user", content=q)]}, meta, {}, user_id="u",
                                features={}, has_knowledge=False, is_note_chat=False, event_emitter=None)
            return turn.requires_file_analysis
        quote = "Dịch nguyên văn: tính tổng sau bao lâu 5 máy làm được 100 sản phẩm trong 5 phút?"
        self.assertFalse(needs_file({"chat_id":"c"},quote))
        meta = dict(chat_id="temporary-1",files=[dict(type="text",id="1",name="text.txt",content="x"*30001)])
        self.assertTrue(needs_file(meta, "Phân tích tệp."))

    async def test_calculation_only_for_matching_authorized_sandbox(self):
        from qwen_chat.turn import Turn
        tools = {"run_code": dict(tool_id="builtin:run_code", callable=AsyncMock())}
        turn = Turn(tools, "", False, "Tính 10 chia 2")
        body = dict(tools=[dict(function=dict(name="run_code"))])
        with patch("qwen_chat.turn.needs_calculation", return_value=True) as classify:
            for overrides in [dict(tool_choice="none"), dict(response_format={"type":"json_object"}),
                              dict(tools=[]), dict(tool_choice={"type":"function","function":{"name":"other"}})]:
                request = dict(body, **overrides)
                await turn.apply_tool_choice(request, tools)
                self.assertEqual(request, dict(body, **overrides))
            await turn.apply_tool_choice(body, {"run_code": dict(callable=AsyncMock())})
            classify.assert_not_awaited()
            await turn.apply_tool_choice(body, tools)
            self.assertEqual(body["tool_choice"]["function"]["name"], "run_code")
            classify.assert_awaited_once_with("Tính 10 chia 2")

    async def test_no_calculation_for_quoted_text_or_missing_classifier(self):
        from qwen_chat.calculation import needs_calculation
        from qwen_chat.turn import Turn
        tools = {"run_code": dict(tool_id="builtin:run_code", callable=AsyncMock())}
        body = dict(tools=[dict(function=dict(name="run_code"))])
        with patch("qwen_chat.turn.needs_calculation", return_value=False) as classify:
            await Turn(tools, "", False, "Dịch: tính 3 + 5").apply_tool_choice(body, tools)
            self.assertNotIn("tool_choice", body)
            await Turn(tools, "", True, "").apply_tool_choice(body, tools)
            self.assertEqual(body["tool_choice"]["function"]["name"], "run_code")
            self.assertEqual(classify.await_count, 1)
        with patch.dict("os.environ", VLLM_API_KEY=""):
            self.assertFalse(await needs_calculation("Tính 3 + 5"))

    async def test_sandbox_file_only_and_preview_warning(self):
        from qwen_chat.office.artifacts import collect, finalize, should_use_office_fast_summary
        doc = dict(ok=True, filename="bao-cao.docx", format="docx",
                   download_url="/api/v1/files/"+"a"*36+"/content")
        files, meta = {}, {}
        collect(files, "run_code", dict(ok=True, file_only=True, outputs=[doc]), meta)
        self.assertTrue(should_use_office_fast_summary(meta))
        for extras in [dict(truncated=True), dict(data_refs=[{"data_ref":"rc_1"}]), dict(file_only=False)]:
            meta = {}
            collect(files, "run_code", dict({"ok":True,"file_only":True,"outputs":[doc]}, **extras), meta)
            self.assertFalse(should_use_office_fast_summary(meta))
        warning = "Bản xem trước Word có 4 trang. Yêu cầu là 5 trang."
        collect(files, "generate_report_file", dict(doc, warning=warning, file_only=True), meta)
        self.assertFalse(should_use_office_fast_summary(meta))
        output = []
        finalize(output, files, str, meta)
        self.assertIn(warning, output[0]["content"][0]["text"])
