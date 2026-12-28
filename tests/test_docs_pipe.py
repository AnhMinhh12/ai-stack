import unittest
from functions.htmp_docs_pipe import render, EMPTY, DENIED, Pipe


class DocsTest(unittest.IsolatedAsyncioTestCase):
    async def test_missing_identity(self):
        self.assertEqual(await Pipe().pipe({}, {}, None), DENIED)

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
        self.assertLess(route,src.index('await compact_messages_for_request'))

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
        ev = _normalized_numbers('Định mức là 1.000 sản phẩm mỗi ca.')
        self.assertTrue(_normalized_numbers('Định mức 1000 sản phẩm.') <= ev)
        self.assertFalse(_normalized_numbers('Định mức 500 sản phẩm.') <= ev)
