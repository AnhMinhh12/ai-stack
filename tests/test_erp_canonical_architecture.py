import copy
import json
import unittest
from pathlib import Path

from erp_ai.agent import Limits, _missing_entity_datasets, run_agent
from erp_ai.agent_backend import ReportBackend
from erp_ai.context_hints import extract_context_hints
from erp_ai.presentation import receipt_blocks
from erp_ai.semantic_catalog import (
    build_3serp_table_catalog,
    build_join_graph,
    enrich_contract_from_dictionary,
    find_shared_join_keys,
    recommended_joins_for,
    validate_semantic_contracts,
)
from erp_ai.semantic_executor import execute_joined_plan
from erp_ai.semantic_model import compile_semantic_model, load_erp_config
from erp_ai.semantic_normalizer import normalize_joined_plan, normalize_semantic_plan
from erp_ai.semantic_query import PlanError, compile_joined_query, compile_query
from erp_ai.semantic_retriever import (
    catalog_documents_for_indexing,
    document_text_for_dataset,
    fuse_rrf_scores,
    rank_datasets,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/erp-agent.json").read_text())


class CanonicalArchitectureTests(unittest.IsolatedAsyncioTestCase):
    async def test_period_report_guards_the_distinct_daily_aggregate(self):
        cfg = load_erp_config(ROOT)
        dataset = "mes_oee_daily"
        report = "mes_oee_period"
        grant = {"erp_user_id": 11, "reports": [report], "semantic_datasets": [dataset]}
        backend = ReportBackend(ROOT, cfg, {"named": dict(grant), "*": dict(grant)}, db=None)
        question = "Báo cáo OEE MES theo kỳ của DUC-0002 từ 01/12/2026 đến 14/12/2026"
        plan = {
            "dataset": dataset, "dimensions": ["machine"], "metrics": ["oee_pct"],
            "filters": [
                {"field": "day", "op": "gte", "value": "2026-12-01"},
                {"field": "day", "op": "lte", "value": "2026-12-14"},
                {"field": "machine", "op": "eq", "value": "DUC-0002"},
            ],
        }
        for user, expected in (("named", "report_required"), ("other", "forbidden")):
            result = await backend.execute(
                "query_semantic_plan", plan, {"id": user}, Limits(), question=question,
            )
            self.assertEqual(result["error"], expected)
        self.assertIsNone(backend._required_report_for_datasets(
            "OEE trung bình ngày của DUC-0002", {dataset}, {"id": "named"},
        ))
        seed = {"context_hints": {
            "detected_entities": {"ma_may": "DUC-0002"},
            "recommended_datasets": [{"id": dataset, "filters": ["machine"]}],
        }}
        verified = [{"tool": "query_mes_oee_period", "arguments": {"machine": "DUC-0002"}}]
        self.assertEqual(_missing_entity_datasets(seed, verified, cfg), [])
        verified[0]["arguments"]["machine"] = "DUC-0003"
        self.assertEqual(_missing_entity_datasets(seed, verified, cfg)[0]["value"], "DUC-0002")

    def test_warehouse_report_requires_its_grain_cue(self):
        from erp_ai.semantic_request import (
            require_grouped_metric_source,
            require_semantic_request,
            requested_turn_metrics,
            requests_full_grouping,
        )

        config = load_erp_config(ROOT)
        user = {"id": "u"}
        report = "warehouse_stock_by_location"
        tool = "query_warehouse_stock_by_location"
        contracts = config["semantic_contracts"]
        backend = ReportBackend(
            ROOT, config,
            {"u": {"erp_user_id": 11, "reports": [report], "semantic_datasets": list(contracts)}},
            db=None,
        )
        previous = "Báo cáo tồn theo vị trí kho KHOTP00 từ 01/12/2026 đến 07/12/2026."
        history = [{"role": "user", "content": previous}]
        for question, turns, exposed in (
            (previous, (), True),
            ("Tổng số lượng tồn kho hiện hành tại kho KHOTP02 theo đơn vị tính là bao nhiêu?", (), False),
            ("Số dư tồn hiện tại của kho KHOTP02 theo ĐVT?", history, False),
            ("Tổng SL nhập trên sổ chi tiết kho KHOTP02 trong tháng 10/2026?", (), False),
        ):
            with self.subTest(question=question):
                tools = {spec["function"]["name"] for spec in backend.model_specs(question, turns, user)}
                self.assertEqual(tool in tools, exposed)
                self.assertIn("query_semantic_plan", tools)

        datasets = backend.semantic_datasets_for(user, include_cues=True)
        for question in (
            "Thống kê tồn kho hiện hành theo từng kho và đơn vị tính trong hệ thống lô/vị trí kho.",
            "Tổng số lượng tồn kho hiện hành tại kho KHOTP02 theo đơn vị tính là bao nhiêu?",
        ):
            with self.subTest(question=question):
                ranked = rank_datasets(
                    question, (), datasets, contracts=contracts, field_catalog=config["field_catalog"],
                )
                self.assertEqual(ranked[0][1]["id"], "inventory_stock_lots")

        question = "Thống kê tồn kho hiện hành theo từng kho và đơn vị tính trong hệ thống lô/vị trí kho."
        dataset = "inventory_stock_lots"
        self.assertTrue(requests_full_grouping(question, [contracts[dataset]], config["field_catalog"]))
        plan = {"dataset": dataset, "dimensions": ["warehouse", "unit"], "metrics": ["stock_qty"]}
        require_semantic_request(question, [plan], config)
        with self.assertRaisesRegex(PlanError, "requested_projection_not_preserved"):
            require_semantic_request(question, [{**plan, "metrics": []}], config)
        projections = backend.retrieve(question, user)["context_hints"]["requested_projection_by_dataset"]
        with self.assertRaisesRegex(PlanError, "requested_metric_source_not_preserved"):
            require_grouped_metric_source(question, {"dataset": "warehouse_stock_detail_ledger"}, projections, contracts)
        require_grouped_metric_source(question, plan, projections, contracts)
        warehouse_total = "Tổng số lượng tồn kho hiện hành tại kho KHOTP02 theo đơn vị tính là bao nhiêu?"
        self.assertEqual(
            requested_turn_metrics(
                warehouse_total,
                [(name, contracts[name]) for name in (dataset, "warehouse_requests")],
                config["field_catalog"],
            ),
            {"stock_qty": {dataset}},
        )

    def test_all_contracts_pass_invariant_validator_and_full_column_compile(self):
        contracts = CONFIG["semantic_contracts"]
        self.assertEqual(validate_semantic_contracts(contracts), [])
        for cid, contract in contracts.items():
            df = contract.get("date_field", "day")
            base_filters = (
                [{"field": df, "op": "gte", "value": "2026-10-01"},
                 {"field": df, "op": "lte", "value": "2026-10-10"}]
                if contract.get("require_bounded_date", True)
                else []
            )
            for m_name, m_def in contract["metrics"].items():
                dims = list(contract["dimensions"])[:8]
                unit_dim = m_def.get("unit_dimension")
                if unit_dim and unit_dim not in dims:
                    dims = [unit_dim, *dims[:7]]
                plan = normalize_semantic_plan(
                    {
                        "dataset": cid,
                        "dimensions": dims,
                        "metrics": [m_name],
                        "filters": list(base_filters),
                        "limit": 5,
                    },
                    contracts,
                    max_rows=50,
                )
                if m_def.get("unit_dimension") == "currency" and "currency" in contract["filters"]:
                    plan["filters"].append({"field": "currency", "op": "eq", "value": "VND"})
                compiled = compile_query(plan, contracts, {cid}, 11)
                self.assertEqual(compiled.contract_id, cid)

    def test_3serp_metadata_enrichment_links_ui_captions_and_reports(self):
        catalog = build_3serp_table_catalog()
        self.assertGreater(len(catalog), 100)
        enriched = enrich_contract_from_dictionary(
            CONFIG["semantic_contracts"]["sales_order_lines"],
            table_catalog=catalog,
        )
        self.assertIn("ph64", enriched["tables"])
        self.assertTrue(enriched["captions"] or enriched["report_titles"])

    def test_hybrid_bm25_retriever_ranks_paraphrases_and_multiclause_queries(self):
        contracts = CONFIG["semantic_contracts"]
        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in CONFIG["reports"]], "semantic_datasets": list(contracts)}},
            lambda *_: [],
        )
        datasets = backend.semantic_datasets_for({"id": "u"}, include_cues=True)

        # Multi-clause query surfaces BOTH price list and PO history + join key.
        h_price_po = extract_context_hints(
            "Giá mua của mã nhựa ABS014B hiện tại theo bảng giá nhà cung cấp là bao nhiêu và đơn PO gần nhất mua giá nào?",
            datasets=datasets,
            contracts=contracts,
        )
        recs_price_po = [d["id"] for d in h_price_po["recommended_datasets"]]
        self.assertEqual(recs_price_po[0], "purchase_prices_current")
        self.assertIn("purchase_order_lines", recs_price_po)
        self.assertTrue(any(
            {j["left"], j["right"]} == {"purchase_prices_current", "purchase_order_lines"}
            for j in h_price_po.get("available_joins", [])
        ))

        # Downtime + reason query keeps mes_downtime_lines #1 (not diluted by 'máy'/'nguyên').
        h_down = extract_context_hints(
            "Trong tháng 10/2026 máy nào dừng nhiều nhất và nguyên nhân chính là gì?",
            datasets=datasets,
            contracts=contracts,
        )
        self.assertEqual(h_down["recommended_datasets"][0]["id"], "mes_downtime_lines")

        # Paraphrased 3SERP UI phrasing without exact cues still finds target contract.
        h_cost = extract_context_hints(
            "Chiết tính giá thành báo giá theo trọng lượng sản phẩm và runner",
            datasets=datasets,
            contracts=contracts,
        )
        self.assertEqual(h_cost["recommended_datasets"][0]["id"], "sales_quotation_costings")

    async def test_semantic_join_graph_and_fanout_safe_cte_compilation(self):
        contracts = CONFIG["semantic_contracts"]
        edges = build_join_graph(contracts)
        self.assertIn("mes_downtime_lines<->mes_oee_daily", edges)
        self.assertIn("machine", edges["mes_downtime_lines<->mes_oee_daily"])

        raw_join = {
            "left": {
                "dataset": "mes_downtime_lines",
                "dimensions": ["machine"],
                "metrics": ["stop_minutes", "stop_count"],
                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
                "limit": 5,
            },
            "right": {
                "dataset": "mes_oee_daily",
                "dimensions": ["machine"],
                "metrics": ["oee_pct", "stop_minutes"],
                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
            },
            "join_on": "machine",
            "join_type": "left",
        }
        norm_join = normalize_joined_plan(raw_join, contracts, max_rows=50)
        compiled = compile_joined_query(norm_join, contracts, {"mes_downtime_lines", "mes_oee_daily"}, 11)
        self.assertIn("WITH _left AS (", compiled.sql)
        self.assertIn("LEFT JOIN _right r ON l.\"machine\" = r.\"machine\"", compiled.sql)
        self.assertEqual(compiled.parameters.count(11), 2)
        self.assertIn("left_stop_minutes", compiled.output_columns)
        self.assertIn("right_stop_minutes", compiled.output_columns)
        self.assertIn("oee_pct", compiled.output_columns)

        # Ungranted right dataset must fail closed before execution.
        with self.assertRaisesRegex(PlanError, "dataset_forbidden"):
            compile_joined_query(norm_join, contracts, {"mes_downtime_lines"}, 11)

        # LEFT JOIN allows NULL right metrics without flagging 'missing'.
        async def join_db(sql, params, limits):
            return [{
                "machine": "M-01",
                "left_stop_minutes": 120.5,
                "stop_count": 4,
                "oee_pct": None,
                "right_stop_minutes": None,
                "__total_rows": 1,
            }]

        res = await execute_joined_plan(
            norm_join,
            contracts=contracts,
            allowed_contracts={"mes_downtime_lines", "mes_oee_daily"},
            erp_user_id=11,
            db=join_db,
            limits=Limits(),
        )
        self.assertEqual(res["status"], "complete")
        blocks = receipt_blocks(
            "Top 5 máy dừng lâu nhất kèm OEE",
            [{"tool": "query_semantic_join", "arguments": norm_join, "result": res}],
            "answered",
            config=CONFIG,
        )
        self.assertEqual([b["type"] for b in blocks], ["summary", "table"])
        self.assertIn("+", blocks[1]["title"])

    async def test_wildcard_filter_stripping_and_live_distinct_value_probe(self):
        contracts = CONFIG["semantic_contracts"]
        norm = normalize_semantic_plan(
            {
                "dataset": "mes_oee_daily",
                "dimensions": ["line_group"],
                "metrics": ["oee_pct"],
                "filters": [
                    {"field": "line_group", "op": "eq", "value": "ALL"},
                    {"field": "warehouse", "op": "eq", "value": "Tất cả"},
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                ],
            },
            contracts,
            max_rows=50,
        )
        self.assertEqual([f["field"] for f in norm["filters"]], ["day", "day"])

        calls = []

        async def probe_db(sql, params, limits):
            calls.append((sql, params))
            if "AS _probe" in sql:
                return [{"val": "EP_NHUA"}, {"val": "LAP_RAP"}]
            return []

        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["mes_oee_daily"]}},
            probe_db,
        )
        res = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "mes_oee_daily",
                "dimensions": ["line_group"],
                "metrics": ["oee_pct"],
                "filters": [
                    {"field": "line_group", "op": "eq", "value": "NHOM_KHONG_TON_TAI"},
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                ],
            },
            {"id": "u"},
            Limits(),
        )
        self.assertEqual(res["status"], "empty")
        self.assertIn("EP_NHUA, LAP_RAP", res.get("hint", ""))
        self.assertEqual(len(calls), 2)

    async def test_agent_multistep_partial_continuation_and_superseded_empty_retry(self):
        contracts = CONFIG["semantic_contracts"]

        async def multi_db(sql, params, limits):
            outer_select = sql.split(" FROM ", 1)[0]
            if "AS _probe" in sql:
                return [{"val": "NHOM1"}]
            if "NHOM_SAI" in str(params):
                return []
            if "AS \"reason_name\"" in outer_select:
                return [{"reason_name": "Chờ khuôn", "stop_minutes": 420.0, "__total_rows": 1}]
            return [
                {"machine": "EP01", "stop_minutes": 500.0, "__total_rows": 8},
                {"machine": "EP02", "stop_minutes": 300.0, "__total_rows": 8},
            ]

        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["mes_downtime_lines", "mes_oee_daily"]}},
            multi_db,
        )
        round_num = 0

        async def multi_model(messages, specs):
            nonlocal round_num
            round_num += 1
            if round_num == 1:
                return {
                    "tool_calls": [{
                        "id": "c1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "mes_downtime_lines",
                                "dimensions": ["machine"],
                                "metrics": ["stop_minutes"],
                                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
                                "limit": 1,
                            }),
                        },
                    }]
                }
            if round_num == 2:
                return {
                    "tool_calls": [{
                        "id": "c2",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "mes_downtime_lines",
                                "dimensions": ["reason_name"],
                                "metrics": ["stop_minutes"],
                                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
                                "limit": 3,
                            }),
                        },
                    }]
                }
            src_ids = [s["id"] for m in messages if m["role"] == "tool" for s in json.loads(m["content"]).get("sources", [])]
            return {"content": json.dumps({"answer": "Máy EP01 dừng lâu nhất (500 phút), nguyên nhân chính là Chờ khuôn.", "source_ids": src_ids[:2]})}

        result = await run_agent(
            "Trong tháng 10/2026 máy nào dừng nhiều nhất và nguyên nhân chính là gì?",
            user={"id": "u"},
            model=multi_model,
            backend=backend,
            limits=Limits(**CONFIG["limits"]),
        )
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(result["verified_results"]), 2)
        self.assertEqual(sum(1 for b in result["blocks"] if b["type"] == "table"), 2)

        # Hinted-empty retry followed by valid result should suppress stale empty block in receipt_blocks.
        blocks = receipt_blocks(
            "OEE theo nhóm máy tháng 10/2026",
            [
                {
                    "tool": "query_semantic_plan",
                    "arguments": {"dataset": "mes_oee_daily", "dimensions": ["line_group"], "metrics": ["oee_pct"]},
                    "result": {"rows": [], "status": "empty", "hint": "Giá trị thực tế: NHOM1", "sources": [{"id": "records:e1"}]},
                },
                {
                    "tool": "query_semantic_plan",
                    "arguments": {"dataset": "mes_oee_daily", "dimensions": ["line_group"], "metrics": ["oee_pct"]},
                    "result": {"rows": [{"line_group": "NHOM1", "oee_pct": 78.4}], "status": "complete", "sources": [{"id": "records:e2"}]},
                },
            ],
            "answered",
            config=CONFIG,
        )
        self.assertEqual(sum(1 for b in blocks if b["type"] == "summary"), 1)
        self.assertNotIn("không tìm thấy dòng", blocks[0]["text"].lower())

    def test_model_specs_word_boundary_prevents_substring_false_matches(self):
        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in CONFIG["reports"]], "semantic_datasets": list(CONFIG["semantic_contracts"])}},
            lambda *_: [],
        )
        # "So sánh" should not falsely trigger a report cue via substring collision.
        specs = backend.model_specs("So sánh sản lượng tháng 10/2026", user={"id": "u"})
        names = [s["function"]["name"] for s in specs]
        self.assertNotIn("query_allowed_records", names)

        # Purchase-price query must exclude sales-price lookup tools via declarative exclude_cues.
        specs_buy = backend.model_specs("Giá mua của mã ABS014B theo bảng giá nhà cung cấp", user={"id": "u"})
        names_buy = [s["function"]["name"] for s in specs_buy]
        self.assertNotIn("query_price_list", names_buy)
        self.assertNotIn("query_sales_order_price_gaps", names_buy)

    async def test_in_operator_rejects_duplicate_eq_and_unknown_tool_redirect(self):
        from erp_ai.semantic_query import PlanError

        contracts = CONFIG["semantic_contracts"]
        # Comma-separated 'in' filter compiles to = ANY(%s) with list parameter.
        norm_in = normalize_semantic_plan(
            {
                "dataset": "mes_oee_daily",
                "dimensions": ["machine"],
                "metrics": ["oee_pct"],
                "filters": [
                    {"field": "machine", "op": "in", "value": "DUC-0065, DUC-0069"},
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                ],
            },
            contracts,
            max_rows=50,
        )
        cq = compile_query(norm_in, contracts, {"mes_oee_daily"}, 11)
        self.assertIn('"machine" = ANY(%s)', cq.sql)
        self.assertIn(["DUC-0065", "DUC-0069"], cq.parameters)

        norm_repeated = normalize_semantic_plan(
            {
                "dataset": "mes_machine_logs_and_cavity",
                "dimensions": ["event_type"],
                "metrics": ["pause_count"],
                "filters": [
                    {"field": "event_type", "op": "eq", "value": "DOI_CAVITY"},
                    {"field": "event_type", "op": "eq", "value": "TAT_DEN_THAP"},
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                ],
            },
            contracts,
            max_rows=50,
        )
        self.assertEqual([f["op"] for f in norm_repeated["filters"][:2]], ["eq", "eq"])
        with self.assertRaisesRegex(PlanError, "duplicate_filter"):
            compile_query(norm_repeated, contracts, {"mes_machine_logs_and_cavity"}, 11)

        # Unknown tool named query_<dataset_id> returns actionable redirect hint.
        async def mock_db(*_):
            return [{"po_no": "PO-1", "unit": "KG", "quantity": 10}]

        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["purchase_order_lines"]}},
            mock_db,
        )
        rounds = 0

        async def redirect_model(messages, specs):
            nonlocal rounds
            rounds += 1
            if rounds == 1:
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_purchase_order_lines", "arguments": "{}"}}]}
            if rounds == 2:
                tool_msg = json.loads(messages[-1]["content"])
                self.assertIn("purchase_order_lines", tool_msg.get("hint", ""))
                return {"tool_calls": [{"id": "c2", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({"dataset": "purchase_order_lines", "dimensions": ["po_no", "unit"], "metrics": ["quantity"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]})}}]}
            src_id = json.loads(messages[-1]["content"])["sources"][0]["id"]
            return {"content": json.dumps({"answer": "Có PO-1.", "source_ids": [src_id]})}

        res = await run_agent("PO gần nhất tháng 10/2026", user={"id": "u"}, model=redirect_model, backend=backend)
        self.assertEqual(res["status"], "answered")

    def test_semantic_model_sync_parity_and_field_catalog_presentation(self):
        loaded = load_erp_config(ROOT)
        model_raw = json.loads((ROOT / "config/erp-semantic-model.json").read_text())
        compiled_facts, field_catalog = compile_semantic_model(model_raw)
        self.assertGreater(len(field_catalog), 180)
        self.assertEqual(validate_semantic_contracts(compiled_facts), [])
        for fid, fc in compiled_facts.items():
            self.assertEqual(loaded["semantic_contracts"][fid]["dimensions"], fc["dimensions"])
            self.assertEqual(loaded["semantic_contracts"][fid]["metrics"], fc["metrics"])
            self.assertEqual(loaded["semantic_contracts"][fid]["filters"], fc["filters"])
            self.assertEqual(CONFIG["semantic_contracts"][fid]["source_sql"], fc["source_sql"])

        # Centralized field_catalog should resolve column labels cleanly even when key is custom.
        custom_cfg = copy.deepcopy(loaded)
        custom_cfg.setdefault("field_catalog", {})["qty_test_custom"] = {"label": "SL tùy biến catalog", "type": "number"}
        blocks = receipt_blocks(
            "Thống kê custom",
            [{
                "tool": "query_semantic_plan",
                "arguments": {"dataset": "mes_oee_daily", "dimensions": ["machine"], "metrics": ["oee_pct"]},
                "result": {
                    "rows": [{"machine": "DUC-01", "oee_pct": 88.5, "qty_test_custom": 42}],
                    "returned_rows": 1,
                    "has_more": False,
                    "status": "complete",
                    "contract_id": "mes_oee_daily",
                    "sources": [{"id": "records:cat1"}],
                },
            }],
            "answered",
            config=custom_cfg,
        )
        tbl = next(b for b in blocks if b["type"] == "table")
        labels = {c["key"]: c["label"] for c in tbl["columns"]}
        self.assertEqual(labels["qty_test_custom"], "SL tùy biến catalog")

    async def test_three_way_entity_join_compile_execute_and_present(self):
        contracts = CONFIG["semantic_contracts"]
        raw_join = {
            "left": {
                "dataset": "mes_downtime_lines",
                "dimensions": ["machine"],
                "metrics": ["stop_minutes"],
                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
                "limit": 5,
            },
            "right": {
                "dataset": "mes_production_output",
                "dimensions": ["machine", "unit"],
                "metrics": ["complete_qty"],
                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
            },
            "extra_legs": [{
                "dataset": "mes_oee_daily",
                "dimensions": ["machine"],
                "metrics": ["oee_pct"],
                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
            }],
            "join_on": "machine",
            "join_type": "left",
        }
        norm = normalize_joined_plan(raw_join, contracts, max_rows=50)
        self.assertEqual(len(norm["extra_legs"]), 1)
        compiled = compile_joined_query(norm, contracts, {"mes_downtime_lines", "mes_production_output", "mes_oee_daily"}, 11)
        self.assertIn("WITH _leg0 AS (", compiled.sql)
        self.assertIn("LEFT JOIN _leg1 l1 ON l0.\"machine\" = l1.\"machine\"", compiled.sql)
        self.assertIn("LEFT JOIN _leg2 l2 ON l0.\"machine\" = l2.\"machine\"", compiled.sql)
        self.assertEqual(compiled.output_columns, ("machine", "unit", "stop_minutes", "complete_qty", "oee_pct"))

        async def mock_db(sql, params, limits):
            return [{"machine": "DUC-0065", "unit": "PCS", "stop_minutes": 180.0, "complete_qty": 12500, "oee_pct": 91.2, "__total_rows": 1}]

        res = await execute_joined_plan(
            norm,
            contracts=contracts,
            allowed_contracts={"mes_downtime_lines", "mes_production_output", "mes_oee_daily"},
            erp_user_id=11,
            db=mock_db,
            limits=Limits(),
        )
        self.assertEqual(res["status"], "complete")
        blocks = receipt_blocks(
            "Top 5 máy dừng kèm sản lượng và OEE",
            [{"tool": "query_semantic_join", "arguments": norm, "result": res}],
            "answered",
            config=CONFIG,
        )
        tbl = next(b for b in blocks if b["type"] == "table")
        self.assertEqual(len([c for c in tbl["columns"] if c["key"] in ("machine", "stop_minutes", "complete_qty", "oee_pct")]), 4)
        self.assertIn("dừng máy", tbl["title"].lower())
        self.assertIn("oee", tbl["title"].lower())

        # Colliding metrics across 3 legs disambiguate via leg0_/leg1_/leg2_.
        collide_join = normalize_joined_plan({
            "left": {"dataset": "sales_order_lines", "dimensions": ["material"], "metrics": ["quantity"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]},
            "right": {"dataset": "sales_delivery_lines", "dimensions": ["material"], "metrics": ["quantity"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]},
            "extra_legs": [{"dataset": "purchase_order_lines", "dimensions": ["material"], "metrics": ["quantity"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]}],
            "join_on": "material",
        }, contracts)
        cq_col = compile_joined_query(collide_join, contracts, {"sales_order_lines", "sales_delivery_lines", "purchase_order_lines"}, 11)
        self.assertEqual(
            cq_col.output_columns,
            ("material", "unit", "leg1_unit", "leg2_unit", "leg0_quantity", "leg1_quantity", "leg2_quantity"),
        )

    async def test_dataset_forbidden_returns_suggestions_and_entity_gating(self):
        backend = ReportBackend.from_root(
            ROOT,
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in CONFIG["reports"]], "semantic_datasets": list(CONFIG["semantic_contracts"])}},
            lambda *_: [],
        )
        # No material entity -> single-material lookup tools stay gated out, preventing misrouting.
        specs_no_entity = backend.model_specs("Top 5 kho đang tồn nhiều lô hàng nhất hiện nay", user={"id": "u"})
        names_no_ent = [s["function"]["name"] for s in specs_no_entity]
        self.assertNotIn("query_inventory_by_warehouse", names_no_ent)
        self.assertNotIn("query_inventory_balance", names_no_ent)
        self.assertNotIn("query_sales_orders", names_no_ent)

        # With explicit material code QC7-5146-000 -> warehouse lookup tool appears cleanly.
        specs_with_mat = backend.model_specs("Tồn kho của mã QC7-5146-000 ở từng kho ngày 20/10/2026", user={"id": "u"})
        self.assertIn("query_inventory_by_warehouse", [s["function"]["name"] for s in specs_with_mat])

        # Hallucinating a report ID into query_semantic_plan returns disambiguation hint + valid suggested_datasets.
        err = await backend.execute(
            "query_semantic_plan",
            {"dataset": "inventory_by_warehouse", "dimensions": ["warehouse"], "metrics": ["stock_qty"]},
            {"id": "u"},
            Limits(),
        )
        self.assertEqual(err["error"], "invalid_semantic_plan")
        self.assertEqual(err["error_code"], "dataset_forbidden")
        self.assertIn("inventory_by_warehouse", err.get("hint", ""))
        sugg_ids = [d["id"] for d in err.get("suggested_datasets", [])]
        self.assertTrue(any("stock" in i or "warehouse" in i or "inventory" in i for i in sugg_ids))

    def test_hybrid_retriever_qdrant_rrf_fusion_and_catalog_docs(self):
        docs = catalog_documents_for_indexing(CONFIG)
        self.assertGreaterEqual(len(docs), 62)
        sample_doc = next(d for d in docs if d["dataset_id"] == "purchase_delivery_schedules")
        self.assertIn("ctkhnh", sample_doc["text"])
        self.assertIn("Trường dữ liệu", sample_doc["text"])

        rrf = fuse_rrf_scores(["a", "b"], ["b", "c"])
        self.assertAlmostEqual(rrf["b"], (1.0 / 62.0) + (1.0 / 61.0), places=6)
        self.assertGreater(rrf["b"], rrf["a"])

        datasets = [{"id": k, "title": v.get("title", k), "dimensions": list(v.get("dimensions", ())), "metrics": list(v.get("metrics", ())), "filters": list(v.get("filters", ()))} for k, v in CONFIG["semantic_contracts"].items() if v.get("status") == "approved"]
        paraphrase_q = "đối tác hay chậm so với hẹn ban đầu"
        baseline = rank_datasets(paraphrase_q, datasets=datasets, contracts=CONFIG["semantic_contracts"], vector_hits=[])
        boosted = rank_datasets(
            paraphrase_q,
            datasets=datasets,
            contracts=CONFIG["semantic_contracts"],
            vector_hits=["purchase_delivery_schedules"],
        )
        base_score = dict((ds["id"], sc) for sc, ds in baseline)["purchase_delivery_schedules"]
        boost_score = dict((ds["id"], sc) for sc, ds in boosted)["purchase_delivery_schedules"]
        self.assertGreater(boost_score, base_score)
        self.assertEqual(boosted[0][1]["id"], "purchase_delivery_schedules")

        ranked = rank_datasets(
            "nhà cung cấp nào hay trễ hẹn giao",
            datasets=datasets,
            contracts=CONFIG["semantic_contracts"],
            vector_hits=["purchase_delivery_schedules", "purchase_order_lines"],
        )
        top_ids = [ds["id"] for _, ds in ranked[:5]]
        self.assertIn("purchase_delivery_schedules", top_ids[:2])

    async def test_restricted_warehouse_datasets_require_a_named_grant(self):
        stocktake = "warehouse_stocktake_lines"
        locations = "warehouse_location_master"
        regular = "inventory_stock_lots"
        backend = ReportBackend.from_root(ROOT, {
            "*": {"erp_user_id": 11, "reports": [], "semantic_datasets": [regular, stocktake, locations]},
            "stockkeeper": {"erp_user_id": 12, "reports": [], "semantic_datasets": [stocktake, locations]},
        }, None)

        self.assertEqual(backend.grant({"id": "unmapped"})["semantic_datasets"], [regular])
        self.assertEqual(backend.grant({"id": "stockkeeper"})["semantic_datasets"], [stocktake, locations])
        response = await backend.execute(
            "query_semantic_plan", {"dataset": stocktake}, {"id": "unmapped"}, Limits()
        )
        self.assertEqual(response["error_code"], "dataset_forbidden")

    async def test_all_facts_in_semantic_model_and_multi_dim_guard_and_grant_profiles(self):
        model_raw = json.loads((ROOT / "config/erp-semantic-model.json").read_text())
        self.assertEqual(len(model_raw["facts"]), 69)
        compiled_facts, _ = compile_semantic_model(model_raw)
        self.assertEqual(set(compiled_facts), {k for k, v in CONFIG["semantic_contracts"].items() if v.get("status") == "approved"})

        # Multi-dimension limit<=3 with truncation emits a statistical ranking hint; single-dim does not.
        async def mock_multi_dim_db(*_):
            return [
                {"machine": "DUC-0069", "reason_name": "Ve sinh", "stop_minutes": 11616, "__total_rows": 3553},
                {"machine": "DUC-0065", "reason_name": "Sua khuon", "stop_minutes": 9000, "__total_rows": 3553},
            ]

        backend = ReportBackend.from_root(
            ROOT,
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["mes_downtime_lines"]}},
            mock_multi_dim_db,
        )
        res_multi = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "mes_downtime_lines",
                "dimensions": ["machine", "reason_name"],
                "metrics": ["stop_minutes"],
                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
                "order_by": [{"field": "stop_minutes", "direction": "desc"}],
                "limit": 1,
            },
            {"id": "u"},
            Limits(),
        )
        self.assertIn("CẢNH BÁO TỔ HỢP CHIỀU", res_multi.get("hint", ""))

        res_single = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "mes_downtime_lines",
                "dimensions": ["machine"],
                "metrics": ["stop_minutes"],
                "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
                "order_by": [{"field": "stop_minutes", "direction": "desc"}],
                "limit": 1,
            },
            {"id": "u"},
            Limits(),
        )
        self.assertNotIn("hint", res_single)

        # Grant role profiles cover valid IDs and separate domain boundaries.
        from scripts.generate_erp_grants import compile_user_grants, validate_grant_profiles

        profiles = json.loads((ROOT / "config/erp-grant-profiles.json").read_text())
        self.assertEqual(validate_grant_profiles(CONFIG, profiles), [])
        compiled_grants = compile_user_grants(
            [{"email": "Sales.User@htmp.invalid", "erp_user_id": 42, "roles": "sales"}],
            config=CONFIG,
            profiles=profiles,
        )
        sales_grant = compiled_grants["sales.user@htmp.invalid"]
        self.assertEqual(sales_grant["erp_user_id"], 42)
        self.assertIn("sales_order_lines", sales_grant["semantic_datasets"])
        self.assertNotIn("gl_account_movements", sales_grant["semantic_datasets"])

    def test_runtime_grant_check_rejects_shared_fallback_and_invalid_assets(self):
        from scripts.generate_erp_grants import check_runtime_grants

        self.assertEqual(check_runtime_grants("{}", CONFIG)["reason"], "shared_fallback_active")
        self.assertEqual(check_runtime_grants('{"*": {}}', CONFIG)["reason"], "wildcard_grant")
        raw = {"user-demo": {"erp_user_id": 42, "semantic_datasets": ["sales_order_lines"]}}
        self.assertEqual(check_runtime_grants(json.dumps(raw), CONFIG), {
            "status": "configured", "principal_count": 1, "erp_identity_count": 1,
        })
        raw["user-demo"]["semantic_datasets"].append("unknown_dataset")
        self.assertEqual(check_runtime_grants(json.dumps(raw), CONFIG)["reason"], "invalid_asset_grant")

    async def test_material_master_lookup_and_no_stale_bom_history_leak(self):
        loaded = load_erp_config(ROOT)
        async def mock_dmvt_db(*_):
            return [{
                "material": "H131-TBT-H612",
                "material_name": "Tay nắm cần sang số ô tô bằng nhựa",
                "material_name_en": "KNOB,SELECT",
                "unit": "PCS",
                "item_type": "TP",
                "material_count": 1,
                "__total_rows": 1,
            }]

        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in loaded["reports"]], "semantic_datasets": list(loaded["semantic_contracts"])}},
            mock_dmvt_db,
        )
        prior_history = [
            {"role": "user", "content": "Cho xem cấu trúc BOM và định mức nguyên vật liệu của sản phẩm DB2-F174B-10-00-80TG hiệu lực ngày 2026-11-25"},
            {"role": "assistant", "content": "Đã tra cấu trúc BOM."},
            {"role": "user", "content": "Kiểm tra các mã hàng bị thiếu giá chuẩn trong đơn hàng bán của khách KH0047 tháng 10/2026"},
            {"role": "assistant", "content": "Đã liệt kê."},
        ]
        q = "mã H131-TBT-H612 có tên vật tư là gì"
        specs = backend.model_specs(q, history=prior_history, user={"id": "u"})
        names = [s["function"]["name"] for s in specs]
        self.assertNotIn("query_bom_structure", names)

        seed = backend.retrieve(q, {"id": "u"}, history=prior_history)
        rec_ids = [d["id"] for d in seed["context_hints"]["recommended_datasets"]]
        self.assertEqual(rec_ids[0], "material_master")

        res = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "material_master",
                "dimensions": ["material", "material_name", "material_name_en", "unit", "item_type"],
                "metrics": ["material_count"],
                "filters": [{"field": "material", "op": "eq", "value": "H131-TBT-H612"}],
            },
            {"id": "u"},
            Limits(),
        )
        self.assertEqual(res["rows"][0]["material_name"], "Tay nắm cần sang số ô tô bằng nhựa")
        blocks = receipt_blocks(
            q,
            [{"tool": "query_semantic_plan", "arguments": {"dataset": "material_master", "dimensions": ["material", "material_name", "material_name_en", "unit", "item_type"], "metrics": ["material_count"]}, "result": res}],
            "answered",
            config=loaded,
        )
        tbl = next(b for b in blocks if b["type"] == "table")
        col_labels = {c["key"]: c["label"] for c in tbl["columns"]}
        self.assertEqual(col_labels["material_name"], "Tên vật tư")
        self.assertEqual(col_labels["material_name_en"], "Tên vật tư (EN / phụ)")

    def test_resolve_turn_context_and_operational_masters(self):
        from erp_ai.context_hints import resolve_turn_context
        from erp_ai.entities import extract_entities
        from erp_ai.semantic_query import compile_query

        loaded = load_erp_config(ROOT)
        prior_history = [
            {"role": "user", "content": "Cho xem cấu trúc BOM và định mức nguyên vật liệu của sản phẩm DB2-F174B-10-00-80TG hiệu lực ngày 2026-11-25"},
            {"role": "assistant", "content": "Đã hiển thị BOM."},
            {"role": "user", "content": "Kiểm tra các mã hàng bị thiếu giá chuẩn của khách KH0047 tháng 10/2026"},
            {"role": "assistant", "content": "Đã liệt kê."},
        ]
        # Explicit new entity + new question resets stale BOM / KH0047 / date context without phrase lists.
        fresh_ctx = resolve_turn_context("mã H131-TBT-H612 có tên vật tư là gì", prior_history)
        self.assertFalse(fresh_ctx["inherits_prior_topic"])
        self.assertEqual(fresh_ctx["topic_history"], [])
        self.assertEqual(fresh_ctx["detected_entities"].get("ma_vt"), "H131-TBT-H612")
        self.assertNotIn("ma_kh", fresh_ctx["detected_entities"])
        self.assertEqual(fresh_ctx["detected_dates_iso"], [])

        # Minimal entity substitution inherits the immediately relevant topic/date cleanly.
        bom_history = prior_history[:2]
        swap_ctx = resolve_turn_context("còn mã H131-TBT-H612?", bom_history)
        self.assertTrue(swap_ctx["inherits_prior_topic"])
        self.assertEqual(swap_ctx["topic_history"], [bom_history[0]["content"]])
        self.assertEqual(swap_ctx["detected_dates_iso"], ["2026-11-25"])

        # Machine prefix separates machine codes from material codes.
        ent_machine = extract_entities("Máy DUC-0065 thuộc nhóm máy nào?")
        self.assertEqual(ent_machine.get("ma_may"), "DUC-0065")
        self.assertEqual(ent_machine.get("ma_vt"), "")

        ent_canon = extract_entities(
            "Trong tháng 10/2026 khách hàng Canon có những đơn đặt hàng bán (SO1) nào, số lượng đặt bao nhiêu và đã giao hết chưa?"
        )
        self.assertEqual(ent_canon.get("ma_kh"), "")
        self.assertEqual(ent_canon.get("ma_vt"), "")

        ent_to2 = extract_entities(
            "Thống kê chỉ thị lô xuất trên Lệnh giao hàng TO2 (ct96lo) trong tháng 11/2026 theo kho và vị trí."
        )
        self.assertEqual(ent_to2.get("ma_vt"), "")
        self.assertEqual(
            extract_entities("Tổng số lượng nhập mua hàng (PR1) trong tháng 10/2026 theo mã kho và đơn vị tính là bao nhiêu?").get("ma_kh"),
            "",
        )
        self.assertEqual(extract_entities("Đếm số tem theo mã KH trong tháng 11/2026").get("ma_kh"), "")
        self.assertEqual(
            extract_entities("Tổng số lượng lệnh và phiếu trộn nhựa (PD2/QLT) theo loại chứng từ và đơn vị tính là bao nhiêu?").get("ma_vt"),
            "",
        )

        self.assertEqual(extract_entities("Đơn hàng của mã kh C01 trong tháng 10/2026").get("ma_kh"), "C01")
        self.assertEqual(extract_entities("Đơn hàng của khách hàng KH0015 trong tháng 10/2026").get("ma_kh"), "KH0015")
        self.assertEqual(extract_entities("Tồn kho của mã vật tư SO1 tháng 10/2026").get("ma_vt"), "SO1")

        self.assertIn("runner_weight", CONFIG["semantic_contracts"]["sales_quotation_costings"]["metrics"])
        self.assertIn("location", CONFIG["semantic_contracts"]["sales_delivery_lots"]["filters"])

        # Retired report stays hidden when semantic contracts are granted; operational masters compile cleanly.
        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in loaded["reports"]], "semantic_datasets": ["warehouse_master", "machine_master", "mes_defect_and_reason_catalog"]}},
            lambda *_: [],
        )
        spec_names = {s["function"]["name"] for s in backend.model_specs("tên vật tư của mã H131-TBT-H612", user={"id": "u"})}
        self.assertNotIn("query_material_customer", spec_names)

        for ds_id, dim, metric in (
            ("warehouse_master", "warehouse", "warehouse_count"),
            ("machine_master", "machine", "machine_count"),
            ("mes_defect_and_reason_catalog", "catalog_type", "catalog_count"),
        ):
            contract = loaded["semantic_contracts"][ds_id]
            self.assertFalse(contract.get("require_bounded_date", True))
            compiled = compile_query(
                {"dataset": ds_id, "dimensions": [dim], "metrics": [metric], "filters": [], "order_by": [{"field": dim, "direction": "asc"}], "limit": 5},
                loaded["semantic_contracts"],
                {ds_id},
                11,
            )
            self.assertEqual(compiled.sql.count("u.user_id = %s"), contract.get("user_param_count", 1))

    async def test_cross_field_identifier_probe_recovery(self):
        loaded = load_erp_config(ROOT)
        q = "Liệt kê các dòng phiếu xuất kho bán hàng mã QM4-6017-000 từ 2026-09-01 đến 2026-09-15"
        probe_queries: list[tuple[str, tuple]] = []

        async def recovery_db(sql, params, limits):
            if "AS _probe" in sql:
                probe_queries.append((sql, params))
                return [{"val": None, "matched_field": "material", "matched_val": "QM4-6017-000"}]
            if '"material" = %s' in sql:
                return [{
                    "doc_no": "001-2609-000027",
                    "day": "2026-09-03",
                    "material": "QM4-6017-000",
                    "unit": "SET",
                    "quantity": 180,
                    "__total_rows": 1,
                }]
            return []

        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["sales_delivery_lines"]}},
            recovery_db,
        )
        round_num = 0

        async def recovery_model(messages, specs):
            nonlocal round_num
            round_num += 1
            if round_num == 1:
                return {
                    "tool_calls": [{
                        "id": "c1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "sales_delivery_lines",
                                "dimensions": ["doc_no", "day", "material", "unit"],
                                "metrics": ["quantity"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-09-01"},
                                    {"field": "day", "op": "lte", "value": "2026-09-15"},
                                    {"field": "doc_no", "op": "eq", "value": "QM4-6017-000"},
                                ],
                                "order_by": [{"field": "day", "direction": "asc"}],
                            }),
                        },
                    }]
                }
            if round_num == 2:
                tool_payload = json.loads(messages[-1]["content"])
                self.assertIn("material=QM4-6017-000", tool_payload.get("hint", ""))
                return {
                    "tool_calls": [{
                        "id": "c2",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "sales_delivery_lines",
                                "dimensions": ["doc_no", "day", "material", "unit"],
                                "metrics": ["quantity"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-09-01"},
                                    {"field": "day", "op": "lte", "value": "2026-09-15"},
                                    {"field": "material", "op": "eq", "value": "QM4-6017-000"},
                                ],
                                "order_by": [{"field": "day", "direction": "asc"}],
                            }),
                        },
                    }]
                }
            res = json.loads(messages[-1]["content"])
            return {"content": json.dumps({"answer": "Đã tìm thấy phiếu xuất bán của mã QM4-6017-000.", "source_ids": [res["sources"][0]["id"]]})}

        result = await run_agent(q, user={"id": "u"}, model=recovery_model, backend=backend)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(probe_queries), 1)
        self.assertIn("WITH _scoped AS (", probe_queries[0][0])
        self.assertEqual(result["verified_results"][-1]["result"]["rows"][0]["doc_no"], "001-2609-000027")

    async def test_inline_bare_tool_call_multipart_direct_render_and_cues(self):
        from erp_ai.agent_runtime import _extract_inline_tool_calls
        from erp_ai.semantic_retriever import rank_datasets

        loaded = load_erp_config(ROOT)
        tools = [{"type": "function", "function": {"name": "query_semantic_plan", "parameters": {}}}]
        bare_msg = {
            "role": "assistant",
            "content": '{\n  "name": "query_semantic_plan",\n  "arguments": {"dataset": "material_master", "dimensions": ["material_name", "unit"], "metrics": [], "filters": [{"field": "material", "op": "eq", "value": "646804020"}]}\n}',
        }
        recovered = _extract_inline_tool_calls(bare_msg, tools)
        self.assertIsNone(recovered["content"])
        self.assertEqual(recovered["tool_calls"][0]["function"]["name"], "query_semantic_plan")

        async def mock_db(*_):
            return [{"ma_vt": "QC6-3108-000", "ma_kho": "KHOTP01", "ten_kho": "Kho TP01", "so_luong_ton": 100, "dvt": "PCS", "packs": 50}]

        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in loaded["reports"]], "semantic_datasets": list(loaded["semantic_contracts"])}},
            mock_db,
        )
        qr_specs = [s["function"]["name"] for s in backend.model_specs("Truy xuất thông tin tem có mã QR 20220403000007445110", user={"id": "u"})]
        self.assertIn("query_label_serial_trace", qr_specs)

        scored = rank_datasets(
            "Phiếu xuất kho bán hàng số 001-2611-002083 ngày 2026-11-26 xuất những mã hàng nào",
            datasets=backend.semantic_datasets_for({"id": "u"}, include_cues=True),
            contracts=loaded["semantic_contracts"],
        )
        self.assertEqual(scored[0][1]["id"], "sales_delivery_lines")

        rounds = 0

        async def multi_model(messages, specs):
            nonlocal rounds
            rounds += 1
            if rounds == 1:
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_inventory_by_warehouse", "arguments": json.dumps({"material": "QC6-3108-000", "date_as_of": "2026-11-27"})}}]}
            if rounds == 2:
                return {"tool_calls": [{"id": "c2", "type": "function", "function": {"name": "query_packaging_spec", "arguments": json.dumps({"material": "QC6-3108-000"})}}]}
            return {"content": json.dumps({"answer": "Đã kiểm tra đủ tồn kho và quy cách đóng thùng.", "source_ids": [s["id"] for s in json.loads(messages[-1]["content"])["sources"]]})}

        res = await run_agent(
            "Tồn kho hiện tại theo từng kho của mã QC6-3108-000 là bao nhiêu và quy cách đóng thùng thế nào?",
            user={"id": "u"},
            model=multi_model,
            backend=backend,
        )
        self.assertEqual(res["status"], "answered")
        self.assertEqual([v["tool"] for v in res["verified_results"]], ["query_inventory_by_warehouse", "query_packaging_spec"])

        seen_msgs = []

        async def check_hist_model(messages, specs):
            seen_msgs.append(messages)
            if messages[-1]["role"] != "tool":
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({"dataset": "material_master", "dimensions": ["material", "material_name", "unit"], "metrics": ["material_count"], "filters": [{"field": "material", "op": "eq", "value": "646804020"}]})}}]}
            return {"content": json.dumps({"answer": "OK.", "source_ids": [json.loads(messages[-1]["content"])["sources"][0]["id"]]})}

        bom_hist = [
            {"role": "user", "content": "Cho xem cấu trúc BOM của sản phẩm DB2-F174B-10-00-80TG hiệu lực ngày 2026-11-25"},
            {"role": "assistant", "content": "Sản phẩm DB2-F174B-10-00-80TG có cấu trúc BOM..."},
        ]
        await run_agent("mã 646804020 có tên vật tư và đơn vị tính là gì", user={"id": "u"}, model=check_hist_model, backend=backend, history=bom_hist)
        self.assertFalse(any("DB2-F174B" in (m.get("content") or "") for m in seen_msgs[0]))

        # Turn 3 elliptical follow-up inherits Turn 2 (646804020) without crossing back into Turn 1 BOM/date.
        from erp_ai.context_hints import resolve_turn_context
        chain_hist = [
            *bom_hist,
            {"role": "user", "content": "mã 646804020 có tên vật tư và đơn vị tính là gì"},
            {"role": "assistant", "content": "Danh mục vật tư & sản phẩm gốc (dmvt) (Mã vật tư=646804020): tổng hợp được 1 dòng dữ liệu đã xác minh."},
        ]
        ctx_t3 = resolve_turn_context("thế còn mã 120800002?", chain_hist)
        self.assertTrue(ctx_t3["inherits_prior_topic"])
        self.assertEqual(ctx_t3["topic_history"], ["mã 646804020 có tên vật tư và đơn vị tính là gì"])
        self.assertEqual(ctx_t3["detected_dates_iso"], [])
        seen_msgs.clear()
        await run_agent("thế còn mã 120800002?", user={"id": "u"}, model=check_hist_model, backend=backend, history=chain_hist)
        self.assertFalse(any("DB2-F174B" in (m.get("content") or "") for m in seen_msgs[0]))
        self.assertTrue(any("646804020" in (m.get("content") or "") for m in seen_msgs[0]))

    async def test_or_filters_grain_ranking_multi_probe_and_same_entity_isolation(self):
        from erp_ai.context_hints import select_active_history
        from erp_ai.presentation import receipt_blocks
        from erp_ai.semantic_normalizer import normalize_joined_plan, normalize_semantic_plan
        from erp_ai.semantic_query import PlanError, compile_joined_query, compile_query
        from erp_ai.semantic_retriever import rank_datasets

        loaded = load_erp_config(ROOT)
        contracts = loaded["semantic_contracts"]

        # 1. OR filter + contract-level value_aliases ('1'/'true' -> 'Có') + presentation formatting.
        norm_or = normalize_semantic_plan(
            {
                "dataset": "warehouse_master",
                "dimensions": ["warehouse", "warehouse_name", "qc_flag", "ng_flag"],
                "metrics": ["warehouse_count"],
                "filters": [
                    {"or": [
                        {"field": "qc_flag", "op": "eq", "value": "1"},
                        {"field": "ng_flag", "op": "eq", "value": "true"},
                    ]}
                ],
            },
            contracts,
            max_rows=50,
        )
        compiled_or = compile_query(norm_or, contracts, {"warehouse_master"}, 11)
        self.assertIn('("qc_flag" = %s OR "ng_flag" = %s)', compiled_or.sql)
        self.assertEqual(compiled_or.parameters, (11, "Có", "Có", 51))

        # Same-field OR keeps both branches; date inside OR is rejected.
        norm_same = normalize_semantic_plan(
            {
                "dataset": "warehouse_master",
                "dimensions": ["warehouse"],
                "metrics": ["warehouse_count"],
                "filters": [{"any": [
                    {"field": "warehouse", "op": "eq", "value": "KHOTP01"},
                    {"field": "warehouse", "op": "eq", "value": "KHOTP02"},
                ]}],
            },
            contracts,
            max_rows=50,
        )
        compiled_same = compile_query(norm_same, contracts, {"warehouse_master"}, 11)
        self.assertIn('("warehouse" = %s OR "warehouse" = %s)', compiled_same.sql)
        self.assertEqual(compiled_same.parameters, (11, "KHOTP01", "KHOTP02", 51))
        with self.assertRaises(PlanError):
            compile_query(
                {
                    "dataset": "sales_delivery_lines",
                    "dimensions": ["doc_no"],
                    "metrics": ["quantity"],
                    "filters": [{"any": [
                        {"field": "day", "op": "eq", "value": "2026-11-26"},
                        {"field": "material", "op": "eq", "value": "X"},
                    ]}],
                    "order_by": [{"field": "doc_no", "direction": "asc"}],
                },
                contracts,
                {"sales_delivery_lines"},
                11,
            )

        # OR filter also works in query_semantic_join and renders cleanly in presentation.
        norm_join_or = normalize_joined_plan(
            {
                "left": {
                    "dataset": "warehouse_master",
                    "dimensions": ["warehouse", "warehouse_name"],
                    "metrics": ["warehouse_count"],
                    "filters": [{"any": [
                        {"field": "qc_flag", "op": "eq", "value": "1"},
                        {"field": "ng_flag", "op": "eq", "value": "1"},
                    ]}],
                },
                "right": {
                    "dataset": "inventory_movements",
                    "dimensions": ["warehouse", "unit"],
                    "metrics": ["in_qty"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-11-01"},
                        {"field": "day", "op": "lte", "value": "2026-11-30"},
                    ],
                },
                "join_on": "warehouse",
            },
            contracts,
            max_rows=50,
        )
        compiled_join_or = compile_joined_query(norm_join_or, contracts, {"warehouse_master", "inventory_movements"}, 11)
        self.assertIn('("qc_flag" = %s OR "ng_flag" = %s)', compiled_join_or.sql)
        blocks = receipt_blocks(
            "Kho QC hoặc NG",
            [{
                "tool": "query_semantic_plan",
                "arguments": norm_or,
                "result": {
                    "status": "complete",
                    "contract_id": "warehouse_master",
                    "applied_filters": norm_or["filters"],
                    "rows": [{"warehouse": "KHOQC01", "warehouse_name": "Kho QC", "qc_flag": "Có", "ng_flag": "Không", "warehouse_count": 1}],
                    "sources": [{"id": "records:or1"}],
                },
            }],
            "answered",
            config=loaded,
        )
        self.assertIn("hoặc", blocks[0]["text"])

        # 2. Grain ranking keeps specialized child tables below primary line tables on paraphrases,
        #    while still surfacing report tools via title/description tokens.
        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in loaded["reports"]], "semantic_datasets": list(contracts)}},
            lambda *_: [],
        )
        scoring = backend.semantic_datasets_for({"id": "u"}, include_cues=True)
        paraphrase_ranked = [
            ds["id"]
            for _, ds in rank_datasets(
                "Phiếu giao hàng bán số 001-2611-002083 ngày 2026-11-26 xuất những mã hàng nào",
                datasets=scoring,
                contracts=contracts,
                vector_hits=(),
            )[:4]
        ]
        self.assertIn("sales_delivery_lines", paraphrase_ranked)
        self.assertLess(
            paraphrase_ranked.index("sales_delivery_lines"),
            [ds["id"] for _, ds in rank_datasets(
                "Phiếu giao hàng bán số 001-2611-002083 ngày 2026-11-26 xuất những mã hàng nào",
                datasets=scoring,
                contracts=contracts,
                vector_hits=(),
            )].index("sales_delivery_tools"),
        )
        spec_carton = [s["function"]["name"] for s in backend.model_specs("Tra cứu serial thùng carton 12345", user={"id": "u"})]
        self.assertIn("query_label_serial_trace", spec_carton)

        # 3. Multi-filter cross-probe does not stop on the first filter when the second filter is the wrong column.
        async def two_filter_db(sql, params, limits):
            if "AS _probe" in sql:
                if "warehouse" in params:
                    return [{"val": "KHOTP01", "matched_field": None, "matched_val": None}]
                if "doc_no" in params or "material" in params:
                    return [{"val": None, "matched_field": "material", "matched_val": "QM4-6017-000"}]
            return []

        probe_backend = ReportBackend(ROOT, loaded, {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["sales_delivery_lines"]}}, two_filter_db)
        multi_hint = await probe_backend._probe_distinct_filter_values(
            contracts["sales_delivery_lines"],
            {
                "dataset": "sales_delivery_lines",
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-09-01"},
                    {"field": "day", "op": "lte", "value": "2026-09-15"},
                    {"field": "warehouse", "op": "eq", "value": "KHOTP01"},
                    {"field": "doc_no", "op": "eq", "value": "QM4-6017-000"},
                ],
            },
            11,
            Limits(),
        )
        self.assertIn("material=QM4-6017-000", multi_hint)

        # 4. Same-entity new-intent turn must not leak prior turn's date/BOM into LLM active history.
        same_ent_hist = [
            {"role": "user", "content": "Cho xem cấu trúc BOM của sản phẩm DB2-F174B-10-00-80TG hiệu lực ngày 2026-11-25"},
            {"role": "assistant", "content": "Sản phẩm DB2-F174B-10-00-80TG có cấu trúc BOM..."},
        ]
        self.assertEqual(
            select_active_history("Giá chuẩn hiện tại của mã DB2-F174B-10-00-80TG là bao nhiêu?", same_ent_hist),
            [],
        )

    def test_inner_join_limits_only_the_final_population_and_guards_material_roles(self):
        contracts = CONFIG["semantic_contracts"]
        raw_3way_inner = {
            "left": {
                "dataset": "mes_downtime_lines",
                "dimensions": ["machine"],
                "metrics": ["stop_minutes"],
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                ],
                "order_by": [{"field": "stop_minutes", "direction": "desc"}],
                "limit": 5,
            },
            "right": {
                "dataset": "mes_production_output",
                "dimensions": ["machine"],
                "metrics": ["complete_qty"],
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                ],
            },
            "extra_legs": [
                {
                    "dataset": "mes_oee_daily",
                    "dimensions": ["machine"],
                    "metrics": ["oee_pct"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-10-01"},
                        {"field": "day", "op": "lte", "value": "2026-10-31"},
                    ],
                }
            ],
            "join_on": "machine",
            "join_type": "inner",
        }
        norm_join = normalize_joined_plan(raw_3way_inner, contracts, max_rows=50)
        self.assertEqual(norm_join["left"].get("limit"), 5)
        self.assertNotIn("limit", norm_join["right"])
        self.assertNotIn("limit", norm_join["extra_legs"][0])
        cq = compile_joined_query(
            norm_join,
            contracts,
            {"mes_downtime_lines", "mes_production_output", "mes_oee_daily"},
            11,
        )
        leg0_cte = cq.sql.split("WITH _leg0 AS (", 1)[1].split("), _leg1 AS (", 1)[0]
        leg1_cte = cq.sql.split("), _leg1 AS (", 1)[1].split("), _leg2 AS (", 1)[0]
        leg2_cte = cq.sql.split("), _leg2 AS (", 1)[1].split(") SELECT ", 1)[0]
        self.assertNotIn("LIMIT %s", leg0_cte)
        self.assertNotIn("LIMIT %s", leg1_cte)
        self.assertNotIn("LIMIT %s", leg2_cte)
        self.assertEqual(cq.sql.count("LIMIT %s"), 1)

        # Product vs component material_role prevents cross-grain direct material joins.
        self.assertEqual(
            find_shared_join_keys(contracts["sales_delivery_orders"], contracts["planning_pending_po"]),
            [],
        )
        self.assertEqual(
            find_shared_join_keys(contracts["bom_materials"], contracts["planning_pending_po"]),
            ["material"],
        )
        joins = recommended_joins_for(["bom_materials", "planning_pending_po"], contracts)
        self.assertTrue(joins)
        self.assertEqual(joins[0]["join_keys"], ["material"])
        self.assertIn("caution", joins[0])

        hints = extract_context_hints(
            "Đơn nào có nguy cơ trễ vì thiếu nguyên liệu dù đã có PO?",
            datasets=ReportBackend(ROOT, copy.deepcopy(CONFIG), {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": sorted(contracts)}}, db=None).semantic_datasets_for({"id": "u"}),
            contracts=contracts,
        )
        self.assertIn("cross_module_guard", hints)
        self.assertIn("bom_materials", hints["cross_module_guard"])

    def test_ranked_enrichment_preserves_anchor_limit_and_grain_across_domains(self):
        from erp_ai.semantic_request import preserve_ranked_enrichment, require_ranked_anchor

        for question, key, anchor, rank_metric, extra, extra_metric, extra_dim in (
            ("Top 5 máy dừng lâu nhất tháng 10/2026 kèm OEE",
             "machine", "mes_downtime_lines", "stop_minutes", "mes_oee_daily", "oee_pct", "line_group"),
            ("Top 3 khách hàng theo doanh thu (VND) tháng 09/2026 kèm số đơn bán",
             "customer", "sales_delivery_lines", "revenue_vnd", "sales_order_lines", "order_count", "warehouse"),
        ):
            with self.subTest(question=question):
                count = 5 if key == "machine" else 3
                left = {"dataset": anchor, "dimensions": [key], "metrics": [rank_metric]}
                right = {"dataset": extra, "dimensions": [key], "metrics": [extra_metric]}
                plan = {"left": left, "right": right, "join_type": "left", "join_on": key, "limit": count,
                        "order_by": [{"field": rank_metric, "direction": "desc"}]}
                preserve_ranked_enrichment(question, plan, CONFIG)
                anchor_plan = dict(left, order_by=plan["order_by"], limit=count)
                require_ranked_anchor(question, anchor_plan, CONFIG, [])
                with self.assertRaisesRegex(PlanError, "ranked_anchor_required"):
                    require_ranked_anchor(question, right, CONFIG, [])
                reversed_plan = dict(plan, left=right, right=left, join_type="inner", limit=count + 1)
                preserve_ranked_enrichment(question, reversed_plan, CONFIG)
                self.assertEqual(reversed_plan, plan)
                bad = dict(plan, right=dict(right, dimensions=[key, extra_dim]))
                with self.assertRaisesRegex(PlanError, "ranked_enrichment_not_preserved"):
                    preserve_ranked_enrichment(question, bad, CONFIG)

        multiple_units = {
            "left": {"dataset": "mes_downtime_lines", "dimensions": ["machine"], "metrics": ["stop_minutes"]},
            "right": {"dataset": "mes_production_output", "dimensions": ["machine", "unit"], "metrics": ["complete_qty"]},
            "join_on": "machine",
            "join_type": "left",
            "limit": 5,
        }
        with self.assertRaisesRegex(PlanError, "ranked_enrichment_unit_required"):
            preserve_ranked_enrichment("Top 5 máy dừng lâu nhất kèm sản lượng", multiple_units, CONFIG)

    async def test_entity_dataset_completeness_nudge_and_partial_guard(self):
        loaded = load_erp_config(ROOT)

        async def mock_db(sql, params, limits):
            if "425-00107-2" in str(params):
                return [{"material": "425-00107-2", "unit": "PCS", "quantity": 12000, "__total_rows": 1}]
            if "K_425-00107-V2" in str(params):
                return [{
                    "mold": "K_425-00107-V2",
                    "material": "425-00107-2",
                    "cavity": 4,
                    "remaining_warranty_shots": 150000,
                    "__total_rows": 1,
                }]
            return []

        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": sorted(loaded["semantic_contracts"])}},
            mock_db,
        )
        question = "Khuôn K_425-00107-V2 còn chạy được khoảng bao nhiêu tháng nữa dựa theo FCST của mã 425-00107-2?"

        round_partial = 0

        async def stop_early_model(messages, specs):
            nonlocal round_partial
            round_partial += 1
            if round_partial == 1:
                return {
                    "tool_calls": [{
                        "id": "fc1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "production_forecast_demand",
                                "dimensions": ["material", "unit"],
                                "metrics": ["quantity"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                                    {"field": "day", "op": "lte", "value": "2026-12-31"},
                                    {"field": "material", "op": "eq", "value": "425-00107-2"},
                                ],
                            }),
                        },
                    }]
                }
            tool_payload = json.loads(next(m["content"] for m in reversed(messages) if m.get("role") == "tool"))
            self.assertIn("mold_cavity_specs", tool_payload.get("next_step_note", ""))
            return {"content": json.dumps({"answer": "Chỉ mới kiểm tra FCST.", "source_ids": [tool_payload["sources"][0]["id"]]})}

        partial_res = await run_agent(question, user={"id": "u"}, model=stop_early_model, backend=backend)
        self.assertEqual(partial_res["status"], "partial")
        self.assertEqual(round_partial, 3)

        complete_rounds = 0

        async def complete_two_step_model(messages, specs):
            nonlocal complete_rounds
            complete_rounds += 1
            if complete_rounds == 1:
                return {
                    "tool_calls": [{
                        "id": "fc1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "production_forecast_demand",
                                "dimensions": ["material", "unit"],
                                "metrics": ["quantity"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                                    {"field": "day", "op": "lte", "value": "2026-12-31"},
                                    {"field": "material", "op": "eq", "value": "425-00107-2"},
                                ],
                            }),
                        },
                    }]
                }
            tool_payload = json.loads(messages[-1]["content"])
            if complete_rounds == 2:
                self.assertIn("mold_cavity_specs", tool_payload.get("next_step_note", ""))
                return {
                    "tool_calls": [{
                        "id": "fc2",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "mold_cavity_specs",
                                "dimensions": ["mold", "material"],
                                "metrics": ["cavity", "remaining_warranty_shots"],
                                "filters": [{"field": "mold", "op": "eq", "value": "K_425-00107-V2"}],
                            }),
                        },
                    }]
                }
            self.assertNotIn("next_step_note", tool_payload)
            sids = [
                json.loads(m["content"])["sources"][0]["id"]
                for m in messages
                if m.get("role") == "tool" and json.loads(m["content"]).get("sources")
            ]
            return {"content": json.dumps({"answer": "Đã kiểm tra đủ FCST và thông số khuôn.", "source_ids": sids})}

        ok_res = await run_agent(question, user={"id": "u"}, model=complete_two_step_model, backend=backend)
        self.assertEqual(ok_res["status"], "answered")

    async def test_placeholder_enum_guards_probe_in_and_empty_retry_nudge(self):
        from erp_ai.semantic_request import RequestPlanError, require_semantic_request, requested_turn_metrics

        loaded = load_erp_config(ROOT)
        contracts = loaded["semantic_contracts"]
        catalog = loaded["field_catalog"]

        # 1. Placeholder filter value "KH" when grouping "theo mã KH" and invented enums/statuses are blocked before DB execution.
        bad_cases = [
            (
                "Đếm số tem/serial EERO có ngày sản xuất từ 2026-11-24 đến 2026-11-26 theo mã KH là bao nhiêu?",
                {
                    "dataset": "label_eero_print_logs",
                    "dimensions": ["customer"],
                    "metrics": ["label_count"],
                    "filters": [
                        {"field": "customer", "op": "eq", "value": "KH"},
                        {"field": "mfg_date", "op": "gte", "value": "2026-11-24"},
                        {"field": "mfg_date", "op": "lte", "value": "2026-11-26"},
                    ],
                },
            ),
            (
                "Đếm số lệnh WO trên MES trong tháng 10/2026 theo trạng thái WO là bao nhiêu?",
                {
                    "dataset": "mes_work_orders",
                    "dimensions": ["wo_status"],
                    "metrics": ["wo_count"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-10-01"},
                        {"field": "day", "op": "lte", "value": "2026-10-31"},
                        {"field": "wo_status", "op": "eq", "value": "open"},
                    ],
                },
            ),
            (
                "Đếm số lần tạm dừng trên nhật ký máy ép trong tháng 10/2026 theo loại sự kiện MES là bao nhiêu?",
                {
                    "dataset": "mes_machine_logs_and_cavity",
                    "dimensions": ["event_type"],
                    "metrics": ["pause_count"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-10-01"},
                        {"field": "day", "op": "lte", "value": "2026-10-31"},
                        {"field": "event_type", "op": "eq", "value": "van_hanh_khuon_pause"},
                    ],
                },
            ),
            (
                "Tổng số lượng NG nguyên vật liệu và điều chỉnh MES trong tháng 10/2026 theo loại sự kiện MES là bao nhiêu?",
                {
                    "dataset": "mes_material_ng_and_adjustments",
                    "dimensions": ["event_type"],
                    "metrics": ["ng_qty"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-10-01"},
                        {"field": "day", "op": "lte", "value": "2026-10-31"},
                        {"field": "event_type", "op": "in", "value": ["NG", "ADJUSTMENT"]},
                    ],
                },
            ),
            (
                "Tổng số lượng báo giá bán (SQ1) trong tháng 10/2026 theo số chứng từ và đơn vị tính là bao nhiêu?",
                {
                    "dataset": "sales_quotations",
                    "dimensions": ["doc_no", "unit"],
                    "metrics": ["quantity"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-10-01"},
                        {"field": "day", "op": "lte", "value": "2026-10-31"},
                        {"field": "status_name", "op": "contains", "value": "Đã duyệt"},
                    ],
                },
            ),
            (
                "Tổng số lượng nhập mua hàng (PR1) trong tháng 10/2026 theo mã kho và đơn vị tính là bao nhiêu?",
                {
                    "dataset": "purchase_receipt_lines",
                    "dimensions": ["unit", "warehouse"],
                    "metrics": ["quantity"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-10-01"},
                        {"field": "day", "op": "lte", "value": "2026-10-31"},
                        {"field": "status_name", "op": "eq", "value": "Hoàn thành"},
                    ],
                },
            ),
            (
                "Tổng số lượng serial tem xuất kho bán hàng HDA trong tháng 11/2026 theo mã kho và đơn vị tính là bao nhiêu?",
                {
                    "dataset": "sales_delivery_serials",
                    "dimensions": ["unit", "warehouse"],
                    "metrics": ["quantity"],
                    "filters": [
                        {"field": "customer", "op": "eq", "value": "HDA"},
                        {"field": "day", "op": "gte", "value": "2026-11-01"},
                        {"field": "day", "op": "lte", "value": "2026-11-30"},
                    ],
                },
            ),
            (
                "Tổng SL tồn kho nhựa và linh kiện tại máy theo loại tồn kho và mã kho là bao nhiêu?",
                {
                    "dataset": "planning_machine_and_resin_stock",
                    "dimensions": ["stock_type", "warehouse"],
                    "metrics": ["stock_qty"],
                    "filters": [
                        {"field": "material", "op": "in", "value": ["nhua", "linhkien"]},
                        {"field": "warehouse", "op": "eq", "value": "may"},
                    ],
                },
            ),
            (
                "Tổng số lượng công cụ dụng cụ xuất kèm giao hàng bán trong tháng 10/2026 theo mã kho và đơn vị tính là bao nhiêu?",
                {
                    "dataset": "sales_delivery_tools",
                    "dimensions": ["unit", "warehouse"],
                    "metrics": ["quantity"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-10-01"},
                        {"field": "day", "op": "lte", "value": "2026-10-31"},
                        {"field": "material", "op": "in", "value": ["CỤC CÔNG CỤ", "DỤNG CỤ"]},
                    ],
                },
            ),
        ]
        for q_text, bad_plan in bad_cases:
            with self.subTest(dataset=bad_plan["dataset"]), self.assertRaises(RequestPlanError) as err_ctx:
                require_semantic_request(q_text, [bad_plan], loaded)
            self.assertEqual(str(err_ctx.exception), "ungrounded_code_filter")
            if bad_plan["dataset"] == "purchase_receipt_lines":
                self.assertIn("KHÔNG thêm 'status_name' vào dimensions", err_ctx.exception.hint)

        # Valid enum filter explicitly requested in the question and alias-resolved demand_type pass.
        require_semantic_request(
            "Đếm số lệnh WO đã hoàn thành trong tháng 10/2026",
            [{
                "dataset": "mes_work_orders",
                "dimensions": ["wo_status"],
                "metrics": ["wo_count"],
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                    {"field": "wo_status", "op": "eq", "value": "Hoàn thành"},
                ],
            }],
            loaded,
        )
        require_semantic_request(
            "Tổng số lượng dự báo FCST tháng 12/2026 theo loại nhu cầu và đơn vị tính",
            [{
                "dataset": "production_forecast_demand",
                "dimensions": ["demand_type", "unit"],
                "metrics": ["quantity"],
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-12-01"},
                    {"field": "day", "op": "lte", "value": "2026-12-31"},
                    {"field": "demand_type", "op": "eq", "value": "FC"},
                ],
            }],
            loaded,
        )

        # "bảng giá mua" refers to the table name, not the unit_price_vnd metric.
        req_m = requested_turn_metrics(
            "Đếm số dòng trong bảng giá mua NCC hiện hành theo loại tiền và đơn vị tính là bao nhiêu?",
            [("purchase_prices_current", contracts["purchase_prices_current"])],
            catalog,
        )
        self.assertEqual(set(req_m), {"line_count"})

        # 2. _probe_distinct_filter_values supports list values from op='in' filters.
        async def probe_db(sql, params, limits):
            if "AS _probe" in sql:
                return [{"val": "NG_NVL", "matched_field": None, "matched_val": None}]
            if "NOT IN" in str(sql) or "mes_oi_ng_materrial" in sql:
                if "cbsx_fake" in str(params):
                    return []
                return [{"wo_status": "Hoàn thành", "wo_count": 4, "__total_rows": 1}]
            return []

        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": sorted(contracts)}},
            probe_db,
        )
        in_hint = await backend._probe_distinct_filter_values(
            contracts["mes_material_ng_and_adjustments"],
            {
                "dataset": "mes_material_ng_and_adjustments",
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                    {"field": "event_type", "op": "in", "value": ["NG", "ADJUSTMENT"]},
                ],
            },
            11,
            Limits(),
        )
        self.assertIn("NG_NVL", in_hint)

        err_unbounded = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "sales_return_requests",
                "dimensions": ["status_name", "unit"],
                "metrics": ["return_qty"],
                "filters": [],
            },
            {"id": "u"},
            Limits(),
            question="Tổng SL trả lại trên phiếu yêu cầu đổi trả hàng mua (RQ2) theo trạng thái và đơn vị tính là bao nhiêu?",
        )
        self.assertEqual(err_unbounded.get("error_code"), "bounded_date_range_required")
        self.assertIn("purchase_return_requests", [d["id"] for d in err_unbounded.get("suggested_datasets") or ()])

        # Period-less revenue questions still require date filters without unrelated unbounded dataset suggestions.
        err_rev_missing_date = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "sales_order_lines",
                "dimensions": ["customer"],
                "metrics": ["amount_vnd"],
                "filters": [],
            },
            {"id": "u"},
            Limits(),
            question="Tổng doanh thu theo khách hàng là bao nhiêu?",
        )
        self.assertEqual(err_rev_missing_date.get("error_code"), "bounded_date_range_required")
        self.assertNotIn("suggested_datasets", err_rev_missing_date)

        # 3. Empty verified result with an actionable hint triggers one recovery nudge instead of answering empty.
        async def nudge_db(sql, params, limits):
            if "AS _probe" in sql:
                return [{"val": "Hoàn thành", "matched_field": None, "matched_val": None}]
            if "hoan" in str(params).lower() or ("chua" not in str(params).lower() and "open_fake" not in str(params).lower() and "hoan thanh" not in str(params).lower()):
                return [{"wo_status": "Hoàn thành", "wo_count": 4, "__total_rows": 1}]
            return []

        nudge_backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["mes_work_orders"]}},
            nudge_db,
        )
        # Seeded hint test: first return empty + hint, model tries to answer early -> agent nudges -> round 3 succeeds.
        nudge_calls = 0

        async def empty_then_retry_model(messages, specs):
            nonlocal nudge_calls
            nudge_calls += 1
            if nudge_calls == 1:
                return {
                    "tool_calls": [{
                        "id": "e1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "mes_work_orders",
                                "dimensions": ["wo_status"],
                                "metrics": ["wo_count"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                                    {"field": "wo_status", "op": "eq", "value": "open_fake_val"},
                                ],
                            }),
                        },
                    }]
                }
            if nudge_calls == 2:
                return {"content": json.dumps({"answer": "Không có dữ liệu.", "source_ids": [json.loads(messages[-1]["content"])["sources"][0]["id"]]})}
            if nudge_calls == 3:
                self.assertIn("gợi ý sửa", messages[-1]["content"])
                return {
                    "tool_calls": [{
                        "id": "e2",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "mes_work_orders",
                                "dimensions": ["wo_status"],
                                "metrics": ["wo_count"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                                ],
                            }),
                        },
                    }]
                }
            sid = json.loads(messages[-1]["content"])["sources"][0]["id"]
            return {"content": json.dumps({"answer": "Có 4 lệnh.", "source_ids": [sid]})}

        async def fake_exec(name, args, user, limits, **kw):
            plan = json.loads(args["plan_json"])
            if any(f.get("field") == "wo_status" for f in plan.get("filters") or ()):
                return {
                    "rows": [], "returned_rows": 0, "total_rows": 0, "has_more": False, "status": "empty",
                    "contract_id": "mes_work_orders", "contract_version": "v1",
                    "sources": [{"id": "records:empty1", "contract_id": "mes_work_orders"}],
                    "hint": "Không có dữ liệu khớp 'wo_status=open_fake_val'. Giá trị thực tế: Hoàn thành.",
                }
            return {
                "rows": [{"wo_status": "Hoàn thành", "wo_count": 4}], "returned_rows": 1, "total_rows": 1,
                "has_more": False, "status": "complete", "contract_id": "mes_work_orders", "contract_version": "v1",
                "sources": [{"id": "records:ok1", "contract_id": "mes_work_orders"}],
            }

        nudge_backend.execute = fake_exec
        nudge_res = await run_agent(
            "Đếm số lệnh WO trên MES open_fake_val trong tháng 10/2026 theo trạng thái WO?",
            user={"id": "u"},
            model=empty_then_retry_model,
            backend=nudge_backend,
        )
        self.assertEqual(nudge_res["status"], "answered")
        self.assertEqual(nudge_calls, 4)

    async def test_single_query_direct_render_preserves_multipart_and_local_title_task(self):
        from functions.htmp_erp_agent_pipe import Pipe

        loaded = load_erp_config(ROOT)
        grant = {
            "erp_user_id": 11,
            "reports": [r["id"] for r in loaded["reports"]],
            "semantic_datasets": list(loaded["semantic_contracts"]),
        }

        async def mock_price_db(*_):
            return [{
                "ma_kh": "KH01", "ten_kh": "Khách A", "ma_vt": "425-00107-2", "ten_vt": "Vật tư A",
                "sl_min": 100, "dvt": "PCS", "gia0": 1000, "gia": 1000, "ma_nt": "VND",
                "ngay_bd": "2026-01-01", "ngay_kt": "2026-12-31", "status": "1",
            }]

        backend = ReportBackend(ROOT, loaded, {"u": grant}, mock_price_db)
        self.assertTrue(backend.is_direct_render("query_price_list"))
        self.assertTrue(backend.is_direct_render("query_packaging_spec"))
        self.assertFalse(backend.is_direct_render("query_employee_info"))
        self.assertFalse(backend.is_direct_render("query_customer_info"))

        # 1. Single-source report with "và" ("MOQ và giá bán") must finish in 1 model round.
        moq_rounds = 0

        async def moq_model(messages, specs):
            nonlocal moq_rounds
            moq_rounds += 1
            return {
                "tool_calls": [{
                    "id": "p1",
                    "type": "function",
                    "function": {
                        "name": "query_price_list",
                        "arguments": json.dumps({"material": "425-00107-2", "date_as_of": "2026-12-11"}),
                    },
                }]
            }

        moq_res = await run_agent(
            "Tra MOQ và giá bán theo từng mức của mã vật tư 425-00107-2 ngày 11/12/2026",
            user={"id": "u"},
            model=moq_model,
            backend=backend,
        )
        self.assertEqual(moq_res["status"], "answered")
        self.assertEqual(moq_rounds, 1)
        self.assertEqual(moq_res["metrics"]["rounds"], 1)
        self.assertEqual([v["tool"] for v in moq_res["verified_results"]], ["query_price_list"])

        # 2. Single-source complete semantic plan with "và" (both metrics in same contract) finishes in 1 round.
        async def sem_db(*_):
            return [{"customer": "KH01", "unit": "PCS", "revenue_vnd": 500000, "quantity": 100, "__total_rows": 1}]

        sem_backend = ReportBackend(ROOT, loaded, {"u": grant}, sem_db)
        sem_rounds = 0

        async def sem_model(messages, specs):
            nonlocal sem_rounds
            sem_rounds += 1
            return {
                "tool_calls": [{
                    "id": "s1",
                    "type": "function",
                    "function": {
                        "name": "query_semantic_plan",
                        "arguments": json.dumps({
                            "dataset": "sales_delivery_lines",
                            "dimensions": ["customer", "unit"],
                            "metrics": ["revenue_vnd", "quantity"],
                            "filters": [
                                {"field": "day", "op": "gte", "value": "2026-10-01"},
                                {"field": "day", "op": "lte", "value": "2026-10-31"},
                            ],
                        }),
                    },
                }]
            }

        sem_res = await run_agent(
            "Tổng doanh thu và số lượng tháng 10/2026 theo khách hàng",
            user={"id": "u"},
            model=sem_model,
            backend=sem_backend,
        )
        self.assertEqual(sem_res["status"], "answered")
        self.assertEqual(sem_rounds, 1)
        self.assertEqual(sem_res["metrics"]["rounds"], 1)

        # 3. True multi-part question with "và" across two distinct sources MUST NOT short-circuit.
        mp_rounds = 0

        async def mp_model(messages, specs):
            nonlocal mp_rounds
            mp_rounds += 1
            if mp_rounds == 1:
                return {
                    "tool_calls": [{
                        "id": "m1",
                        "type": "function",
                        "function": {
                            "name": "query_inventory_by_warehouse",
                            "arguments": json.dumps({"material": "QC6-3108-000", "date_as_of": "2026-12-11"}),
                        },
                    }]
                }
            if mp_rounds == 2:
                return {
                    "tool_calls": [{
                        "id": "m2",
                        "type": "function",
                        "function": {
                            "name": "query_packaging_spec",
                            "arguments": json.dumps({"material": "QC6-3108-000"}),
                        },
                    }]
                }
            sid = json.loads(messages[-1]["content"])["sources"][0]["id"]
            return {"content": json.dumps({"answer": "Đã tra đủ tồn kho và quy cách đóng thùng.", "source_ids": [sid]})}

        async def mp_db(*_):
            return [{"ma_vt": "QC6-3108-000", "ma_kho": "KHOTP01", "ten_kho": "Kho TP01", "so_luong_ton": 100, "dvt": "PCS", "packs": 50}]

        mp_backend = ReportBackend(ROOT, loaded, {"u": grant}, mp_db)
        mp_res = await run_agent(
            "Tồn kho hiện tại theo từng kho của mã QC6-3108-000 là bao nhiêu và quy cách đóng thùng thế nào?",
            user={"id": "u"},
            model=mp_model,
            backend=mp_backend,
        )
        self.assertEqual(mp_res["status"], "answered")
        self.assertEqual([v["tool"] for v in mp_res["verified_results"]], ["query_inventory_by_warehouse", "query_packaging_spec"])

        # 4. Empty generic lookup report (no custom presentation) must NOT short-circuit with blank answer.
        empty_rounds = 0

        async def empty_price_db(*_):
            return []

        empty_backend = ReportBackend(ROOT, loaded, {"u": grant}, empty_price_db)

        async def empty_price_model(messages, specs):
            nonlocal empty_rounds
            empty_rounds += 1
            if empty_rounds == 1:
                return {
                    "tool_calls": [{
                        "id": "ep1",
                        "type": "function",
                        "function": {
                            "name": "query_price_list",
                            "arguments": json.dumps({"material": "425-00107-2", "date_as_of": "2026-12-11"}),
                        },
                    }]
                }
            sid = json.loads(messages[-1]["content"])["sources"][0]["id"]
            return {"content": json.dumps({"answer": "Không tìm thấy bảng giá hiệu lực cho mã này.", "source_ids": [sid]})}

        empty_res = await run_agent(
            "Tra MOQ và giá bán của mã vật tư 425-00107-2 ngày 11/12/2026",
            user={"id": "u"},
            model=empty_price_model,
            backend=empty_backend,
        )
        self.assertEqual(empty_res["status"], "answered")
        self.assertEqual(empty_rounds, 2)

        # 5. Pipe title_generation task returns local JSON without hitting vLLM.
        pipe = Pipe()
        title_json = await pipe.pipe(
            {"messages": [{"role": "user", "content": "Generate a title..."}]},
            __task__="title_generation",
            __metadata__={
                "task_body": {
                    "messages": [{"role": "user", "content": "Tra MOQ và giá bán theo từng mức của mã vật tư 425-00107-2"}]
                }
            },
        )
        parsed_title = json.loads(title_json)
        self.assertIn("MOQ", parsed_title["title"])
        self.assertLessEqual(len(parsed_title["title"]), 75)

    def test_token_aware_report_cue_matching_handles_paraphrases_without_false_positives(self):
        loaded = load_erp_config(ROOT)
        all_reports = [r["id"] for r in loaded["reports"]]

        async def _noop_db(*_args, **_kwargs):
            return []

        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 78, "reports": all_reports, "semantic_datasets": ["mes_carton_packing", "mes_oee_daily", "mes_ng_defects", "inventory_stock_lots"]}},
            _noop_db,
        )
        reports_iter = list(backend.reports.values())

        # Natural paraphrases (extra filler words or reordered phrases) match require_cue_match reports.
        positive_cases = [
            ("OEE theo kỳ trên MES của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-14.", "query_mes_oee_period"),
            ("Đóng thùng của nhân viên đứng máy DUC-0233 ngày 2026-12-14.", "query_mes_packing_by_operator_period"),
            ("Lịch sử gộp và tách thùng đơn vị 001 mã QC7-6447-000 từ 2026-12-10 đến 2026-12-14.", "query_mes_carton_merge_split_period"),
            ("Đóng thùng theo từng serial sản phẩm của dây chuyền DC_SXLT_EERO_57 ngày 2026-12-03.", "query_mes_packing_serials_period"),
        ]
        for question, expected_tool in positive_cases:
            with self.subTest(question=question):
                _, _, selected = backend._selected_lookup_tools(question, (), reports_iter)
                self.assertIn(expected_tool, selected)

        # Precision invariants: general stock / daily OEE / general NG must NOT trigger specialized reports.
        negative_cases = [
            ("Tồn kho hiện hành tại KHOTP02", "query_stock_by_location"),
            ("OEE trung bình ngày của DUC-0002 tháng 10/2026", "query_mes_oee_period"),
            ("Tổng hợp NG của máy DUC-0002 tháng 10/2026", "query_mes_ng_by_session_period"),
        ]
        for question, forbidden_tool in negative_cases:
            with self.subTest(negative_question=question):
                _, _, selected = backend._selected_lookup_tools(question, (), reports_iter)
                self.assertNotIn(forbidden_tool, selected)

        # Specificity ranking: when multiple reports supersede mes_carton_packing, pick the more specific one.
        guard = backend._required_report_for_datasets(
            "Đóng thùng của nhân viên đứng máy DUC-0233 ngày 2026-12-14.",
            {"mes_carton_packing"},
            {"id": "u"},
        )
        self.assertIsNotNone(guard)
        self.assertIn("query_mes_packing_by_operator_period", guard["hint"])

    async def test_unrequested_small_limit_is_expanded_to_full_preview_cap(self):
        from erp_ai.semantic_request import has_explicit_row_limit

        # Non-ranked questions must expand unrequested small limits (e.g., limit=1).
        self.assertFalse(has_explicit_row_limit("gửi cho t phiếu yêu cầu mua hàng của Nguyễn Bá Thành ngày 11/12/2026"))
        self.assertFalse(has_explicit_row_limit("xem các đơn hàng bán của khách KH0015 ngày 11/12/2026"))
        # Ranked / capped / latest questions must preserve their explicit limit.
        self.assertTrue(has_explicit_row_limit("Top 5 máy dừng lâu nhất tháng 10/2026"))
        self.assertTrue(has_explicit_row_limit("Máy nào có OEE cao nhất tháng 10/2026?"))
        self.assertTrue(has_explicit_row_limit("Đơn hàng mua gần nhất của mã ABS014B"))

        loaded = load_erp_config(ROOT)
        seen_limits = []

        async def pr_db(sql, params, limits):
            seen_limits.append(params[-1])
            return [
                {"pr_no": "001-2612-000095", "day": "2026-12-11", "requester_name": "Nguyễn Bá Thành", "status_name": "Chờ duyệt", "pr_count": 1, "__total_rows": 2},
                {"pr_no": "001-2612-000096", "day": "2026-12-11", "requester_name": "Nguyễn Bá Thành", "status_name": "Đã duyệt", "pr_count": 1, "__total_rows": 2},
            ]

        backend = ReportBackend(
            ROOT,
            loaded,
            {"u": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["purchase_requests"]}},
            pr_db,
        )

        async def model_with_limit_1(messages, specs):
            return {
                "tool_calls": [{
                    "id": "pr1",
                    "type": "function",
                    "function": {
                        "name": "query_semantic_plan",
                        "arguments": json.dumps({
                            "dataset": "purchase_requests",
                            "dimensions": ["pr_no", "day", "requester_name", "status_name"],
                            "metrics": ["pr_count"],
                            "filters": [
                                {"field": "day", "op": "eq", "value": "2026-12-11"},
                                {"field": "requester", "op": "eq", "value": "HP2843"},
                            ],
                            "limit": 1,
                        }),
                    },
                }]
            }

        res = await run_agent(
            "gửi cho t phiếu yêu cầu mua hàng của HP2843 ngày 11/12/2026",
            user={"id": "u"},
            model=model_with_limit_1,
            backend=backend,
        )
        self.assertEqual(res["status"], "answered")
        self.assertEqual(seen_limits, [51])  # limits.rows (50) + 1 probe row, NOT limit=1 (2)
        self.assertEqual(len(res["verified_results"]), 1)
        self.assertEqual(len(res["verified_results"][0]["result"]["rows"]), 2)


if __name__ == "__main__":
    unittest.main()
