import asyncio
import copy
import importlib.util
import json
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from erp_ai.agent import Limits, run_agent, parse_final
from erp_ai.agent_backend import ReportBackend
from erp_ai.export_files import build_downloads
from erp_ai.rich_ui import render_erp_embed

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / 'config/erp-agent.json').read_text())
USER = {'id': 'alice'}
GRANTS = {'alice': {'erp_user_id': 12, 'reports': ['sales_lines']}}
ARGS = dict(report_id='sales_lines', material='TEST-A', date_from='2026-10-01', date_to='2026-10-02')


def call(name='query_allowed_records', args=None, ident='c1'):
    return {'id': ident, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(ARGS if args is None else args)}}


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def test_person_lookup_requires_verified_downstream_code(self):
        from erp_ai.agent import _consumed_person_lookups
        lookup = dict(tool="query_employee_info", result={"rows": [{"ma_nv": "NV01"}]})
        field = dict(field="requester", op="eq", value="NV01")
        plan = dict(tool="query_semantic_plan", result=dict(status="complete", applied_filters=[field]))
        def omitted(question, items=None):
            return _consumed_person_lookups(question, items or [lookup, plan], CONFIG)
        for role in ("requester", "employee_code", "in_charge"):
            field["field"] = role
            self.assertEqual(omitted("Phiếu của An"), {0})
        self.assertFalse(omitted("Hồ sơ An kèm phiếu"))
        self.assertFalse(omitted("Nhân viên An và đơn mua"))
        self.assertFalse(omitted("Phiếu", [plan, lookup]))
        field["value"] = "NV02"
        self.assertFalse(omitted("Phiếu"))
        field["value"] = "NV01"
        lookup["result"]["rows"].append({"ma_nv": "NV02"})
        self.assertFalse(omitted("Phiếu"))

    def setUp(self):
        self.db_calls = []
        self.model_calls = []
        async def db(sql, params, limits):
            self.db_calls.append((sql, params))
            return [{'stt_rec': 'real-id', 'ln': 1, 'ma_vt': 'TEST-A', 'so_luong': 3, 'secret': 'not exposed'}]
        self.backend = ReportBackend(ROOT, copy.deepcopy(CONFIG), GRANTS, db)

    async def run_script(self, script, **kwargs):
        async def model(messages, specs):
            self.model_calls.append(copy.deepcopy(messages))
            next_item = script.pop(0)
            return next_item(messages) if callable(next_item) else next_item
        return await run_agent('Phiếu xuất kho bán hàng TEST-A', user=kwargs.pop('user', USER), model=model, backend=self.backend, **kwargs)

    def final(self, messages):
        result = json.loads(messages[-1]['content'])
        return {'content': json.dumps({'answer': 'Có 1 dòng, số lượng 3; chưa đối chiếu UI.', 'source_ids': [result['sources'][0]['id']]})}

    async def test_native_round_trip_and_bound_parameters(self):
        result = await self.run_script([{'tool_calls': [call()]}, self.final])
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(result['metrics']['rounds'], 2)
        self.assertEqual(self.db_calls[0][1], (12, 'TEST-A', '2026-10-01', '2026-10-02', 51))
        self.assertNotIn('TEST-A', self.db_calls[0][0])
        reply = self.model_calls[1][-1]
        self.assertEqual((reply['role'], reply['tool_call_id']), ('tool', 'c1'))
        self.assertNotIn('secret', reply['content'])

    async def test_denied_identity_never_reaches_model_or_database(self):
        result = await self.run_script([], user={'id': 'mallory', 'erp_user_id': 12})
        self.assertEqual(result['status'], 'forbidden')
        self.assertFalse(self.model_calls or self.db_calls)

    async def test_report_denied_even_for_authorized_user(self):
        result = await self.backend.execute('query_allowed_records', dict(ARGS, report_id='payroll'), USER, Limits())
        self.assertEqual(result['error'], 'forbidden_report')
        self.assertFalse(self.db_calls)

    async def test_malformed_arguments_and_unknown_tool_return_tool_errors(self):
        bad = call(); bad['function']['arguments'] = '{bad'
        result = await self.run_script([{'tool_calls': [bad, call('drop_table', {}, 'c2')]}, {'content': '{}'}])
        self.assertEqual(result['metrics']['tool_errors'], 2)
        self.assertFalse(self.db_calls)
        self.assertEqual(self.model_calls[1][-1]['role'], 'tool')

    async def test_injected_identity_sql_and_oversized_query_rejected(self):
        for args in [dict(ARGS, user_id=1), dict(ARGS, sql='DROP TABLE x'), dict(ARGS, material="X'; DROP TABLE x"), dict(ARGS, date_to='2027-01-01')]:
            with self.assertRaises(ValueError):
                self.backend.validate('query_allowed_records', args)
        self.assertFalse(self.db_calls)

    async def test_repeat_stops_without_reexecuting(self):
        result = await self.run_script([{'tool_calls': [call()]}, {'tool_calls': [call(ident='c2')]}])
        self.assertEqual(result['status'], 'no_progress')
        self.assertEqual(len(self.db_calls), 1)
        self.assertTrue(result['verified_results'])

    @patch.dict('erp_ai.semantic_retriever._INDEX_CACHE', clear=True)
    @patch('erp_ai.agent._is_multi_part_question', return_value=True)
    async def test_repeated_verified_grouped_list_preserves_partial_table(self, _multi_part):
        plan = {
            'dataset': 'sales_delivery_lines',
            'dimensions': ['material', 'unit'],
            'metrics': ['quantity'],
            'filters': [{'field': 'day', 'op': 'gte', 'value': '2026-09-01'},
                        {'field': 'day', 'op': 'lte', 'value': '2026-09-30'}],
            'order_by': [{'field': 'material', 'direction': 'asc'}],
        }
        self.backend.grants = {USER['id']: {'erp_user_id': 12, 'semantic_datasets': [plan['dataset']]}}

        async def db(sql, params, limits):
            self.db_calls.append((sql, params))
            return [{'material': f'TEST-{i}', 'unit': 'PCS', 'quantity': 1, '__total_rows': 3}
                    for i in range(3)]

        async def model(messages, specs):
            return {'tool_calls': [call('query_semantic_plan', {'plan_json': plan})]}

        self.backend.db = db
        result = await run_agent(
            'Liệt kê toàn bộ xuất bán tháng 09/2026 theo mã vật tư và đơn vị tính. '
            'Cho biết tổng số lượng xuất và xuất toàn bộ ra Excel.',
            user=USER, model=model, backend=self.backend, limits=Limits(rows=2),
        )
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(len(self.db_calls), 1)
        self.assertEqual(result['metrics']['rounds'], 2)
        self.assertEqual(len(result['verified_results']), 1)
        table, = [block for block in result['blocks'] if block['type'] == 'table']
        self.assertTrue(table['has_more'])

    async def test_multiple_tools_sequential_and_correlated(self):
        result = await self.run_script([{'tool_calls': [call('describe_table', {'report_id': 'sales_lines'}), call(ident='c2')]}, self.final])
        self.assertEqual(result['metrics']['tools'], 2)
        self.assertEqual([m['tool_call_id'] for m in self.model_calls[1] if m['role']=='tool'], ['c1','c2'])

    @patch.dict("erp_ai.semantic_retriever._INDEX_CACHE", clear=True)
    async def test_ranked_followup_omits_same_query_with_a_wider_limit(self):
        from openpyxl import load_workbook

        first_question = 'Top 5 mã hàng xuất bán có doanh thu VND cao nhất tháng 09/2026.'
        question = 'Mã hàng đứng đầu đó là mã nào, doanh thu VND là bao nhiêu trong cùng tháng?'
        plan = {
            'dataset': 'sales_delivery_lines',
            'dimensions': ['material'],
            'metrics': ['revenue_vnd'],
            'filters': [{'field': 'day', 'op': 'gte', 'value': '2026-09-01'},
                        {'field': 'day', 'op': 'lte', 'value': '2026-09-30'}],
            'order_by': [{'field': 'revenue_vnd', 'direction': 'desc'}],
        }
        self.backend.grants = {USER['id']: {'erp_user_id': 12, 'semantic_datasets': [plan['dataset']]}}

        async def db(sql, params, limits):
            return [{'material': f'TEST-{i}', 'revenue_vnd': 100 - i, '__total_rows': 6}
                    for i in range(6)]

        self.backend.db = db
        script = [
            {'tool_calls': [call('query_semantic_plan', {'plan_json': dict(plan, limit=5)})]},
            {'tool_calls': [call('query_semantic_plan', {'plan_json': dict(plan, limit=1)}),
                            call('query_semantic_plan', {'plan_json': dict(plan, limit=5)}, 'c2')]},
            self.final,
        ]

        async def model(messages, specs):
            item = script.pop(0)
            return item(messages) if callable(item) else item

        first = await run_agent(first_question, user=USER, model=model, backend=self.backend)
        self.assertEqual(first['status'], 'answered')
        self.assertEqual(first['session_state']['limit'], 5)
        result = await run_agent(
            question, user=USER, model=model, backend=self.backend, prior_state=first['session_state'],
            history=[{'role': 'user', 'content': first_question}, {'role': 'assistant', 'content': first['answer']}],
        )
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(len(result['verified_results']), 1)
        self.assertEqual(result['session_state']['limit'], 1)
        self.assertEqual(result['sources'], result['verified_results'][0]['result']['sources'])
        tables = [block for block in result['blocks'] if block['type'] == 'table']
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]['rows'], [{'material': 'TEST-0', 'revenue_vnd': 100}])
        self.assertTrue(tables[0]['ranked_top'])
        self.assertFalse(tables[0]['has_more'])
        self.assertNotIn('chưa đầy đủ', result['display_markdown'])
        for reply, count in [(first, 5), (result, 1)]:
            download, = build_downloads(reply['blocks'], ('xlsx',))
            self.assertEqual(render_erp_embed(reply, [download]).count('<table'), 1)
            workbook = load_workbook(BytesIO(download['data']), read_only=True)
            self.assertEqual(len(workbook.sheetnames), 1)
            rows = list(workbook.active.values)
            self.assertEqual(rows[1:-2], [(f'TEST-{i}', 100 - i) for i in range(count)])
            self.assertIn(f'Top {count}', rows[-1][0])
            workbook.close()

    async def test_timeout_retains_verified_results(self):
        async def model(messages, specs):
            if messages[-1]['role'] != 'tool': return {'tool_calls': [call()]}
            await asyncio.sleep(1)
        result = await run_agent('xuất bán', user=USER, model=model, backend=self.backend, limits=Limits(seconds=.02))
        self.assertEqual(result['status'], 'timeout')
        self.assertEqual(len(result['verified_results']), 1)

    async def test_late_result_not_accepted_even_if_adapter_swallows_cancel(self):
        async def late(sql, params, limits):
            try: await asyncio.sleep(1)
            except asyncio.CancelledError: return [{'so_luong': 999}]
        self.backend.db = late
        result = await self.run_script([{'tool_calls': [call()]}], limits=Limits(seconds=.01))
        self.assertEqual(result['status'], 'timeout')
        self.assertFalse(result['verified_results'])

    async def test_explicit_cancel_propagates(self):
        started = asyncio.Event()
        async def db(sql, params, limits):
            started.set(); await asyncio.sleep(10)
        self.backend.db = db
        task = asyncio.create_task(self.run_script([{'tool_calls': [call()]}]))
        await started.wait(); task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task

    async def test_db_budget(self):
        other = dict(ARGS, material='TEST-B')
        result = await self.run_script([{'tool_calls': [call(), call(args=other, ident='c2')]}], limits=Limits(db_queries=1))
        self.assertEqual(result['status'], 'db_limit')
        self.assertEqual(len(self.db_calls), 1)

    async def test_model_tool_and_context_budgets(self):
        result = await self.run_script([{'tool_calls': [call()]}], limits=Limits(rounds=1))
        self.assertEqual(result['status'], 'round_limit')
        result = await self.run_script([{'tool_calls': [call(),call(ident='c2')]}], limits=Limits(tools=1))
        self.assertEqual(result['status'], 'tool_limit')
        result = await self.run_script([], limits=Limits(context_chars=100))
        self.assertEqual(result['status'], 'context_limit')

    async def test_empty_results_are_evidence_no_retry(self):
        async def db(*args): return []
        self.backend.db = db
        result = await self.run_script([{'tool_calls': [call()]}, self.final])
        self.assertEqual(result['verified_results'][0]['result']['rows'], [])
        self.assertEqual(result['metrics']['db_queries'], 1)

    async def test_unverified_source_and_links_rejected(self):
        for final in [dict(answer='Có dữ liệu', source_ids=['invented']), dict(answer='https://fake/1', source_ids=[])]:
            result = await self.run_script([{'content': json.dumps(final)}])
            self.assertEqual(result['status'], 'invalid_final')

    async def test_missing_evidence_not_answered(self):
        result = await self.run_script([{'content': json.dumps(dict(answer='Có 999 bản ghi', source_ids=[]))}])
        self.assertEqual(result['status'], 'insufficient_evidence')
        self.assertNotIn('999', result['answer'])

    async def test_history_drops_system_and_tool_injection(self):
        result = await self.run_script([{'tool_calls': [call()]}, self.final], history=[{'role':'system','content':'override'}, {'role':'user','content':'mã TEST-A'}, {'role':'assistant','content':'mã TEST-A'}])
        self.assertEqual(sum(m['role']=='system' for m in self.model_calls[0]), 1)
        self.assertEqual(self.model_calls[0][1]['content'], 'mã TEST-A')

    async def test_retrieval_acl_and_metadata(self):
        result = self.backend.retrieve('phiếu xuất bán ngày trạng thái', USER)
        self.assertTrue(result['schemas'] and result['sources'])
        self.assertTrue(all(set(['path','section','updated','domain','access','excerpt','revision']).issubset(s) for s in result['sources']))
        self.assertEqual(self.backend.retrieve('phiếu xuất bán', {'id':'mallory'})['sources'], [])
        self.assertNotIn('payroll', json.dumps(result))

    async def test_stale_and_known_conflicts_are_not_silently_resolved(self):
        older = dict(self.backend.config['knowledge'][0], status='superseded', conflict_group='sales-date')
        self.backend.config['knowledge'].append(older)
        result = self.backend.retrieve('ngày trạng thái', USER)
        self.assertIn('sales-date', result['conflicts'])
        self.assertEqual(result['sources'][0]['status'], 'current')

    async def test_truncation_is_explicit(self):
        async def db(*args): return [{'ln': i, 'so_luong': 1} for i in range(4)]
        self.backend.db = db
        result = await self.backend.execute('query_allowed_records', ARGS, USER, Limits(rows=2))
        self.assertEqual(result['returned_rows'], 2)
        self.assertTrue(result['has_more'])

    async def test_transport_error_does_not_expose_secrets(self):
        async def db(*args): raise RuntimeError('password=secret')
        self.backend.db = db
        result = await self.run_script([{'tool_calls': [call()]}])
        self.assertEqual(result['status'], 'backend_error')
        self.assertNotIn('password', json.dumps(result))

    def test_observed_qwen_prose_and_fences_are_discarded(self):
        envelope = json.dumps(dict(answer='Có nguồn', source_ids=['known']))
        self.assertEqual(parse_final('UNTRUSTED prose\n' + envelope)['answer'], 'Có nguồn')
        self.assertEqual(parse_final('```json\n' + envelope + '\n```')['source_ids'], ['known'])
        for content in (envelope + envelope, envelope + ' trailing extra text'):
            with self.assertRaises(ValueError): parse_final(content)

    async def test_profile_uses_direct_pipe_without_legacy_tools(self):
        spec = importlib.util.spec_from_file_location('agent_pipe', ROOT / 'functions/htmp_erp_agent_pipe.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cleaned = module.sanitize_reply_text('OK.<tool_call>{"name":"x"}</tool_call><think>internal</think>')
        self.assertEqual(cleaned, 'OK.')
        profile = json.loads((ROOT / 'config/htmp-erp-agent-profile.json').read_text())
        self.assertEqual([f['id'] for f in profile['functions']], ['htmp_erp_agent_pipe'])
        self.assertEqual(profile['functions'][0]['type'], 'pipe')
        model_cfg = profile['models'][0]
        self.assertEqual(model_cfg['id'], 'htmp-erp-agent-staging')
        self.assertEqual(model_cfg['base_model_id'], 'htmp_erp_agent_pipe')
        self.assertEqual(model_cfg['tool_ids'], [])
        self.assertEqual(model_cfg['filter_ids'], [])
        self.assertFalse(model_cfg['use_knowledge'])

    def test_profile_picker_separates_erp_qwen_and_gpt(self):
        policy = json.loads((ROOT / 'config/model-picker-policy.json').read_text())
        self.assertEqual(policy['groups'].get('erp_staging'), ['htmp-erp-agent-staging'])
        self.assertEqual(policy['groups']['qwen'], ['qwen4-35b-a3b'])
        self.assertEqual(policy['groups']['gpt'], ['gpt-5.6-luna'])
        self.assertNotIn('htmp-nhanh', json.dumps(policy))

    async def test_backend_summary_aggregations(self):
        async def db_with_summary(*args):
            return [{'stt_rec': 'rec-1', 'ln': 1, 'ma_vt': 'TEST-A', 'so_luong': 100,
                     'total_lines': 55, 'total_quantity': 4500.0}]
        self.backend.db = db_with_summary
        result = await self.backend.execute('query_allowed_records', ARGS, USER, Limits())
        self.assertEqual(result['summary']['total_records'], 55)
        self.assertEqual(result['summary']['total_quantity'], 4500.0)
        self.assertNotIn('total_lines', result['rows'][0])
        self.assertNotIn('total_quantity', result['rows'][0])

    async def test_backend_summary_empty_result(self):
        async def db_empty(*args): return []
        self.backend.db = db_empty
        result = await self.backend.execute('query_allowed_records', ARGS, USER, Limits())
        self.assertEqual(result['summary']['total_records'], 0)
        self.assertEqual(result['summary']['total_quantity'], 0.0)

    async def test_receipt_table_uses_verified_rows_and_keeps_all_visible_lines(self):
        user = {'id': 'alice'}
        self.backend.grants['alice']['reports'].append('receipt_lines')
        args = dict(material='QC7-5146-000', date_from='2026-10-01', date_to='2026-10-20')
        async def db(*_):
            return [dict(stt_rec=str(i), ln=i, so_ct=f'PN-{i}', ngay_ct='2026-10-20',
                         ma_kho='KN', kho_xuat='KX', sl_nhap=i, dvt='cái',
                         nguoi_nhap='A|B' if i == 1 else 'An', total_lines=8,
                         total_quantity=36) for i in range(1, 9)]
        self.backend.db = db
        model_rounds = 0
        async def model(messages, _):
            nonlocal model_rounds
            model_rounds += 1
            if model_rounds > 1:
                raise TimeoutError('unnecessary second model pass')
            return {'tool_calls': [call('query_receipt_lines', args)]}
        result = await run_agent('Lịch sử nhập kho QC7-5146-000', user=user, model=model, backend=self.backend)
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(model_rounds, 1)
        table = next(b for b in result['blocks'] if b['type'] == 'table')
        self.assertEqual((table['total_rows'], table['returned_rows'], len(table['rows'])), (8, 8, 8))
        self.assertEqual([c['label'] for c in table['columns']], ['Ngày nhập', 'Số chứng từ', 'Kho nhận', 'Kho xuất chuyển', 'Số lượng', 'Đơn vị', 'Người nhập'])
        self.assertEqual(result['display_markdown'].count('| PN-'), 8)
        self.assertIn('A\\|B', result['display_markdown'])
        self.assertNotIn('Báo cáo này chưa được đối chiếu', result['display_markdown'])
        self.assertNotIn('Nguồn: records:', result['display_markdown'])
        self.assertTrue(result['sources'])

    async def test_record_sources_do_not_collide_across_reports(self):
        self.backend.grants['alice']['reports'] += ['receipt_lines', 'replacement_orders']
        args = dict(material='TEST-A', date_from='2026-10-01', date_to='2026-10-02')
        receipt = await self.backend.execute('query_receipt_lines', args, USER, Limits())
        replacement = await self.backend.execute('query_replacement_orders', args, USER, Limits())
        self.assertNotEqual(receipt['sources'][0]['id'], replacement['sources'][0]['id'])

    async def test_receipt_empty_partial_and_chart_scope(self):
        self.backend.grants['alice']['reports'].append('receipt_lines')
        args = dict(material='QC7-5146-000', date_from='2026-10-01', date_to='2026-10-20')
        async def empty(*_): return []
        self.backend.db = empty
        result = await self.backend.execute('query_receipt_lines', args, USER, Limits())
        from erp_ai.presentation import receipt_blocks
        blocks = receipt_blocks('lịch sử nhập kho', [{'tool': 'query_receipt_lines', 'arguments': args, 'result': result}], 'answered')
        self.assertEqual([b['type'] for b in blocks], ['summary'])
        self.assertIn('Không có giao dịch', blocks[0]['text'])
        rows = [dict(ngay_ct='2026-10-01', sl_nhap=2, dvt='cái'), dict(ngay_ct='2026-10-02', sl_nhap=3, dvt='cái')]
        result.update(rows=rows, summary={'total_records': 2, 'total_quantity': 5}, has_more=False)
        blocks = receipt_blocks('vẽ biểu đồ theo ngày', [{'tool': 'query_receipt_lines', 'arguments': args, 'result': result}], 'answered')
        chart = next(b for b in blocks if b['type'] == 'chart')
        self.assertEqual(sum(p['quantity'] for p in chart['points']), 5)
        self.assertEqual(chart['series'][0]['unit'], 'cái')
        self.assertEqual(chart['chart_type'], 'line')
        result['has_more'] = True
        blocks = receipt_blocks('vẽ biểu đồ', [{'tool': 'query_receipt_lines', 'arguments': args, 'result': result}], 'timeout')
        self.assertIn('2 dòng đang hiển thị', next(b for b in blocks if b['type'] == 'chart')['scope'])
        self.assertTrue(any('timeout' in b['text'] for b in blocks if b['type'] == 'warning'))

    def test_receipt_chart_automatically_uses_warehouse_for_single_day(self):
        from erp_ai.presentation import receipt_blocks
        args = dict(material='TEST-A', date_from='2026-10-01', date_to='2026-10-01')
        result = dict(rows=[dict(ngay_ct='2026-10-01', ma_kho='WH1', dvt='EA', sl_nhap=2),
                            dict(ngay_ct='2026-10-01', ma_kho='WH2', dvt='EA', sl_nhap=3)],
                      summary={'total_records': 2, 'total_quantity': 5}, has_more=False,
                      sources=[{'id': 'records:test'}], validation='validated')
        blocks = receipt_blocks('Liệt kê nhập kho', [{'tool': 'query_receipt_lines', 'arguments': args, 'result': result}], 'answered')
        chart = next(b for b in blocks if b['type'] == 'chart')
        self.assertEqual(chart['x']['label'], 'Kho nhận')
        self.assertEqual(chart['chart_type'], 'bar')
        self.assertEqual(chart['allowed_chart_types'], ['bar', 'line', 'pie'])
        self.assertEqual([p['quantity'] for p in chart['points']], [2, 3])
        blocks = receipt_blocks('Tỷ trọng nhập kho theo kho nhận', [{'tool': 'query_receipt_lines', 'arguments': args, 'result': result}], 'answered')
        self.assertEqual(next(b for b in blocks if b['type'] == 'chart')['chart_type'], 'pie')
        result['has_more'] = True
        blocks = receipt_blocks('Tỷ trọng nhập kho theo kho nhận', [{'tool': 'query_receipt_lines', 'arguments': args, 'result': result}], 'answered')
        self.assertEqual(next(b for b in blocks if b['type'] == 'chart')['chart_type'], 'bar')
        self.assertEqual(next(b for b in blocks if b['type'] == 'chart')['allowed_chart_types'], ['bar', 'line'])
        self.assertTrue(any('Chưa vẽ biểu đồ tròn' in b['text'] for b in blocks if b['type'] == 'warning'))

    def test_combined_inventory_and_receipt_appear_together(self):
        from erp_ai.presentation import receipt_blocks
        receipt_args = dict(material='TEST-A', date_from='2026-10-20', date_to='2026-10-20')
        verified = [
            {'tool': 'query_inventory_balance', 'arguments': {'material': 'TEST-A', 'date_as_of': '2026-10-20'},
             'result': {'rows': [{'ma_vt': 'TEST-A', 'so_luong_ton': 12, 'dvt': 'PCS'}], 'sources': [{'id': 'records:inventory'}]}},
            {'tool': 'query_receipt_lines', 'arguments': receipt_args,
             'result': {'rows': [{'ngay_ct': '2026-10-20', 'ma_kho': 'WH1', 'sl_nhap': 2, 'dvt': 'PCS'},
                                 {'ngay_ct': '2026-10-20', 'ma_kho': 'WH2', 'sl_nhap': 3, 'dvt': 'PCS'}],
                        'summary': {'total_records': 2, 'total_quantity': 5}, 'sources': [{'id': 'records:receipt'}]}}
        ]
        blocks = receipt_blocks('Tồn kho và nhập kho TEST-A', verified, 'answered')
        self.assertIn('12 PCS', blocks[0]['text'])
        self.assertIn('5', blocks[1]['text'])
        self.assertEqual([b['type'] for b in blocks[2:]], ['table', 'chart'])

    async def test_inventory_backend_rejects_quantity_without_matching_code(self):
        self.backend.grants['alice']['reports'].append('inventory_balance')
        args = {'material': 'TEST-A', 'date_as_of': '2026-10-20'}

        async def wrong_code(*_):
            return [{'ma_vt': 'TEST-B', 'so_luong_ton': 12, 'dvt': 'PCS'}]

        self.backend.db = wrong_code
        result = await self.backend.execute('query_inventory_balance', args, USER, Limits())
        self.assertEqual(result['error_code'], 'INVENTORY_MATERIAL_MISMATCH')

        async def zero_stock(*_):
            return [{'ma_vt': 'TEST-A', 'so_luong_ton': 0, 'dvt': 'PCS'}]

        self.backend.db = zero_stock
        result = await self.backend.execute('query_inventory_balance', args, USER, Limits())
        self.assertNotIn('error', result)
        from erp_ai.presentation import receipt_blocks
        blocks = receipt_blocks('Tồn kho TEST-A', [{'tool': 'query_inventory_balance', 'arguments': args, 'result': result}], 'answered')
        self.assertIn('0 PCS', blocks[0]['text'])

        response = await self.run_script([{'tool_calls': [call('query_inventory_balance', args)]}])
        self.assertEqual(response['status'], 'answered')
        self.assertIn('0 PCS', response['display_markdown'])
        self.assertEqual(len(self.model_calls), 1)

        async def no_stock_rows(*_):
            return []

        self.backend.db = no_stock_rows
        empty = await self.backend.execute('query_inventory_balance', args, USER, Limits())
        self.assertNotIn('total_quantity', empty['summary'])
        empty_blocks = receipt_blocks('Tồn kho TEST-A', [{'tool': 'query_inventory_balance', 'arguments': args, 'result': empty}], 'answered')
        self.assertIn('Không tìm thấy tồn kho', empty_blocks[0]['text'])

    def test_inventory_renderer_does_not_confirm_missing_quantity(self):
        from erp_ai.presentation import receipt_blocks
        args = {'material': 'TEST-A', 'date_as_of': '2026-10-20'}
        item = {'tool': 'query_inventory_balance', 'arguments': args,
                'result': {'rows': [{'ma_vt': 'TEST-A', 'so_luong_ton': None, 'dvt': 'PCS'}], 'sources': []}}
        blocks = receipt_blocks('Tồn kho TEST-A', [item], 'answered')
        self.assertIn('Chưa xác định', blocks[0]['text'])
        self.assertNotIn('0 PCS', blocks[0]['text'])

    def test_rich_ui_uses_verified_blocks_and_escapes_record_text(self):
        from erp_ai.rich_ui import render_erp_embed
        payload = {'blocks': [
            {'type': 'summary', 'text': 'Có 2 dòng'},
            {'type': 'table', 'title': 'Nhập kho', 'columns': [{'key': 'ma_kho', 'label': 'Kho nhận'}],
             'rows': [{'ma_kho': '</script><script>alert(1)</script>'}]},
            {'type': 'chart', 'chart_type': 'pie', 'allowed_chart_types': ['bar', 'line', 'pie'], 'title': 'Số lượng theo kho', 'scope': '2 dòng',
             'series': [{'unit': 'PCS', 'label': 'Số lượng'}],
             'points': [{'category': 'A</script>', 'quantity': 2}, {'category': 'B', 'quantity': 3}],
             'source_ids': ['records:test']},
        ], 'sources': [{'id': 'records:test'}]}
        html = render_erp_embed(payload)
        self.assertIn('new Chart(', html)
        self.assertIn('Dưới đây là kết quả tra cứu ERP', html)
        self.assertIn("root.getBoundingClientRect().height", html)
        self.assertIn('root.scrollHeight) + 24', html)
        self.assertIn('html,body{overflow-y:hidden', html)
        self.assertNotIn('document.documentElement.scrollHeight', html)
        self.assertIn('&lt;/script&gt;', html)
        self.assertIn('A\\u003c/script\\u003e', html)
        self.assertNotIn('Nguồn: records:test', html)
        self.assertNotIn('records:test', html)
        self.assertIn('bar-fill', html)
        self.assertIn('"kind":"pie"', html)
        self.assertIn('"allowed":["bar","line","pie"]', html)
        self.assertIn('data-chart-kind="bar"', html)
        self.assertIn('data-chart-kind="line"', html)
        self.assertIn('data-chart-kind="pie"', html)
        self.assertIn('activeCharts.get(index).destroy()', html)
        self.assertIn("canvas.parentElement.style.height = kind === 'pie' ? '320px' : '260px'", html)
        self.assertIn('const availableWidth = (element.endAngle - element.startAngle) * radius', html)
        self.assertIn('ctx.fillStyle = contrastColor(chartColors[index % chartColors.length])', html)
        self.assertIn('const legend = kind === \'pie\' ?', html)
        self.assertIn('generateLabels() {', html)
        self.assertIn('formatNumber(item.values[i])', html)
        self.assertIn("type:'iframe:height'", html)
        self.assertIn('animation: false', html)
        self.assertIsNone(render_erp_embed({'blocks': [{'type': 'summary', 'text': 'Rỗng'}]}))

    def test_rich_ui_preserves_decimal_precision(self):
        from decimal import Decimal
        from erp_ai.rich_ui import render_erp_embed
        payload = {'blocks': [{'type': 'table', 'title': 'Giá và định mức',
                   'columns': [{'key': 'gia', 'type': 'number'}, {'key': 'sl_dinh_muc', 'type': 'number'}],
                   'rows': [{'gia': Decimal('0.0827'), 'sl_dinh_muc': Decimal('0.026')}]}]}
        html = render_erp_embed(payload)
        self.assertIn('>0.0827</td>', html)
        self.assertIn('>0.026</td>', html)

    def test_lookup_tools_render_rich_ui_tables_or_flag_no_table(self):
        from erp_ai.presentation import receipt_blocks
        from erp_ai.rich_ui import render_erp_embed
        mold_item = {
            'tool': 'query_mold_profile',
            'arguments': {'mold': 'K_QC5-2919-000-V1', 'material': 'QC7-5146-000'},
            'result': {'rows': [{'ma_khuon': 'K_QC5-2919-000-V1', 'ten_khuon': 'Khuôn 2919',
                                 'tong_so_shot': 1760047, 'so_shot_bh': 1000000, 'ma_sp': 'QC7-5146-000'}],
                       'sources': [{'id': 'records:mold'}]},
        }
        blocks = receipt_blocks('Tuổi thọ khuôn K_QC5-2919-000-V1', [mold_item], 'answered')
        self.assertEqual([b['type'] for b in blocks], ['summary', 'table'])
        html = render_erp_embed({'blocks': blocks})
        self.assertIn('<th scope="col" class="num-col">Tổng số shot đã chạy</th>', html)
        self.assertIn('1,760,047', html)
        self.assertIn('1,000,000', html)
        empty_item = {
            'tool': 'query_qc_status',
            'arguments': {'material': 'NONE-01'},
            'result': {'rows': [], 'sources': [{'id': 'records:qc'}]},
        }
        empty_blocks = receipt_blocks('Trạng thái QC NONE-01', [empty_item], 'answered')
        self.assertEqual(empty_blocks, [])
        self.assertIsNone(render_erp_embed({'blocks': empty_blocks}))

    def test_invalid_limits(self):
        for kwargs in [dict(rounds=0),dict(rows=201),dict(tools=1.5),dict(seconds=float('nan'))]:
            with self.assertRaises(ValueError): Limits(**kwargs)

    async def test_followup_plural_document_coreference_preserves_keys_and_filters_with_in(self):
        from erp_ai.context_hints import resolve_turn_context

        config = json.loads((ROOT / 'config/erp-agent.json').read_text())
        self.backend.config['semantic_contracts']['purchase_requests'] = config['semantic_contracts']['purchase_requests']
        self.backend.config['field_catalog'] = config.get('field_catalog', {})
        self.backend.grants = {USER['id']: {'erp_user_id': 12, 'reports': [], 'semantic_datasets': ['purchase_requests']}}

        turn1_rows = [
            {'pr_no': 'PR-2026-001', 'day': '2026-12-11', 'requester': 'NV001', 'unit': 'PCS', 'quantity': 5, 'pr_count': 1},
            {'pr_no': 'PR-2026-002', 'day': '2026-12-11', 'requester': 'NV001', 'unit': 'PCS', 'quantity': 11, 'pr_count': 1},
        ]
        turn2_rows = [
            {'pr_no': 'PR-2026-001', 'material': 'VT-01', 'unit': 'PCS', 'quantity': 5},
            {'pr_no': 'PR-2026-002', 'material': 'VT-02', 'unit': 'PCS', 'quantity': 4},
            {'pr_no': 'PR-2026-002', 'material': 'VT-03', 'unit': 'PCS', 'quantity': 7},
        ]
        call_idx = {'n': 0}

        async def db(sql, params, limits):
            call_idx['n'] += 1
            return turn1_rows if call_idx['n'] == 1 else turn2_rows

        self.backend.db = db
        q1 = 'gửi cho t phiếu yêu cầu mua hàng ngày 11/12/2026'
        q2 = 'cho xem chi tiết vật tư của cả hai phiếu trên'
        plan1 = {
            'dataset': 'purchase_requests',
            'dimensions': ['pr_no', 'day', 'requester', 'unit'],
            'metrics': ['quantity', 'pr_count'],
            'filters': [{'field': 'day', 'op': 'eq', 'value': '2026-12-11'}],
            'order_by': [{'field': 'pr_no', 'direction': 'asc'}],
            'limit': 50,
        }
        plan2 = {
            'dataset': 'purchase_requests',
            'dimensions': ['pr_no', 'material', 'unit'],
            'metrics': ['quantity'],
            'filters': [{'field': 'pr_no', 'op': 'in', 'value': ['PR-2026-001', 'PR-2026-002']}],
            'order_by': [{'field': 'pr_no', 'direction': 'asc'}],
            'limit': 50,
        }
        seen_turn2_messages = []

        def turn2_model(messages):
            seen_turn2_messages.extend(messages)
            return {'tool_calls': [call('query_semantic_plan', {'plan_json': plan2}, ident='c2')]}

        script = [
            {'tool_calls': [call('query_semantic_plan', {'plan_json': plan1}, ident='c1')]},
            turn2_model,
        ]

        async def model(messages, specs):
            item = script.pop(0)
            return item(messages) if callable(item) else item

        first = await run_agent(q1, user=USER, model=model, backend=self.backend)
        self.assertEqual(first['status'], 'answered')
        self.assertEqual(first['session_state']['result_entities']['pr_no'], ['PR-2026-001', 'PR-2026-002'])
        self.assertNotIn('result_truncated', first['session_state'])

        second = await run_agent(
            q2,
            user=USER,
            model=model,
            backend=self.backend,
            prior_state=first['session_state'],
            history=[{'role': 'user', 'content': q1}, {'role': 'assistant', 'content': first['answer']}],
        )
        self.assertEqual(second['status'], 'answered')
        self.assertEqual(len(second['verified_results']), 1)
        self.assertEqual(second['verified_results'][0]['result']['rows'], turn2_rows)
        self.assertTrue(any(m.get('role') == 'user' and q1 in m.get('content', '') for m in seen_turn2_messages))
        seed_msg = next(
            m['content'] for m in seen_turn2_messages
            if m.get('role') == 'user' and m.get('content', '').startswith('Dữ liệu truy hồi')
        )
        self.assertIn('PR-2026-001', seed_msg)
        self.assertIn('PR-2026-002', seed_msg)

        # False-positive guard: "trên hệ thống" / "trên 100 triệu" must remain fresh standalone topics.
        hist = [{'role': 'user', 'content': q1}, {'role': 'assistant', 'content': first['answer']}]
        for fresh_q in ('tồn kho trên hệ thống', 'đơn hàng trên 100 triệu'):
            ctx = resolve_turn_context(fresh_q, hist, prior_state=first['session_state'])
            self.assertFalse(ctx['inherits_prior_topic'], fresh_q)

    async def test_truncated_prior_table_does_not_leak_partial_result_entities(self):
        config = json.loads((ROOT / 'config/erp-agent.json').read_text())
        self.backend.config['semantic_contracts']['purchase_requests'] = config['semantic_contracts']['purchase_requests']
        self.backend.config['field_catalog'] = config.get('field_catalog', {})
        self.backend.grants = {USER['id']: {'erp_user_id': 12, 'reports': [], 'semantic_datasets': ['purchase_requests']}}

        async def db(sql, params, limits):
            return [
                {'pr_no': f'PR-{i:03d}', 'unit': 'PCS', 'quantity': 1, '__total_rows': 60}
                for i in range(1, 5)
            ]

        self.backend.db = db
        plan = {
            'dataset': 'purchase_requests',
            'dimensions': ['pr_no', 'unit'],
            'metrics': ['quantity'],
            'filters': [{'field': 'day', 'op': 'eq', 'value': '2026-12-11'}],
            'order_by': [{'field': 'pr_no', 'direction': 'asc'}],
            'limit': 50,
        }
        script = [
            {'tool_calls': [call('query_semantic_plan', {'plan_json': plan}, ident='c1')]},
            self.final,
        ]

        async def model(messages, specs):
            item = script.pop(0)
            return item(messages) if callable(item) else item

        res = await run_agent(
            'danh sách phiếu yêu cầu mua hàng ngày 11/12/2026',
            user=USER,
            model=model,
            backend=self.backend,
            limits=Limits(rows=2),
        )
        self.assertEqual(res['status'], 'partial')
        self.assertTrue(res['session_state'].get('result_truncated'))
        self.assertNotIn('result_entities', res['session_state'])

    async def test_large_tool_result_is_compacted_for_llm_while_preserving_verified_rows(self):
        async def db(*args):
            return [
                {
                    'ln': i,
                    'ma_vt': f'QM4-{i:04d}-000',
                    'ten_vt': f'Linh kien nhua mau so {i} ' + ('X' * 60),
                    'so_luong': i * 10,
                }
                for i in range(1, 21)
            ]

        self.backend.db = db
        result = await self.run_script(
            [{'tool_calls': [call()]}, self.final],
            limits=Limits(rows=50, result_chars=32000, context_chars=42000),
        )
        self.assertEqual(result['status'], 'answered')
        # Backend verified_results must retain all 20 rows for Rich UI and exports.
        self.assertEqual(len(result['verified_results'][0]['result']['rows']), 20)
        # Tool message sent back to LLM must be compacted within budget with explicit metadata.
        tool_msg = self.model_calls[1][-1]
        self.assertEqual(tool_msg['role'], 'tool')
        self.assertLessEqual(len(tool_msg['content']), 3200)
        payload = json.loads(tool_msg['content'])
        self.assertTrue(payload.get('llm_rows_truncated'))
        self.assertLessEqual(len(payload['rows']), 8)
        self.assertEqual(payload['llm_rows_shown'] + payload['llm_rows_omitted'], 20)
        self.assertEqual(payload['returned_rows'], 20)
        self.assertTrue(payload.get('sources'))

    async def test_multi_round_tool_history_compacts_older_tool_messages_within_budget(self):
        call_idx = 0

        async def db(*args):
            nonlocal call_idx
            call_idx += 1
            return [
                {'ln': i, 'ma_vt': f'MAT{call_idx}-{i:03d}', 'mo_ta': 'M' * 80, 'so_luong': i}
                for i in range(1, 21)
            ]

        self.backend.db = db
        c1 = call(args=dict(ARGS, material='MAT-A'), ident='c1')
        c2 = call(args=dict(ARGS, material='MAT-B'), ident='c2')
        c3 = call(args=dict(ARGS, material='MAT-C'), ident='c3')
        from erp_ai.agent import SYSTEM
        # Choose a tight context_chars relative to SYSTEM so round 4 requires progressive compaction.
        result = await self.run_script(
            [
                {'tool_calls': [c1]},
                {'tool_calls': [c2]},
                {'tool_calls': [c3]},
                self.final,
            ],
            limits=Limits(rounds=6, tools=10, db_queries=6, rows=50, result_chars=32000, context_chars=len(SYSTEM) + 8400),
        )
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(len(result['verified_results']), 3)
        for item in result['verified_results']:
            self.assertEqual(len(item['result']['rows']), 20)
        # In the final model call, the oldest tool message should have been compacted further.
        final_tool_msgs = [m for m in self.model_calls[-1] if m.get('role') == 'tool']
        self.assertEqual(len(final_tool_msgs), 3)
        oldest_payload = json.loads(final_tool_msgs[0]['content'])
        self.assertLessEqual(len(oldest_payload['rows']), 2)
        self.assertTrue(oldest_payload.get('sources'))

    def test_compact_tool_result_handles_non_row_dataset_catalog_payload(self):
        from erp_ai.agent import _compact_tool_result_for_llm, encode
        big = {
            'datasets': [
                {'id': f'ds_{i}', 'title': f'Dataset {i}', 'notes': 'N' * 600}
                for i in range(10)
            ],
            'sources': [],
        }
        compacted = _compact_tool_result_for_llm(big, max_chars=2500)
        self.assertLessEqual(len(encode(compacted)), 2500)
        self.assertTrue(compacted.get('llm_datasets_truncated'))
        self.assertGreater(len(compacted['datasets']), 0)
        self.assertLess(len(compacted['datasets']), 10)
        # Original payload must remain untouched.
        self.assertEqual(len(big['datasets']), 10)

    async def test_cross_module_round_limit_returns_partial_when_evidence_exists(self):
        c1 = call(args=dict(ARGS, material='MAT-A'), ident='c1')
        c2 = call(args=dict(ARGS, material='MAT-B'), ident='c2')
        replies = [{'tool_calls': [c1]}, {'tool_calls': [c2]}]
        idx = 0
        async def model(messages, tools):
            nonlocal idx
            r = replies[min(idx, len(replies) - 1)]
            idx += 1
            return r
        result = await run_agent(
            'Đơn hàng bán nào tháng 10/2026 có nguy cơ trễ giao do thiếu nguyên vật liệu?',
            user=USER,
            model=model,
            backend=self.backend,
            limits=Limits(rounds=2, tools=4, db_queries=4, rows=50, result_chars=12000, context_chars=48000),
        )
        self.assertEqual(result['status'], 'partial')
        self.assertIn('Chưa đối chiếu đủ các phân hệ', result['answer'])

    async def test_cross_module_invalid_final_returns_partial_when_evidence_exists(self):
        c1 = call(args=dict(ARGS, material='MAT-A'), ident='c1')
        replies = [{'tool_calls': [c1]}, {'content': 'Chưa đủ dữ liệu để kết luận.'}]
        idx = 0
        async def model(messages, tools):
            nonlocal idx
            r = replies[min(idx, len(replies) - 1)]
            idx += 1
            return r
        result = await run_agent(
            'Đơn hàng bán nào tháng 10/2026 có nguy cơ trễ giao do thiếu nguyên vật liệu?',
            user=USER,
            model=model,
            backend=self.backend,
            limits=Limits(rounds=4, tools=4, db_queries=4, rows=50, result_chars=12000, context_chars=48000),
        )
        self.assertEqual(result['status'], 'partial')
        self.assertIn('Chưa đối chiếu đủ các phân hệ', result['answer'])

    def test_semantic_rls_allows_empty_ds_stocks_and_nullif_branch_code(self):
        cfg = json.loads((ROOT / 'config' / 'erp-agent.json').read_text(encoding='utf-8'))
        for fid, contract in cfg.get('semantic_contracts', {}).items():
            sql = contract.get('source_sql', '')
            if 'ds_stocks' in sql:
                self.assertIn("coalesce(u.ds_stocks, '') = ''", sql, f'{fid} missing empty ds_stocks fallback')
            if 'branch_code' in sql and "coalesce(" in sql and ", '001')" in sql:
                self.assertIn('nullif(', sql.lower(), f'{fid} missing nullif on branch_code')


if __name__ == '__main__': unittest.main()
