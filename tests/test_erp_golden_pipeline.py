import asyncio
import copy
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from erp_ai.agent import Limits, run_agent
from erp_ai.agent_backend import ReportBackend
from erp_ai.context_hints import extract_context_hints
from erp_ai.semantic_normalizer import normalize_semantic_plan, parse_plan_arguments
from erp_ai.semantic_query import PlanError, compile_query
from erp_ai.semantic_request import explicit_named_filter_group, require_semantic_request
from scripts.eval_erp_golden import GoldenCase, _coverage_inventory, build_golden_cases, build_holdout_cases, build_random_cases, build_role_cases

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/erp-agent.json").read_text())


class SemanticNormalizerTests(unittest.TestCase):
    def test_explicit_period_applies_to_every_date_bounded_join_leg(self):
        days = [
            {"field": "day", "op": "gte", "value": "2026-10-01"},
            {"field": "day", "op": "lte", "value": "2026-10-31"},
        ]
        legs = [
            {"dataset": "mes_downtime_lines", "filters": days},
            {"dataset": "mes_oee_daily", "filters": days},
            {"dataset": "mes_production_output", "filters": []},
        ]
        with self.assertRaisesRegex(PlanError, "requested_period_not_preserved"):
            require_semantic_request("Đối chiếu 3 chỉ số tháng 10/2026", legs, CONFIG, joined=True)
        legs[-1]["filters"] = days
        require_semantic_request("Đối chiếu 3 chỉ số tháng 10/2026", legs, CONFIG, joined=True)

    def test_binds_declared_predicates_only_for_complete_unambiguous_list_requests(self):
        plan = {
            "dataset": "warehouse_master",
            "dimensions": ["warehouse_name"],
            "filters": [
                {"field": "qc_flag", "op": "eq", "value": "Y"},
                {"field": "ng_flag", "op": "eq", "value": "Y"},
            ],
            "limit": 1,
        }
        contracts = CONFIG["semantic_contracts"]
        either = "Liệt kê các kho là kho QC hoặc kho NG trong hệ thống"
        for question in (either, "Danh sách những kho NG hoặc kho chờ QC?"):
            normalized = normalize_semantic_plan(plan, contracts, question=question)
            self.assertEqual({leaf["value"] for leaf in normalized["filters"][0]["any"]}, {"Có"})
            self.assertIn("warehouse", normalized["dimensions"])
            self.assertEqual(normalized["limit"], 50)
        for question in (
            "Kho QC hoặc kho NG còn tồn mã X?", "Loại kho QC hoặc kho NG",
            "Kho QC hoặc kho NG tại chi nhánh A", "Liệt kê kho QC và kho NG",
        ):
            self.assertEqual(normalize_semantic_plan(plan, contracts, question=question)["filters"], plan["filters"])
        unrelated = dict(plan, filters=[{"field": "warehouse", "op": "eq", "value": "A"}])
        with self.assertRaisesRegex(PlanError, "requested_predicates_not_preserved"):
            normalize_semantic_plan(unrelated, contracts, question=either)

        synthetic = {"named_filters": {"subject": "máy", "predicates": {
            "máy dừng": {"field": "stopped", "op": "eq", "value": "1"},
            "máy bảo trì": {"field": "maintenance", "op": "eq", "value": "1"},
        }}}
        self.assertEqual(
            explicit_named_filter_group("Danh sách máy dừng hoặc máy bảo trì", synthetic),
            [{"any": list(synthetic["named_filters"]["predicates"].values())}],
        )

    def test_rejects_invalid_or_groups_before_normalizing_branches(self):
        contracts = CONFIG["semantic_contracts"]
        qc = {"field": "qc_flag", "op": "eq", "value": "Có"}
        ng = {"field": "ng_flag", "op": "eq", "value": "Có"}
        warehouses = [{"field": "warehouse", "op": "eq", "value": f"SYNTH-{i}"} for i in range(9)]
        for filters in (
            [{"any": []}],
            [{"any": [qc]}],
            [{"any": [qc, {"any": [qc, ng]}]}],
            [{"any": [qc, {"field": "ng_flag", "op": "eq"}]}],
            [{"any": warehouses}],
            [{"any": [*warehouses[:8], ng]}],
            [{"any": [qc, ng], "or": [qc, ng]}],
            {"any": [qc, ng]},
        ):
            with self.subTest(filters=filters), self.assertRaisesRegex(PlanError, "^invalid_filter$"):
                normalize_semantic_plan({"dataset": "warehouse_master", "filters": filters}, contracts)
        for branch in (dict(ng, value=None), dict(ng, value="all"), dict(ng, op="in", value=["Có", None])):
            with self.subTest(branch=branch), self.assertRaisesRegex(PlanError, "invalid_filter_value"):
                normalize_semantic_plan({"dataset": "warehouse_master", "filters": [{"any": [qc, branch]}]}, contracts)
        plan = normalize_semantic_plan({"dataset": "warehouse_master", "filters": [{"any": warehouses[:8]}]}, contracts)
        compiled = compile_query(plan, contracts, {"warehouse_master"}, 11)
        self.assertEqual(compiled.parameters[1:-1], tuple(branch["value"] for branch in warehouses[:8]))

    def test_parses_structured_arguments_and_plan_json(self):
        structured = parse_plan_arguments({
            "dataset": "purchase_requests",
            "dimensions": ["pr_no", "unit"],
            "metrics": ["quantity"],
            "filters": [{"field": "day", "op": "eq", "value": "2026-08-13"}],
        })
        self.assertEqual(structured["dataset"], "purchase_requests")
        self.assertEqual(structured["metrics"], ["quantity"])

        legacy = parse_plan_arguments({
            "plan_json": json.dumps({"dataset": "purchase_requests", "metrics": ["pr_count"]})
        })
        self.assertEqual(legacy["metrics"], ["pr_count"])

    def test_normalizes_dict_filters_missing_unit_order_by_and_metric_in_dims(self):
        contracts = CONFIG["semantic_contracts"]
        raw_plan = {
            "dataset": "mold_cavity_specs",
            "dimensions": ["mold", "cavity", "cycle_sec"],
            "metrics": ["total_shots"],
            "filters": {"mold": "K_QC5-2919-000-V1"},
            "limit": "250",
        }
        norm = normalize_semantic_plan(raw_plan, contracts, max_rows=50)
        self.assertEqual(norm["dimensions"], ["mold"])
        self.assertEqual(norm["metrics"], ["total_shots", "cavity", "cycle_sec"])
        self.assertEqual(norm["filters"], [{"field": "mold", "op": "eq", "value": "K_QC5-2919-000-V1"}])
        self.assertEqual(norm["order_by"], [{"field": "total_shots", "direction": "desc"}])
        self.assertEqual(norm["limit"], 50)
        compiled = compile_query(norm, contracts, {"mold_cavity_specs"}, 11)
        self.assertEqual(compiled.contract_id, "mold_cavity_specs")

    def test_auto_injects_unit_dimension_and_dict_date_range(self):
        contracts = CONFIG["semantic_contracts"]
        raw_plan = {
            "dataset": "purchase_requests",
            "dimensions": ["pr_no", "requester_name"],
            "metrics": ["quantity", "pr_count"],
            "filters": {
                "day": {"from": "2026-08-01", "to": "2026-08-31"},
                "requester_name": "Bá Thành",
            },
        }
        norm = normalize_semantic_plan(raw_plan, contracts, max_rows=50)
        self.assertIn("unit", norm["dimensions"])
        self.assertEqual(norm["order_by"], [{"field": "quantity", "direction": "desc"}])
        self.assertEqual(
            norm["filters"],
            [
                {"field": "day", "op": "gte", "value": "2026-08-01"},
                {"field": "day", "op": "lte", "value": "2026-08-31"},
                {"field": "requester_name", "op": "contains", "value": "Bá Thành"},
            ],
        )
        compiled = compile_query(norm, contracts, {"purchase_requests"}, 11)
        self.assertEqual(compiled.contract_id, "purchase_requests")

    def test_strips_spurious_top_n_code_filter(self):
        contracts = CONFIG["semantic_contracts"]
        raw_plan = {
            "dataset": "mes_ng_defects",
            "dimensions": ["material", "material_name"],
            "metrics": ["ng_qty"],
            "filters": [
                {"field": "day", "op": "gte", "value": "2026-10-01"},
                {"field": "day", "op": "lte", "value": "2026-10-31"},
                {"field": "defect_code", "op": "eq", "value": "5"},
            ],
            "order_by": [{"field": "ng_qty", "direction": "desc"}],
            "limit": 5,
        }
        norm = normalize_semantic_plan(
            raw_plan,
            contracts,
            max_rows=50,
            question="Top 5 mã hàng bị lỗi NG nhiều nhất tháng 10/2026",
        )
        self.assertEqual([f["field"] for f in norm["filters"]], ["day", "day"])

    def test_normalizes_wide_dimensions_and_recovers_dimension_in_metrics(self):
        contracts = CONFIG["semantic_contracts"]
        raw_plan = {
            "dataset": "purchase_requests",
            "dimensions": [
                "creator_name", "creator_user", "day", "department",
                "material", "material_name", "pr_no", "requester",
                "requester_name", "required_date", "status", "unit", "warehouse",
            ],
            "metrics": ["quantity", "material_name"],
            "filters": [{"field": "day", "op": "gte", "value": "2026-08-01"}, {"field": "day", "op": "lte", "value": "2026-08-31"}, {"field": "requester", "op": "eq", "value": "HP2843"}],
        }
        norm = normalize_semantic_plan(raw_plan, contracts, max_rows=50)
        self.assertLessEqual(len(norm["dimensions"]), 10)
        self.assertIn("unit", norm["dimensions"])
        self.assertIn("requester", norm["dimensions"])
        self.assertEqual(norm["metrics"], ["quantity"])
        compiled = compile_query(norm, contracts, {"purchase_requests"}, 11)
        self.assertEqual(compiled.contract_id, "purchase_requests")

    def test_extract_entities_separates_mold_prefix_and_material_code(self):
        from erp_ai.entities import extract_entities
        ent = extract_entities("Khuôn K_425-00107-V2 còn chạy được khoảng bao nhiêu tháng nữa dựa theo FCST của mã 425-00107-2?")
        self.assertEqual(ent["ma_khuon"], "K_425-00107-V2")
        self.assertEqual(ent["ma_vt"], "425-00107-2")


class GoldenReconciliationTests(unittest.TestCase):
    def test_coverage_inventory_does_not_promote_routing_to_scoped_reference(self):
        cases = build_golden_cases() + build_random_cases() + build_holdout_cases() + build_role_cases()
        inventory = _coverage_inventory(cases, CONFIG)
        self.assertEqual(sum(inventory["reference_kinds"].values()), len(cases))
        self.assertEqual(inventory["datasets"]["without_explicit_case"], [])
        self.assertEqual(inventory["reports"]["without_explicit_case"], [])
        self.assertEqual(inventory["roles"]["total"], 7)
        self.assertEqual(len(inventory["roles"]["fully_covered"]), 7)
        self.assertGreaterEqual(len(inventory["datasets"]["with_scoped_sql_reference"]), 20)
        self.assertIn("qc_iqc_lines", inventory["datasets"]["with_scoped_sql_reference"])
        self.assertIn("sales_delivery_lines", inventory["datasets"]["with_scoped_sql_reference"])

        # Invariant: a routing-only or shared-tool case without scoped SQL or explicit expected_report
        # must NEVER be promoted in _coverage_inventory.
        synthetic = [
            GoldenCase(
                case_id="synth_routing_only",
                question="Điều chuyển kho",
                history=(),
                user={"id": "u"},
                expected_statuses=("answered",),
                expected_tools=("query_allowed_records",),
                expected_dataset="warehouse_transfers",
                reconcile_sql="SELECT 1",
                reconcile_check=lambda *_: (True, "ok"),
                reconcile_scoped=False,
            )
        ]
        synth_inv = _coverage_inventory(synthetic, CONFIG)
        self.assertEqual(synth_inv["datasets"]["with_scoped_sql_reference"], [])
        self.assertNotIn("warehouse_transfers", synth_inv["datasets"]["without_explicit_case"])
        self.assertIn("sales_lines", synth_inv["reports"]["without_explicit_case"])

    def test_scoped_holdouts_reject_wrong_missing_extra_and_partial_rows(self):
        cases = {case.case_id: case for case in build_holdout_cases()}
        rows_by_case = {
            "holdout_sales_delivery_qm4_6017": {
                "doc_no": "DOC-1", "day": "2026-09-01", "material": "MAT-1",
                "warehouse": "A", "unit": "PCS", "quantity": 4,
            },
            "holdout_warehouse_qc_or_ng": {"warehouse": "A"},
            "holdout_sales_delivery_paraphrase_doc": {
                "doc_no": "DOC-1", "day": "2026-11-26", "material": "MAT-1",
            },
        }
        for case_id, row in rows_by_case.items():
            with self.subTest(case=case_id):
                case = cases[case_id]
                field = next(iter(row))
                other = dict(row, **{field: "WRONG"})
                evidence = {
                    "contract_id": case.expected_dataset, "status": "complete",
                    "rows": [row], "has_more": False,
                }
                result = {"verified_results": [{"tool": "query_semantic_plan", "result": evidence}]}
                self.assertTrue(case.reconcile_scoped)
                self.assertTrue(case.reconcile_check(result, [row])[0])
                self.assertFalse(case.reconcile_check(result, [other])[0])
                self.assertFalse(case.reconcile_check(result, [row, other])[0])
                self.assertFalse(case.reconcile_check(result, [])[0])
                evidence.update(status="partial", has_more=True)
                self.assertFalse(case.reconcile_check(result, [row])[0])
                evidence.update(status="empty", has_more=False, rows=[])
                self.assertTrue(case.reconcile_check(result, [])[0])

    def test_omitted_document_keys_require_exact_top_level_filters(self):
        case = next(c for c in build_holdout_cases() if c.case_id == "holdout_sales_delivery_paraphrase_doc")
        reference = [{"doc_no": "001-2611-002083", "day": "2026-11-26", "material": "SYNTH-A"}]
        filters = [{"field": field, "op": "eq", "value": reference[0][field]} for field in ("doc_no", "day")]
        evidence = {
            "contract_id": case.expected_dataset, "status": "complete",
            "rows": [{"material": "SYNTH-A"}], "applied_filters": filters,
        }
        result = {"verified_results": [{"tool": "query_semantic_plan", "result": evidence}]}
        self.assertTrue(case.reconcile_check(result, reference)[0])
        evidence["applied_filters"] = [{"any": filters}]
        self.assertFalse(case.reconcile_check(result, reference)[0])
        evidence["applied_filters"] = [dict(filters[0], op="contains"), filters[1]]
        self.assertFalse(case.reconcile_check(result, reference)[0])


class ContextHintsAndToolPruningTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        async def db(sql, params, limits):
            return []
        self.backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 11, "reports": [r["id"] for r in CONFIG["reports"]], "semantic_datasets": list(CONFIG["semantic_contracts"])}},
            db,
        )

    async def test_guard_rejects_regrouped_totals_and_changed_codes_before_querying(self):
        days = [
            {"field": "day", "op": "gte", "value": "2026-10-01"},
            {"field": "day", "op": "lte", "value": "2026-10-31"},
        ]
        cases = [
            (
                "production_orders",
                "Tổng số lượng kế hoạch trong tháng 10/2026 theo từng phân xưởng và đơn vị tính là bao nhiêu?",
                {"dimensions": ["department", "unit"], "metrics": ["wo_count"], "filters": days},
                {"dimensions": ["work_center", "unit"], "metrics": ["planned_qty"], "filters": days},
                "requested_projection_not_preserved",
                {"work_center": "PX1", "unit": "PCS", "planned_qty": 12},
            ),
            (
                "qc_iqc_lines",
                "Đếm số phiếu kiểm tra IQC trong tháng 10/2026 theo kết quả QC",
                {"dimensions": ["qc_result", "material"], "metrics": ["inspection_count"], "filters": days},
                {"dimensions": ["qc_result"], "metrics": ["inspection_count"], "filters": days},
                "requested_projection_not_preserved",
                {"qc_result": "OK", "inspection_count": 4},
            ),
            (
                "purchase_requests",
                "Liệt kê số phiếu đề nghị mua trong tháng 10/2026 của mã người đề nghị HP2843.",
                {"dimensions": ["pr_no"], "metrics": ["pr_count"],
                 "filters": [*days, {"field": "requester", "op": "eq", "value": "HP9999"}]},
                {"dimensions": ["pr_no"], "metrics": ["pr_count"],
                 "filters": [*days, {"field": "requester", "op": "eq", "value": "HP2843"}]},
                "requested_code_not_preserved",
                {"pr_no": "PR-1", "pr_count": 1},
            ),
        ]
        for dataset, question, invalid, valid, error_code, row in cases:
            with self.subTest(dataset=dataset):
                db = AsyncMock(return_value=[row])
                self.backend.db = db

                async def model(messages, specs):
                    plan = invalid
                    if messages[-1]["role"] == "tool":
                        payload = json.loads(messages[-1]["content"])
                        if payload.get("sources"):
                            return {"content": json.dumps({"answer": "Có kết quả.", "source_ids": [payload["sources"][0]["id"]]})}
                        self.assertEqual(payload["error_code"], error_code)
                        db.assert_not_awaited()
                        plan = valid
                    return {"tool_calls": [{
                        "id": f"q-{len(messages)}", "type": "function",
                        "function": {"name": "query_semantic_plan", "arguments": json.dumps({"dataset": dataset, **plan})},
                    }]}

                result = await run_agent(question, user={"id": "u"}, model=model, backend=self.backend)
                self.assertEqual(result["status"], "answered")
                self.assertEqual(result["metrics"]["tool_errors"], 1)
                db.assert_awaited_once()

    async def test_invalid_or_plan_can_be_repaired_before_any_query(self):
        db = AsyncMock(return_value=[{"warehouse": "SYNTH-QC", "warehouse_count": 1}])
        self.backend.db = db
        qc = {"field": "qc_flag", "op": "eq", "value": "1"}
        ng = {"field": "ng_flag", "op": "eq", "value": "true"}

        async def model(messages, specs):
            if messages[-1]["role"] == "tool":
                result = json.loads(messages[-1]["content"])
                if result.get("error"):
                    self.assertEqual(result["error_code"], "invalid_filter")
                    db.assert_not_awaited()
                    branches = [qc, ng]
                else:
                    return {"content": json.dumps({"answer": "Có kho phù hợp.", "source_ids": [result["sources"][0]["id"]]})}
            else:
                branches = [qc, {"any": [qc, ng]}]
            return {"tool_calls": [{
                "id": f"query-{len(messages)}", "type": "function",
                "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                    "dataset": "warehouse_master", "dimensions": ["warehouse"],
                    "filters": [{"any": branches}],
                })},
            }]}

        result = await run_agent(
            "Kho nào là kho QC hoặc kho NG tại chi nhánh A?", user={"id": "u"}, model=model, backend=self.backend,
        )
        self.assertEqual(result["status"], "answered")
        db.assert_awaited_once()
        sql, params, _ = db.await_args.args
        self.assertIn('("qc_flag" = %s OR "ng_flag" = %s)', sql)
        self.assertEqual(params[1:-1], ("Có", "Có"))

    async def test_agent_final_answer_preserves_partial_semantic_table(self):
        self.backend.db = AsyncMock(return_value=[
            {"warehouse": "A", "qc_flag": "Có", "warehouse_count": 1, "__total_rows": 2},
            {"warehouse": "B", "qc_flag": "Có", "warehouse_count": 1, "__total_rows": 2},
        ])

        async def model(messages, specs):
            if messages[-1]["role"] == "tool":
                payload = json.loads(messages[-1]["content"])
                self.assertIn("hint", payload)
                return {"content": json.dumps({"answer": "Đã có kết quả.", "source_ids": [payload["sources"][0]["id"]]})}
            return {"tool_calls": [{
                "id": "q1", "type": "function",
                "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                    "dataset": "warehouse_master", "dimensions": ["warehouse", "qc_flag"], "limit": 1,
                })},
            }]}

        result = await run_agent(
            "Liệt kê kho và cờ QC", user={"id": "u"}, model=model, backend=self.backend,
        )
        self.assertEqual(result["status"], "partial")
        self.assertIn("chỉ hiển thị 1 dòng đầu", result["display_markdown"])

    async def test_agent_binds_declared_or_without_inheriting_prior_scope(self):
        contract = self.backend.config["semantic_contracts"]["warehouse_master"]
        row = dict.fromkeys(contract["default_dimensions"], "SYNTH")
        self.backend.db = AsyncMock(return_value=[dict(row, warehouse_count=1)])
        prior = [{"role": "user", "content": "Các phiếu xuất vật tư TEST-ITEM tháng 9/2026"}]

        async def model(messages, specs):
            if messages[-1]["role"] == "tool":
                payload = json.loads(messages[-1]["content"])
                return {"content": json.dumps({"answer": "Có kho phù hợp.", "source_ids": [payload["sources"][0]["id"]]})}
            seed = json.loads(messages[-1]["content"].split(": ", 1)[1])
            hints = seed["context_hints"]
            self.assertNotIn("dates_inherited_from_history", hints)
            self.assertIn("warehouse_master", hints["requested_filters_by_dataset"])
            self.assertNotIn(prior[0]["content"], [message["content"] for message in messages])
            return {"tool_calls": [{
                "id": "or", "type": "function",
                "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                    "dataset": "warehouse_master", "dimensions": ["warehouse_name"],
                    "filters": [{"field": field, "op": "eq", "value": "Y"} for field in ("qc_flag", "ng_flag")],
                })},
            }]}

        result = await run_agent(
            "Danh sách những kho NG hoặc kho chờ QC?", user={"id": "u"},
            model=model, backend=self.backend, history=prior,
        )
        self.assertEqual(result["status"], "answered")
        self.backend.db.assert_awaited_once()
        sql, params, _ = self.backend.db.await_args.args
        self.assertIn('("ng_flag" = %s OR "qc_flag" = %s)', sql)
        self.assertEqual(params, (11, "Có", "Có", 51))

    def test_context_hints_inherit_dates_across_multiturn_followups(self):
        history = [
            {"role": "user", "content": "13/8/2026 , Bá Thành đã đặt mua những gì"},
            {"role": "assistant", "content": "Không có dữ liệu."},
            {"role": "user", "content": "viết phiếu mua hàng ấy"},
        ]
        hints = extract_context_hints(
            "nhân viên công ty mà, không phải khách",
            history=history,
            datasets=self.backend.semantic_datasets_for({"id": "u"}),
        )
        self.assertEqual(hints["detected_dates_iso"], ["2026-08-13"])
        self.assertTrue(hints["dates_inherited_from_history"])
        self.assertTrue(hints["employee_lookup_suggested"])
        ds_ids = [d["id"] for d in hints["recommended_datasets"]]
        self.assertIn("purchase_requests", ds_ids)
        self.assertIn("purchase_order_lines", ds_ids)

    async def test_entity_role_lock_and_scoped_probe_with_or_filters_and_ambiguity(self):
        from erp_ai.context_hints import resolve_turn_context, select_active_history
        from erp_ai.semantic_retriever import rank_datasets

        # 1. Explicit entity role in question rejects wrong column BEFORE DB runs.
        db_role = AsyncMock(return_value=[{"doc_no": "001-2609-000027", "material": "QM4-6017-000", "delivery_count": 1, "__total_rows": 1}])
        self.backend.db = db_role

        async def bad_role_model(messages, specs):
            if messages[-1]["role"] == "tool":
                payload = json.loads(messages[-1]["content"])
                if payload.get("sources"):
                    return {"content": json.dumps({"answer": "OK.", "source_ids": [payload["sources"][0]["id"]]})}
                self.assertEqual(payload["error_code"], "requested_code_not_preserved")
                db_role.assert_not_awaited()
                return {"tool_calls": [{"id": "c2", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                    "dataset": "sales_delivery_lines",
                    "dimensions": ["doc_no", "material"],
                    "metrics": ["delivery_count"],
                    "filters": [
                        {"field": "day", "op": "gte", "value": "2026-09-01"},
                        {"field": "day", "op": "lte", "value": "2026-09-15"},
                        {"field": "material", "op": "eq", "value": "QM4-6017-000"},
                    ],
                })}}]}
            return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                "dataset": "sales_delivery_lines",
                "dimensions": ["doc_no", "material"],
                "metrics": ["delivery_count"],
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-09-01"},
                    {"field": "day", "op": "lte", "value": "2026-09-15"},
                    {"field": "doc_no", "op": "eq", "value": "QM4-6017-000"},
                ],
            })}}]}

        res_role = await run_agent(
            "Các phiếu xuất của vật tư QM4-6017-000 từ 2026-09-01 đến 2026-09-15",
            user={"id": "u"},
            model=bad_role_model,
            backend=self.backend,
        )
        self.assertEqual(res_role["status"], "answered")
        db_role.assert_awaited_once()

        # 2. Probe preserves ALL active filters (including 'any' OR groups) and never overrides explicit roles or multi-match ambiguity.
        captured_probe: list[tuple[str, tuple]] = []

        async def probe_db(sql, params, limits):
            if "AS _probe" in sql:
                captured_probe.append((sql, params))
                if "WITH _scoped AS (" in sql:
                    return [
                        {"val": None, "matched_field": "material", "matched_val": "X123"},
                        {"val": None, "matched_field": "lot_no", "matched_val": "X123"},
                    ]
                return []
            return []

        self.backend.db = probe_db
        # Generic query ("tra mã X123") matching 2+ columns returns ambiguity clarification hint (no rewrite).
        ambig_hint = await self.backend._probe_distinct_filter_values(
            self.backend.config["semantic_contracts"]["warehouse_stock_detail_ledger"],
            {
                "dataset": "warehouse_stock_detail_ledger",
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-10"},
                    {"any": [
                        {"field": "warehouse", "op": "eq", "value": "KHOQC01"},
                        {"field": "warehouse", "op": "eq", "value": "KHO-NG"},
                    ]},
                    {"field": "doc_no", "op": "eq", "value": "X123"},
                ],
            },
            11,
            Limits(),
            question="Tra mã X123 từ 2026-10-01 đến 2026-10-10",
        )
        self.assertEqual(len(captured_probe), 1)
        self.assertIn('("warehouse" = %s OR "warehouse" = %s)', captured_probe[0][0])
        self.assertIn("KHOQC01", captured_probe[0][1])
        self.assertIn("KHO-NG", captured_probe[0][1])
        self.assertIn("nhiều trường", ambig_hint)
        self.assertNotIn("HÃY GỌI LẠI NGAY", ambig_hint)

        # Explicit role ("số phiếu X123") suppresses cross-field probing completely.
        captured_probe.clear()
        explicit_hint = await self.backend._probe_distinct_filter_values(
            self.backend.config["semantic_contracts"]["warehouse_stock_detail_ledger"],
            {
                "dataset": "warehouse_stock_detail_ledger",
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                    {"field": "day", "op": "lte", "value": "2026-10-10"},
                    {"field": "doc_no", "op": "eq", "value": "X123"},
                ],
            },
            11,
            Limits(),
            question="Tra số phiếu X123 từ 2026-10-01 đến 2026-10-10",
        )
        self.assertNotIn("WITH _scoped AS (", captured_probe[0][0])
        self.assertEqual(explicit_hint, "")

        # 3. Standalone entity-less turns do NOT inherit stale entities/dates, while real follow-ups still do.
        prior_turn = [
            {"role": "user", "content": "Các phiếu xuất kho bán hàng của vật tư QM4-6017-000 ngày 2026-11-26"},
            {"role": "assistant", "content": "Đã liệt kê."},
        ]
        ctx_qc = resolve_turn_context("Liệt kê tất cả kho QC hoặc kho NG", prior_turn)
        self.assertFalse(ctx_qc["inherits_prior_topic"])
        self.assertEqual(ctx_qc["detected_entities"], {})
        self.assertEqual(ctx_qc["detected_dates_iso"], [])
        self.assertEqual(select_active_history("Danh sách các máy đúc đang dùng", prior_turn), [])

        ctx_all_wh = resolve_turn_context(
            "vậy ở tất cả các kho của mã này thì sao?",
            [{"role": "user", "content": "Tồn kho mã QM4-6017-000 tại kho KHOTP01 ngày 2026-11-26"}],
        )
        self.assertTrue(ctx_all_wh["inherits_prior_topic"])
        self.assertEqual(ctx_all_wh["detected_entities"].get("ma_vt"), "QM4-6017-000")
        self.assertNotIn("ma_kho", ctx_all_wh["detected_entities"])

        # 4. Data-grain retrieval promotes specialized child contracts when user specifies their grain.
        datasets = self.backend.semantic_datasets_for({"id": "u"}, include_cues=True)
        contracts = self.backend.config["semantic_contracts"]
        ranked_serial = [
            ds["id"] for _, ds in rank_datasets(
                "Phiếu xuất kho bán hàng số 001-2611-002083 ngày 2026-11-26 gồm những serial tem nào?",
                datasets=datasets, contracts=contracts, vector_hits=(),
            )[:3]
        ]
        self.assertEqual(ranked_serial[0], "sales_delivery_serials")
        ranked_ledger = [
            ds["id"] for _, ds in rank_datasets(
                "Phát sinh nhập xuất kho theo vị trí kho và số lô tháng 10/2026",
                datasets=datasets, contracts=contracts, vector_hits=(),
            )[:3]
        ]
        self.assertEqual(ranked_ledger[0], "warehouse_stock_detail_ledger")

    async def test_multimetric_turn_nudges_and_blocks_false_answered_when_oee_omitted(self):
        async def mes_db(sql, params, limits):
            if "WITH _left AS (" in sql:
                return [{"machine": "DUC-0065", "stop_minutes": 120.0, "unit": "PCS", "complete_qty": 500}]
            return [{"machine": "DUC-0065", "oee_pct": 81.2}]

        self.backend.db = mes_db
        q_3way = "Top 5 máy dừng lâu nhất tháng 10/2026 kèm sản lượng hoàn thành thực tế và OEE từng máy"
        days = [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]

        # Case A: model omits mes_oee_daily first, gets nudged, fetches mes_oee_daily, then succeeds as 'answered'.
        step = 0

        async def recover_oee_model(messages, specs):
            nonlocal step
            step += 1
            if step == 1:
                return {"tool_calls": [{"id": "j1", "type": "function", "function": {"name": "query_semantic_join", "arguments": json.dumps({
                    "left": {"dataset": "mes_downtime_lines", "dimensions": ["machine"], "metrics": ["stop_minutes"], "filters": days, "limit": 5},
                    "right": {"dataset": "mes_production_output", "dimensions": ["machine", "unit"], "metrics": ["complete_qty"], "filters": days},
                    "join_on": "machine",
                })}}]}
            if step == 2:
                src = json.loads(messages[-1]["content"])["sources"][0]["id"]
                return {"content": json.dumps({"answer": "Đã có dừng máy và sản lượng.", "source_ids": [src]})}
            if step == 3:
                self.assertIn("OEE", messages[-1]["content"])
                return {"tool_calls": [{"id": "o1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                    "dataset": "mes_oee_daily", "dimensions": ["machine"], "metrics": ["oee_pct"], "filters": days,
                })}}]}
            src = json.loads(messages[-1]["content"])["sources"][0]["id"]
            return {"content": json.dumps({"answer": "Đã tổng hợp đủ dừng máy, sản lượng và OEE.", "source_ids": [src]})}

        res_ok = await run_agent(q_3way, user={"id": "u"}, model=recover_oee_model, backend=self.backend)
        self.assertEqual(res_ok["status"], "answered")
        self.assertEqual(len(res_ok["verified_results"]), 2)

        # Case B: model ignores nudge and still omits OEE -> MUST return 'partial', never 'answered'.
        async def drop_oee_model(messages, specs):
            if messages[-1]["role"] == "tool":
                src = json.loads(messages[-1]["content"])["sources"][0]["id"]
                return {"content": json.dumps({"answer": "Đã có dừng máy và sản lượng.", "source_ids": [src]})}
            if any(m["role"] == "assistant" for m in messages):
                return {"content": json.dumps({"answer": "Không tra được thêm.", "source_ids": []})}
            return {"tool_calls": [{"id": "j1", "type": "function", "function": {"name": "query_semantic_join", "arguments": json.dumps({
                "left": {"dataset": "mes_downtime_lines", "dimensions": ["machine"], "metrics": ["stop_minutes"], "filters": days, "limit": 5},
                "right": {"dataset": "mes_production_output", "dimensions": ["machine", "unit"], "metrics": ["complete_qty"], "filters": days},
                "join_on": "machine",
            })}}]}

        res_partial = await run_agent(q_3way, user={"id": "u"}, model=drop_oee_model, backend=self.backend)
        self.assertEqual(res_partial["status"], "partial")
        self.assertIn("OEE", res_partial["answer"])

    async def test_seven_department_roles_enforce_isolation_and_allowed_scope(self):
        from scripts.eval_erp_golden import _build_eval_grants

        grants = _build_eval_grants(CONFIG)
        db = AsyncMock(return_value=[])
        role_backend = ReportBackend(ROOT, copy.deepcopy(CONFIG), grants, db)
        for case in build_role_cases():
            with self.subTest(case=case.case_id):
                if case.forbidden_datasets:
                    ds_forbidden = case.forbidden_datasets[0]
                    res = await role_backend.execute(
                        "query_semantic_plan",
                        {
                            "dataset": ds_forbidden,
                            "dimensions": ["day"],
                            "metrics": [next(iter(CONFIG["semantic_contracts"][ds_forbidden]["metrics"]))],
                            "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}],
                        },
                        case.user,
                        Limits(),
                    )
                    self.assertEqual(res.get("error_code"), "dataset_forbidden")
                    for suggested in res.get("suggested_datasets") or ():
                        self.assertIn(suggested["id"], grants[case.user["id"]]["semantic_datasets"])
                elif case.expected_dataset:
                    allowed_ids = {d["id"] for d in role_backend.semantic_datasets_for(case.user, include_cues=False)}
                    self.assertIn(case.expected_dataset, allowed_ids)

    def test_model_specs_prunes_23_tools_to_focused_subset(self):
        specs = self.backend.model_specs(
            "Top 5 máy có OEE trung bình cao nhất tháng 10/2026",
            user={"id": "u"},
        )
        names = [s["function"]["name"] for s in specs]
        self.assertEqual(len(names), 5)
        self.assertIn("query_semantic_plan", names)
        self.assertNotIn("query_mold_profile", names)
        self.assertNotIn("query_qc_status", names)
        semantic_spec = next(s for s in specs if s["function"]["name"] == "query_semantic_plan")
        self.assertIn("dataset", semantic_spec["function"]["parameters"]["properties"])

    async def test_structured_semantic_plan_runs_through_agent_and_presentation(self):
        async def db(sql, params, limits):
            return [
                {"pr_no": "PR-1", "requester_name": "Nguyễn Bá Thành", "unit": "PCS", "quantity": 5, "pr_count": 1}
            ]
        self.backend.db = db
        seen_specs = []

        async def model(messages, specs):
            seen_specs.append(specs)
            if messages[-1]["role"] != "tool":
                return {
                    "tool_calls": [{
                        "id": "c1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "purchase_requests",
                                "dimensions": ["pr_no", "requester_name"],
                                "metrics": ["quantity", "pr_count"],
                                "filters": {"day": "2026-08-13"},
                            }),
                        },
                    }]
                }
            res = json.loads(messages[-1]["content"])
            return {"content": json.dumps({"answer": "Có 1 phiếu PR-1.", "source_ids": [res["sources"][0]["id"]]})}

        result = await run_agent(
            "Phiếu đề nghị mua hàng ngày 13/8/2026",
            user={"id": "u"},
            model=model,
            backend=self.backend,
            limits=Limits(),
        )
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["blocks"][1]["type"], "table")
        self.assertEqual(result["blocks"][1]["rows"][0]["pr_no"], "PR-1")
        self.assertLessEqual(len(seen_specs[0]), 6)

    async def test_empty_semantic_result_preserves_contract_notes(self):
        async def db(sql, params, limits):
            return []
        self.backend.db = db
        async def model(messages, specs):
            return {
                "tool_calls": [{
                    "id": "c1",
                    "type": "function",
                    "function": {
                        "name": "query_semantic_plan",
                        "arguments": json.dumps({
                            "dataset": "gl_account_movements",
                            "dimensions": ["account", "partner"],
                            "metrics": ["debit_vnd", "credit_vnd"],
                            "filters": [
                                {"field": "day", "op": "gte", "value": "2026-10-01"},
                                {"field": "day", "op": "lte", "value": "2026-10-31"},
                                {"field": "account", "op": "eq", "value": "131"},
                                {"field": "partner", "op": "eq", "value": "KH0034"},
                            ],
                        }),
                    },
                }]
            }
        result = await run_agent(
            "Tổng công nợ phải thu tài khoản 131 của khách KH0034 cuối tháng 10/2026 là bao nhiêu?",
            user={"id": "u"},
            model=model,
            backend=self.backend,
            limits=Limits(),
        )
        self.assertEqual(result["status"], "empty")
        self.assertIn("2024-09-06", result["display_markdown"])
        self.assertNotIn("các dòng trên là kết quả đã xác minh", result["display_markdown"])

    async def test_contract_metadata_aliases_default_dims_and_prefix_hint(self):
        contracts = CONFIG["semantic_contracts"]
        norm = normalize_semantic_plan(
            {
                "dataset": "mold_cavity_specs",
                "metrics": ["cavity"],
                "filters": [
                    {"field": "mold", "op": "eq", "value": "K_425-00107-V2"},
                    {"field": "primary_flag", "op": "eq", "value": "true"},
                ],
            },
            contracts,
            max_rows=50,
        )
        self.assertEqual(norm["dimensions"], ["mold", "material"])
        self.assertEqual(norm["filters"][1]["value"], "1")

        async def empty_db(sql, params, limits):
            return []
        self.backend.db = empty_db
        res = await self.backend.execute(
            "query_semantic_plan",
            {
                "dataset": "production_forecast_demand",
                "dimensions": ["material", "unit"],
                "metrics": ["quantity"],
                "filters": [
                    {"field": "material", "op": "eq", "value": "425-00107-2"},
                    {"field": "day", "op": "gte", "value": "2026-11-25"},
                    {"field": "day", "op": "lte", "value": "2027-06-30"},
                ],
            },
            {"id": "u"},
            Limits(),
        )
        self.assertIn("425-00107", res.get("hint", ""))

    async def test_purchase_requests_accepts_required_date_and_alternate_hint(self):
        contracts = CONFIG["semantic_contracts"]
        compiled = compile_query(
            {
                "dataset": "purchase_requests",
                "dimensions": ["pr_no", "day", "required_date", "material", "unit"],
                "metrics": ["quantity", "pr_count"],
                "filters": [
                    {"field": "required_date", "op": "eq", "value": "2026-08-13"},
                    {"field": "requester", "op": "eq", "value": "HP2843"},
                ],
                "order_by": [{"field": "pr_no", "direction": "asc"}],
                "limit": 20,
            },
            contracts,
            {"purchase_requests"},
            11,
        )
        self.assertEqual(compiled.contract_id, "purchase_requests")

        async def empty_db(sql, params, limits):
            return []
        self.backend.db = empty_db
        res = await self.backend.execute(
            "query_semantic_plan",
            {
                "dataset": "purchase_requests",
                "dimensions": ["pr_no", "unit"],
                "metrics": ["quantity"],
                "filters": [
                    {"field": "day", "op": "eq", "value": "2026-08-13"},
                    {"field": "requester", "op": "eq", "value": "HP2843"},
                ],
            },
            {"id": "u"},
            Limits(),
        )
        self.assertIn("required_date", res.get("hint", ""))

    def test_normalizes_null_limit_and_empty_metrics(self):
        contracts = CONFIG["semantic_contracts"]
        norm = normalize_semantic_plan(
            {
                "dataset": "purchase_requests",
                "dimensions": ["pr_no", "day", "required_date", "material"],
                "metrics": [],
                "filters": [
                    {"field": "required_date", "op": "eq", "value": "2026-08-13"},
                    {"field": "requester", "op": "eq", "value": "HP2843"},
                ],
                "order_by": [],
                "limit": None,
            },
            contracts,
            max_rows=50,
        )
        self.assertEqual(norm["metrics"], ["quantity", "pr_count"])
        self.assertIn("unit", norm["dimensions"])
        self.assertEqual(norm["limit"], 50)
        compiled = compile_query(norm, contracts, {"purchase_requests"}, 11)
        self.assertEqual(compiled.contract_id, "purchase_requests")


class DirectPipeTests(unittest.IsolatedAsyncioTestCase):
    def _load_pipe_module(self):
        # Provide lightweight fastapi stub if run outside Open WebUI container.
        if "fastapi" not in sys.modules:
            fastapi_mod = types.ModuleType("fastapi")
            responses_mod = types.ModuleType("fastapi.responses")
            responses_mod.HTMLResponse = object
            fastapi_mod.responses = responses_mod
            sys.modules["fastapi"] = fastapi_mod
            sys.modules["fastapi.responses"] = responses_mod
        spec = importlib.util.spec_from_file_location("agent_pipe", ROOT / "functions/htmp_erp_agent_pipe.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    async def test_pipe_emits_rich_ui_embed_and_strips_cjk_without_outer_llm(self):
        mod = self._load_pipe_module()
        pipe = mod.Pipe()
        emitted = []

        async def emitter(event):
            emitted.append(event)

        fake_result = {
            "status": "answered",
            "answer": "Tổng hợp được 1 dòng dữ liệu. 瞬间测试",
            "display_markdown": "| Mã |\n| --- |\n| A |",
            "blocks": [
                {"type": "summary", "text": "Tổng hợp được 1 dòng.", "source_ids": ["records:1"]},
                {"type": "table", "title": "Bảng test", "columns": [{"key": "a", "label": "A", "type": "text"}], "rows": [{"a": "1"}], "source_ids": ["records:1"]},
            ],
        }
        with patch.object(mod, "answer", AsyncMock(return_value=fake_result)) as mock_answer, \
             patch.object(mod, "build_downloads", return_value=[]), \
             patch.object(mod, "render_erp_embed", return_value="<html>table</html>"):
            reply = await pipe.pipe(
                {
                    "messages": [
                        {"role": "system", "content": "ignored"},
                        {"role": "user", "content": "13/8/2026 Bá Thành đặt mua gì?"},
                        {"role": "assistant", "content": "Không có dữ liệu."},
                        {"role": "user", "content": "viết phiếu mua hàng ấy"},
                    ]
                },
                __user__={"id": "u1"},
                __event_emitter__=emitter,
            )
        mock_answer.assert_awaited_once()
        q, u, hist = mock_answer.call_args.args[:3]
        self.assertEqual(q, "viết phiếu mua hàng ấy")
        self.assertEqual(u, {"id": "u1"})
        self.assertEqual(len(hist), 2)
        self.assertNotIn("瞬间", reply)
        self.assertTrue(any(ev.get("type") == "embeds" for ev in emitted))

        # Headless API mode (__event_emitter__=None) returns display_markdown directly.
        with patch.object(mod, "answer", AsyncMock(return_value=fake_result)), \
             patch.object(mod, "build_downloads", return_value=[]), \
             patch.object(mod, "render_erp_embed", return_value="<html>table</html>"):
            headless_reply = await pipe.pipe({"messages": [{"role": "user", "content": "test"}]})
        self.assertIn("| Mã |", headless_reply)


if __name__ == "__main__":
    unittest.main()
