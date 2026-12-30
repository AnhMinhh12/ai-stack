import unittest
from functions.htmp_docs_pipe import render, EMPTY, DENIED, Pipe


class DocsTest(unittest.IsolatedAsyncioTestCase):
    async def test_missing_identity(self):
        self.assertEqual(await Pipe().pipe({}, {}, None), DENIED)

    async def test_help_without_document_search(self):
        from unittest.mock import AsyncMock, patch
        from functions.htmp_docs_pipe import HELP

        with patch("functions.htmp_docs_pipe.lookup", new_callable=AsyncMock, return_value="ok") as lookup:
            async def ask(text):
                return await Pipe().pipe({"messages": [{"role": "user", "content": text}]}, {"id": "demo"}, None)

            for text in ("Xin chào, bạn có thể hỗ trợ tra cứu tài liệu gì?", "Bạn giúp được gì?", "Chào bạn"):
                self.assertEqual(await ask(text), HELP)
            lookup.assert_not_awaited()
            self.assertEqual(await ask("Chào bạn, tra cứu quy trình kiểm hàng"), "ok")
            lookup.assert_awaited_once()

    def test_grounding(self):
        passages = [('SOP', 'Bước 1. Đọc hướng dẫn.')]
        for bad in ['text', '[]', '[{"id":0,"quote":"Sai"}]', '[{"id":-1,"quote":"Đọc"}]']:
            self.assertEqual(render(passages, bad), EMPTY)
        answer = render(passages, '[{"id":0,"quote":"Đọc hướng dẫn"}]')
        self.assertIn('Đọc hướng dẫn', answer)
        self.assertIn('SOP', answer)

    def test_escape(self):
        self.assertNotIn('![', render([('file', '![x](url)')], '[{"id":0,"quote":"![x](url)"}]'))

    def test_splitter_and_original(self):
        from functions.htmp_docs_pipe import source_span
        self.assertEqual(source_span('Mục 1\n\nĐào tạo', 'Mục 1 Đào tạo'), 'Mục 1\n\nĐào tạo')
        self.assertEqual(source_span('Không đạt', 'Không tốt'), '')

    def test_ids_and_sources(self):
        from functions.htmp_docs_pipe import select_segments
        rows = [('A.pdf', 'Nội dung', 'abc', 0), ('B', 'So sánh', 'xyz', None)]
        answer = select_segments(rows, '```json\n[0, 1]\n```')
        self.assertIn('trang 1', answer)
        self.assertIn('/api/v1/files/xyz/content', answer)
        self.assertEqual(select_segments(rows, '[true, -1, 99]'), EMPTY)

    def test_previous_source_requires_current_access(self):
        from functions.htmp_docs_pipe import previous_ids
        msgs = [dict(role='assistant', content='[x](/api/v1/files/x/content) [y](/api/v1/files/y/content)'), {}]
        self.assertEqual(previous_ids(msgs, 'Còn nội dung đó?', {'x'}), ['x'])
        self.assertEqual(previous_ids(msgs, 'Còn nội dung đó?', set()), [])
        self.assertEqual(previous_ids(msgs, 'Quy trình kiểm kê?', {'x'}), [])

    def test_hybrid_rank_and_coverage(self):
        from functions.htmp_docs_pipe import rerank, phrases
        rows = [('a','kiểm kê và quản lý',3), ('b','quản lý kho',None),('c','quản lý kho',None)]
        terms = phrases('Quản lý kho có những bước nào?')
        self.assertEqual(rerank(rows,terms,[])[0][0], 'b')
        self.assertEqual(len(rerank(rows,terms,[])),2)
        self.assertEqual([r[0] for r in rerank(rows,terms,['a','b'])][:2],['a','b'])

    def test_fts_scope_change(self):
        import sqlite3
        from unittest.mock import patch
        from functions import htmp_docs_pipe as pipe
        real = sqlite3.connect

        def connect(path, **kwargs):
            db = real(':memory:',**kwargs)
            if path.startswith('file:'):
                db.execute('create table file(id,data)')
                db.executemany('insert into file values (?,?)', [('a','{"content":"bàn giao"}'),('b','{"content":"bàn giao"}')])
            return db

        with patch.object(pipe.sqlite3,'connect',connect), patch.object(pipe,'_index',None), patch.object(pipe,'_revision',None):
            for key in ('a','b'):
                self.assertEqual(pipe.lexical({key:1},['bàn giao']),[(key,'bàn giao')])

    def test_section_context(self):
        from functions.htmp_docs_pipe import section_context
        rows = [('A','Điều kiện giao nhận','x',None),('A','Bàn giao trực tiếp','x',None),
                ('B','Điều kiện giao nhận khác','y',None)]
        terms = ['điều kiện']
        self.assertEqual(section_context(rows, [1], terms), [1,0])
        self.assertEqual(section_context(rows, [0,1,1], terms), [0,1])
        self.assertEqual(section_context(rows, [], terms), [])

    def test_output_type(self):
        from functions.htmp_docs_pipe import export_format
        self.assertEqual(export_format('tạo PowerPoint từ hướng dẫn'), 'pptx')
        self.assertEqual(export_format('xuất Excel'),'xlsx')
        self.assertEqual(export_format('soạn Word'),'docx')
        self.assertIsNone(export_format('so sánh A.docx và B.pptx'))

    def test_approval_registry(self):
        from datetime import date
        from functions.htmp_docs_pipe import version_state
        now=date(2026,12,16)
        row=dict(sha256='a',document_id='SOP',revision='01',approved_by='QC',
                 valid_from='2026-06-01',valid_until='2026-12-31',status='approved')
        self.assertIn('Đang hiệu lực',version_state('a',[row],now))
        self.assertIn('Chưa xác minh',version_state('b',[row],now))
        self.assertIn('Hết hiệu lực',version_state('a',[row],date(2027,1,1)))
        self.assertIn('thu hồi',version_state('a',[dict(row,status='revoked')],now))
        self.assertIn('trùng',version_state('a',[row,dict(row,sha256='b')],now))

    def test_compare_versions(self):
        from types import SimpleNamespace
        from functions.htmp_docs_pipe import version_notes
        files=[SimpleNamespace(data={'content':s},filename='test',meta={})
               for s in ('A. B.','A. C.')]
        notes=version_notes(files,True)
        self.assertIn('Bản 1 · B.',notes)
        self.assertIn('Bản 2 · C.',notes)

    def test_printed_version_is_not_approval(self):
        from functions.htmp_docs_pipe import printed_version
        label=printed_version('Phiên bản: 03. Ngày hiệu lực: 12/03/2026')
        self.assertIn('03',label)
        self.assertIn('12/03/2026',label)
        self.assertNotIn('Đang hiệu lực',label)

    async def test_webui_text_parts(self):
        from unittest.mock import AsyncMock,patch
        messages=[dict(role='user',content=[dict(type='text',text='Quy trình'),
                  dict(type='image_url',image_url='ignored'),dict(type='input_text',text='nhập kho')]),
                  dict(role='assistant',content='')]
        with patch('functions.htmp_docs_pipe.lookup',new_callable=AsyncMock,return_value='ok') as call:
            self.assertEqual(await Pipe().pipe(dict(messages=messages),{'id':'demo'},None),'ok')
            self.assertEqual(call.await_args.args[2],'Quy trình\nnhập kho')

    def test_saved_turn_before_docs_route(self):
        from pathlib import Path
        src=(Path(__file__).parents[1]/'backend-patches/middleware.py').read_text()
        src=src[src.index('async def process_chat_payload('):]
        route=src.index("if form_data.get('model') in ('htmp-docs'")
        self.assertLess(src.index('db_messages = await load_messages_from_db'),route)
        self.assertLess(route,src.index('await compact_messages('))
        # Execute the isolated early return with the v0.14.3 caller contract.
        import ast
        handler = ast.parse(src).body[0]
        branch = next(node for node in handler.body if isinstance(node, ast.If)
                      and 'htmp-docs' in ast.unparse(node.test))
        probe = ast.parse("def route(form_data, metadata): pass")
        probe.body[0].body = [branch]
        scope = {}
        exec(compile(probe, "<docs-route>", "exec"), scope)
        for model in ("htmp-docs", "htmp_docs_pipe"):
            metadata = {"chat_id": "saved", "files": ["private"], "tools": ["search_web"]}
            body, meta, events, flag = scope["route"](
                {"model": model, "messages": list(range(8)), "stream": True}, metadata)
            self.assertEqual(body["messages"], list(range(2, 8)))
            self.assertIs(body["metadata"], meta)
            self.assertEqual((meta, events, flag), ({"chat_id": "saved"}, [], False))

    def test_fts_lru_avoids_rebuild_for_alternating_scopes(self):
        import sqlite3
        from unittest.mock import patch
        from functions import htmp_docs_pipe as pipe
        real = sqlite3.connect
        db_opens = []

        def connect(path, **kwargs):
            db = real(':memory:', **kwargs)
            if path.startswith('file:'):
                db_opens.append(path)
                db.execute('create table file(id,data)')
                db.executemany('insert into file values (?,?)', [('a', '{"content":"bàn giao"}'), ('b', '{"content":"bàn giao"}')])
            return db

        with patch.object(pipe.sqlite3, 'connect', connect), patch.object(pipe, '_index', None), patch.object(pipe, '_revision', None):
            for key in ('a', 'b', 'a', 'b', 'a'):
                self.assertEqual(pipe.lexical({key: 1}, ['bàn giao']), [(key, 'bàn giao')])
            # Only 2 DB reads total (one per distinct ACL scope), not 5.
            self.assertEqual(len(db_opens), 2)

    def test_rerank_preserves_page_on_duplicate_text(self):
        from functions.htmp_docs_pipe import rerank
        rows = [('f1', 'quy trình kiểm soát chất lượng', None), ('f1', 'quy trình kiểm soát chất lượng', 4)]
        top = rerank(rows, ['kiểm soát chất lượng'], [])
        self.assertEqual(len(top), 1)
        self.assertEqual(top[0][2], 4)

    async def test_neural_rerank_promotes_semantic_match_and_falls_back(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from functions import htmp_docs_pipe as pipe

        rows = [
            ('f1', 'quy định chung về hồ sơ hành chính', 1),
            ('f2', 'hướng dẫn xử lý rác thải công nghiệp và nước thải nhà máy', 2),
        ]
        fake_resp = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {'results': [{'index': 1, 'relevance_score': 0.96}, {'index': 0, 'relevance_score': 0.08}]},
        )
        fake_client = SimpleNamespace(post=AsyncMock(return_value=fake_resp))
        with patch.object(pipe, '_http_client', return_value=fake_client):
            top = await pipe.neural_rerank('quy định bảo vệ môi trường', rows, ['bảo vệ môi trường'], [])
            self.assertEqual(top[0][0], 'f2')
            self.assertEqual(top[0][2], 2)

        # Network error falls back cleanly to lexical rerank without raising.
        failing_client = SimpleNamespace(post=AsyncMock(side_effect=RuntimeError('down')))
        with patch.object(pipe, '_http_client', return_value=failing_client):
            fallback = await pipe.neural_rerank('hồ sơ hành chính', rows, ['hồ sơ hành chính'], [])
            self.assertEqual(fallback[0][0], 'f1')

    def test_normalized_numbers_handles_thousand_separators(self):
        from functions.htmp_docs_pipe import _normalized_numbers
        ev = _normalized_numbers('Định mức là 1.000 sản phẩm; mức thưởng 20000 và 5000000 VND (7790000.0).')
        self.assertTrue(_normalized_numbers('Định mức 1000 sản phẩm.') <= ev)
        self.assertTrue(_normalized_numbers('1. Mức thưởng 20.000 VND\n2. Giải nhất 5.000.000 VND và 7.790.000 VND', strip_list_markers=True) <= ev)
        self.assertFalse(_normalized_numbers('Định mức 500 sản phẩm.') <= ev)

    def test_escape_preserves_document_codes_and_avoids_katex_delimiters(self):
        from functions.htmp_docs_pipe import escape
        text = 'Bảo trì máy ép nhựa (MQT-ME.01.08) và khuôn (HQT-PE.01.03 - HQT-PE.01.09).'
        escaped = escape(text)
        self.assertIn('(MQT-ME.01.08)', escaped)
        self.assertNotIn(r'\(', escaped)
        self.assertNotIn(r'\)', escaped)
        self.assertNotIn(r'\.', escaped)
        self.assertNotIn(r'\-', escaped)

    def test_blocks_snaps_to_word_boundaries(self):
        from functions.htmp_docs_pipe import blocks
        body = ' '.join(f'tài_liệu_{i:03d}' for i in range(120))
        chunks = list(blocks(body))
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertIn(chunk, body)
            first_word = chunk.split()[0]
            last_word = chunk.split()[-1]
            self.assertTrue(first_word.startswith('tài_liệu_'), f'Cut start: {first_word}')
            self.assertEqual(len(last_word), len('tài_liệu_000'), f'Cut end: {last_word}')

    def test_sanitize_answer_preserves_bullets_bold_and_blocks_injection(self):
        from functions.htmp_docs_pipe import sanitize_answer
        raw = "**Bảo trì thiết bị:**\n- Máy ép nhựa (MQT-ME.01.08)\n- Xem ![img](x) <script>alert(1)</script> $x$"
        clean = sanitize_answer(raw)
        self.assertIn("**Bảo trì thiết bị:**\n- Máy ép nhựa (MQT-ME.01.08)", clean)
        self.assertNotIn("![img](x)", clean)
        self.assertNotIn("<script>", clean)
        self.assertNotIn(" $x$", clean)

    async def test_select_answer_renders_structured_summary_and_collapsible_evidence(self):
        from unittest.mock import AsyncMock, patch
        from functions import htmp_docs_pipe as pipe

        passages = [('QT-ME.01.docx', 'Bảo dưỡng máy ép nhựa theo biểu mẫu MQT-ME.01.08.', 'fid-1', 2)]
        fake_json = '{"ids":[0],"answer":"**Bảo trì máy ép nhựa:**\\n- Thực hiện theo biểu mẫu (MQT-ME.01.08)."}'
        with patch.object(pipe, 'generate', new=AsyncMock(return_value=fake_json)):
            out = await pipe.select_answer('Bảo trì máy ép nhựa?', passages, ['bảo trì'], 'u1', None, [])
        self.assertIn('**Bảo trì máy ép nhựa:**\n- Thực hiện theo biểu mẫu (MQT-ME.01.08).', out)
        self.assertIn('**Nguồn tham khảo**\n- [QT-ME.01.docx · trang 3](/api/v1/files/fid-1/content)', out)
        self.assertIn('<details>\n<summary>Xem dẫn chứng gốc (1 đoạn)</summary>', out)
        self.assertIn('**Dẫn chứng**', out)
        self.assertIn('> Bảo dưỡng máy ép nhựa theo biểu mẫu MQT-ME.01.08.\n\n**Nguồn** · [QT-ME.01.docx · trang 3](/api/v1/files/fid-1/content)', out)


class DocsScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_catalog_only_reads_granted_collections(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from functions.htmp_docs_pipe import authorized_catalog

        knowledge = SimpleNamespace(get_knowledge_bases=AsyncMock(return_value=[
            SimpleNamespace(id="own", user_id="u"), SimpleNamespace(id="shared", user_id="v"),
            SimpleNamespace(id="other", user_id="v")]))
        grants = SimpleNamespace(has_access=AsyncMock(side_effect=[True, False]))
        with patch("functions.htmp_docs_pipe.scoped_metadata", return_value=[
            ("a", "h", 7, "Report.pdf", None), ("b", "g", 8, "old.docx", "Name.docx")
        ]) as read:
            ids, scope, names = await authorized_catalog("u", "Report.pdf và name.docx", knowledge, grants)
            read.assert_called_once_with(["own", "shared"])
            self.assertEqual(ids, ["own", "shared"])
            self.assertEqual(scope, {"a": ("h", 7), "b": ("g", 8)})
            self.assertEqual(names, {"a": "Report.pdf", "b": "Name.docx"})
            grants.has_access = AsyncMock(return_value=False)
            self.assertEqual(await authorized_catalog("x", "Report.pdf", knowledge, grants), ([], {}, {}))
            read.assert_called_once()

    def test_projection_scoped_and_no_body(self):
        import sqlite3
        from unittest.mock import patch
        from functions.htmp_docs_pipe import scoped_metadata

        db = sqlite3.connect(":memory:")
        db.executescript("""
            create table knowledge_file(knowledge_id, file_id);
            create table file(id,hash,updated_at,filename,meta);
            insert into knowledge_file values ('one','a'),('two','b');
            insert into file values ('a','h',1,'a.pdf','{"name":"foo"}'),('b','h',1,'b.pdf',null);
        """)
        with patch("sqlite3.connect", return_value=db):
            self.assertEqual(scoped_metadata(["one"]), [("a", "h", 1, "a.pdf", "foo")])

    async def test_display_numbers_do_not_support_claims_or_partial_comparison(self):
        from unittest.mock import AsyncMock, patch
        from functions.htmp_docs_pipe import select_answer
        rows = [("a.pdf", "Cần phê duyệt", "a", 6), ("b.pdf", "Có đánh giá", "b", 3)]
        with patch("functions.htmp_docs_pipe.generate", new=AsyncMock(
                return_value='{"ids":[0],"answer":"Cần 7 lần phê duyệt."}')):
            result = await select_answer("?", rows, [], "u", None, [])
            self.assertNotIn("7 lần", result)
            self.assertIn("trang 7", result)
            result = await select_answer("?", rows, [], "u", None, [], compared=["a", "b"])
            self.assertIn("Chưa đủ", result)

    def test_normalized_numbers_handles_leading_zeros_decimals_and_bold_lists(self):
        from functions.htmp_docs_pipe import _normalized_numbers
        ev = _normalized_numbers("Ban hành 01/05/2025, hệ số 1.50, định mức 05 ngày.")
        self.assertTrue(_normalized_numbers("**1.** Hiệu lực 1/5/2025\n- 2. Hệ số 1,5 trong 5 ngày.", strip_list_markers=True) <= ev)
        self.assertFalse(_normalized_numbers("Hệ số 1,55 trong 5 ngày.", strip_list_markers=True) <= ev)

    async def test_filename_code_supports_summary_while_page_number_does_not(self):
        from unittest.mock import AsyncMock, patch
        from functions.htmp_docs_pipe import select_answer
        rows = [("MQT-ME.01.08.docx", "Kiểm tra định kỳ máy ép nhựa.", "fid-99", 8)]
        with patch("functions.htmp_docs_pipe.generate", new=AsyncMock(
                return_value='{"ids":[0],"answer":"Áp dụng theo biểu mẫu MQT-ME.01.08 để kiểm tra máy ép nhựa."}')):
            result = await select_answer("Biểu mẫu nào?", rows, [], "u", None, [])
            self.assertIn("Áp dụng theo biểu mẫu MQT-ME.01.08", result)
            self.assertIn("<details>", result)

    def test_previous_ids_handles_short_drilldown_without_hijacking_new_topic(self):
        from functions.htmp_docs_pipe import previous_ids
        msgs = [dict(role="assistant", content="[x](/api/v1/files/x/content)"), {}]
        self.assertEqual(previous_ids(msgs, "Chi tiết biểu mẫu áp dụng là gì?", {"x"}), ["x"])
        self.assertEqual(previous_ids(msgs, "Quy trình nhập kho có gì?", {"x"}), [])
