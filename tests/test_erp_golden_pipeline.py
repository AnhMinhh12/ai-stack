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
from erp_ai.semantic_request import RequestPlanError, explicit_named_filter_group, require_semantic_request
from scripts.eval_erp_golden import (
    GoldenCase, _coverage_inventory, _has_report_result, build_golden_cases,
    build_holdout_cases, build_random_cases, build_role_cases,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/erp-agent.json").read_text())


class SemanticNormalizerTests(unittest.TestCase):
    def test_parenthetical_type_label_is_not_a_document_or_material_value(self):
        contracts = CONFIG["semantic_contracts"]
        for dataset, marker, field, question in (
            ("sales_order_lines", "SO1", "doc_no", "Tổng hợp đơn đặt hàng bán (SO1) trong tháng 10/2026"),
            ("purchase_receipt_lines", "PR1", "material", "Tổng hợp phiếu nhập mua hàng (PR1) trong tháng 10/2026"),
        ):
            with self.subTest(dataset=dataset):
                condition = {"field": field, "op": "eq", "value": marker}
                plan = {"dataset": dataset, "metrics": ["quantity"], "filters": [condition]}
                self.assertEqual(normalize_semantic_plan(plan, contracts, question=question)["filters"], [])
                explicit = f"{question} của mã {marker}"
                self.assertEqual(normalize_semantic_plan(plan, contracts, question=explicit)["filters"], [condition])
                compound = [{"any": [condition, {"field": field, "op": "eq", "value": "CODE-2"}]}]
                self.assertEqual(normalize_semantic_plan(plan | {"filters": compound}, contracts, question=question)["filters"], compound)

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
    def test_scoped_references_bind_the_same_identity_in_each_branch(self):
        cases = build_golden_cases() + build_random_cases() + build_holdout_cases() + build_role_cases()
        for case in cases:
            if not case.reconcile_scoped:
                continue
            with self.subTest(case=case.case_id):
                self.assertIn("%(erp_user_id)s", case.reconcile_sql)
                self.assertNotIn("%s", case.reconcile_sql)
                # Validate placeholder names, including references with repeated bindings.
                case.reconcile_sql % {"erp_user_id": 1}

    def test_shared_report_tool_requires_a_result_for_the_expected_report(self):
        case = next(c for c in build_random_cases() if c.expected_report == "sales_lines")
        report = next(r for r in CONFIG["reports"] if r["id"] == "sales_lines")
        item = {"tool": "query_allowed_records", "arguments": {"report_id": "receipt_lines"}, "result": {"rows": []}}
        result = {"verified_results": [item]}
        self.assertFalse(_has_report_result(case, result, report))
        item["arguments"]["report_id"] = "sales_lines"
        self.assertTrue(_has_report_result(case, result, report))
        item["tool"] = "describe_table"
        self.assertFalse(_has_report_result(case, result, report))

    def test_coverage_inventory_does_not_promote_routing_to_scoped_reference(self):
        cases = build_golden_cases() + build_random_cases() + build_holdout_cases() + build_role_cases()
        inventory = _coverage_inventory(cases, CONFIG)
        self.assertEqual(sum(inventory["reference_kinds"].values()), len(cases))
        self.assertEqual(inventory["datasets"]["without_explicit_case"], [])
        self.assertEqual(inventory["reports"]["without_explicit_case"], [])
        self.assertEqual(inventory["roles"]["total"], 7)
        self.assertEqual(len(inventory["roles"]["fully_covered"]), 7)
        self.assertEqual(len(inventory["datasets"]["with_scoped_sql_reference"]), 69)
        self.assertEqual(len(inventory["reports"]["with_scoped_sql_reference"]), 21)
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
            (
                "purchase_receipt_lines",
                "Tổng số lượng nhập mua hàng (PR1) trong tháng 10/2026 theo mã kho và đơn vị tính là bao nhiêu?",
                {"dimensions": ["warehouse", "unit"], "metrics": ["quantity"],
                 "filters": [*days, {"field": "material", "op": "eq", "value": "PR1"}]},
                {"dimensions": ["warehouse", "unit"], "metrics": ["quantity"], "filters": days},
                "ungrounded_code_filter",
                {"warehouse": "K01", "unit": "PCS", "quantity": 12},
            ),
            (
                "mes_downtime_lines",
                "Thống kê thời gian dừng máy trong tháng 10/2026 theo nhóm nguyên nhân dừng máy.",
                {"dimensions": ["reason_group", "reason_name"], "metrics": ["stop_minutes"], "filters": days, "limit": 10},
                {"dimensions": ["reason_group"], "metrics": ["stop_minutes"], "filters": days, "limit": 10},
                "requested_projection_not_preserved",
                {"reason_group": "Bảo trì", "stop_minutes": 42},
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
                if valid.get("limit") == 10:
                    args = json.loads(result["verified_results"][0]["arguments"]["plan_json"])
                    self.assertEqual(args["limit"], Limits().rows)

    def test_grounded_code_filters_preserve_explicit_or_and_active_context(self):
        plan = {"dataset": "warehouse_master", "dimensions": ["warehouse"], "filters": [
            {"any": [{"field": "warehouse", "op": "eq", "value": code} for code in ("K01", "K02")]},
        ]}
        require_semantic_request("Tra kho K01 hoặc K02", [plan], CONFIG)
        inherited_plan = dict(plan, filters=[{"field": "warehouse", "op": "eq", "value": "K01"}])
        require_semantic_request("Tên kho đó là gì?", [inherited_plan], CONFIG, inherited_codes=("K01",))
        with self.assertRaisesRegex(PlanError, "ungrounded_code_filter"):
            require_semantic_request("Tra K01", [plan], CONFIG)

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
                return [{"machine": "DUC-0065", "stop_minutes": 120.0, "complete_qty": 500}]
            return [{"machine": "DUC-0065", "oee_pct": 81.2}]

        self.backend.db = mes_db
        q_3way = "Top 5 máy dừng lâu nhất tháng 10/2026 kèm sản lượng hoàn thành thực tế tính bằng PCS và OEE từng máy"
        days = [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]

        # Case A: model omits mes_oee_daily first, gets nudged, fetches mes_oee_daily, then succeeds as 'answered'.
        step = 0

        async def recover_oee_model(messages, specs):
            nonlocal step
            step += 1
            if step == 1:
                return {"tool_calls": [{"id": "j1", "type": "function", "function": {"name": "query_semantic_join", "arguments": json.dumps({
                    "left": {"dataset": "mes_downtime_lines", "dimensions": ["machine"], "metrics": ["stop_minutes"], "filters": days, "limit": 5},
                    "right": {"dataset": "mes_production_output", "dimensions": ["machine"], "metrics": ["complete_qty"], "filters": [*days, {"field": "unit", "op": "eq", "value": "PCS"}]},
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
                "right": {"dataset": "mes_production_output", "dimensions": ["machine"], "metrics": ["complete_qty"], "filters": [*days, {"field": "unit", "op": "eq", "value": "PCS"}]},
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

    async def test_report_only_specs_table_marker_and_latest_lookup_fixes(self):
        from erp_ai.semantic_request import requests_full_grouping

        # 1. Report-only grants exclude semantic tools and surface retired legacy reports with cues.
        report_only_backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"reports_only": {"erp_user_id": 11, "reports": [r["id"] for r in CONFIG["reports"]], "semantic_datasets": []}},
            AsyncMock(return_value=[]),
        )
        fc_names = [s["function"]["name"] for s in report_only_backend.model_specs("Xem dự báo đơn hàng PO của mã QC7-5146-000.", user={"id": "reports_only"})]
        self.assertIn("query_forecast_po", fc_names)
        self.assertNotIn("query_semantic_plan", fc_names)
        self.assertNotIn("search_semantic_datasets", fc_names)
        mold_names = [s["function"]["name"] for s in report_only_backend.model_specs("Hồ sơ khuôn của mã K_425-00107-V2 và sản phẩm 425-00107-2.", user={"id": "reports_only"})]
        self.assertIn("query_mold_profile", mold_names)
        self.assertNotIn("query_semantic_plan", mold_names)

        # 2. Source table marker in parentheses triggers marker-specific drop-filter hint, and trailing period keeps full grouping.
        q_ct70 = "Thống kê sổ chi tiết nhập xuất kho theo vị trí và mã nhập xuất (ct70bsp) trong tháng 10/2026."
        contracts = CONFIG["semantic_contracts"]
        self.assertTrue(requests_full_grouping(q_ct70, [contracts["warehouse_stock_detail_ledger"]], CONFIG["field_catalog"]))
        bad_ct70 = {
            "dataset": "warehouse_stock_detail_ledger",
            "dimensions": ["location", "txn_code", "unit"],
            "metrics": ["in_qty", "out_qty"],
            "filters": [
                {"field": "material", "op": "eq", "value": "CT70BSP"},
                {"field": "day", "op": "gte", "value": "2026-10-01"},
                {"field": "day", "op": "lte", "value": "2026-10-31"},
            ],
        }
        with self.assertRaises(PlanError) as err_ctx:
            require_semantic_request(q_ct70, [bad_ct70], CONFIG)
        self.assertEqual(str(err_ctx.exception), "ungrounded_code_filter")
        self.assertIn("tên bảng", getattr(err_ctx.exception, "hint", ""))

        # 3. Document-key and latest-record lookups waive date bounds only when declared & explicitly requested.
        latest_po_plan = {
            "dataset": "purchase_order_lines",
            "dimensions": ["po_no", "day", "unit"],
            "metrics": ["avg_price_vnd"],
            "filters": [{"field": "material", "op": "eq", "value": "ABS014B"}],
            "order_by": [{"field": "day", "direction": "desc"}],
            "limit": 1,
        }
        q_latest_po = "Giá mua của mã nhựa ABS014B hiện tại theo bảng giá nhà cung cấp là bao nhiêu và đơn PO gần nhất mua giá nào?"
        require_semantic_request(q_latest_po, [latest_po_plan], CONFIG)
        compiled_po = compile_query(latest_po_plan, contracts, {"purchase_order_lines"}, 11)
        self.assertIn("ABS014B", compiled_po.parameters)
        with self.assertRaisesRegex(PlanError, "bounded_date_range_required"):
            require_semantic_request("Giá mua trung bình mã nhựa ABS014B theo PO là bao nhiêu?", [latest_po_plan], CONFIG)

        # 4. Multi-part price+PO query nudges omitted purchase_order_lines and marks explicit clarification as partial.
        async def two_part_db(sql, params, limits):
            if "public.ph94" in sql:
                return [{"po_no": "001-2604-000609", "day": "2026-04-24", "unit": "KG", "avg_price_vnd": 82673, "__total_rows": 1}]
            return []

        self.backend.db = two_part_db
        step = 0

        async def nudge_price_po_model(messages, specs):
            nonlocal step
            step += 1
            if step == 1:
                return {"tool_calls": [{"id": "p1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                    "dataset": "purchase_prices_current", "dimensions": ["supplier_name", "unit"], "metrics": ["unit_price_vnd"],
                    "filters": [{"field": "material", "op": "eq", "value": "ABS014B"}], "order_by": [{"field": "unit_price_vnd", "direction": "desc"}], "limit": 5,
                })}}]}
            if step == 2:
                return {"content": json.dumps({"answer": "Chưa có giá hiện hành; cần thêm ngày cho PO.", "source_ids": []})}
            if step == 3:
                self.assertIn("purchase_order_lines", messages[-1]["content"])
                return {"tool_calls": [{"id": "p2", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps(latest_po_plan)}}]}
            sids = [s["id"] for v in json.loads(messages[-1]["content"]).get("sources", []) for s in ([v] if isinstance(v, dict) else [])]
            return {"content": json.dumps({"answer": "Đơn PO gần nhất có giá 82.673 VND.", "source_ids": sids})}

        res_two = await run_agent(q_latest_po, user={"id": "u"}, model=nudge_price_po_model, backend=self.backend)
        self.assertEqual(res_two["status"], "answered")
        self.assertEqual([v["result"]["contract_id"] for v in res_two["verified_results"]], ["purchase_prices_current", "purchase_order_lines"])

        async def ask_period_after_verified_model(messages, specs):
            if messages[-1]["role"] == "tool":
                return {"content": json.dumps({"answer": "Vui lòng cho biết khoảng ngày cần xem cho phần còn lại?", "source_ids": []})}
            if any(m["role"] == "assistant" for m in messages):
                return {"content": json.dumps({"answer": "Vui lòng cho biết khoảng ngày cần xem cho phần còn lại?", "source_ids": []})}
            return {"tool_calls": [{"id": "p1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({
                "dataset": "purchase_prices_current", "dimensions": ["supplier_name", "unit"], "metrics": ["unit_price_vnd"],
                "filters": [{"field": "material", "op": "eq", "value": "ABS014B"}], "order_by": [{"field": "unit_price_vnd", "direction": "desc"}], "limit": 5,
            })}}]}

        res_partial = await run_agent("Giá mua của mã ABS014B hiện tại theo bảng giá nhà cung cấp?", user={"id": "u"}, model=ask_period_after_verified_model, backend=self.backend)
        self.assertEqual(res_partial["status"], "partial")

        # 5. Forbidden-field errors suggest allowed datasets supporting those fields (and never leak forbidden ones).
        err_wrong_ds = await self.backend.execute(
            "query_semantic_plan",
            {
                "dataset": "sales_order_lines",
                "dimensions": ["doc_no"],
                "metrics": ["quantity"],
                "filters": [{"field": "day", "op": "eq", "value": "2026-08-13"}, {"field": "requester_name", "op": "contains", "value": "Bá Thành"}],
            },
            {"id": "u"},
            Limits(),
            question="13/8/2026 , Bá Thành đã đặt mua những gì",
        )
        self.assertEqual(err_wrong_ds.get("error_code"), "filter_forbidden")
        suggested_ids = [d["id"] for d in err_wrong_ds.get("suggested_datasets") or ()]
        self.assertIn("purchase_order_lines", suggested_ids)
        self.assertIn("purchase_requests", suggested_ids)

        err_specialized = await self.backend.execute(
            "query_semantic_plan",
            {
                "dataset": "sales_delivery_lots",
                "dimensions": ["day", "doc_no", "status_name"],
                "metrics": ["line_count"],
                "filters": [
                    {"field": "day", "op": "gte", "value": "2026-11-20"},
                    {"field": "day", "op": "lte", "value": "2026-11-26"},
                ],
            },
            {"id": "u"},
            Limits(),
            question="Thống kê chỉ thị lô xuất trên Lệnh giao hàng TO2 (ct96lo) từ ngày 20/11/2026 đến 26/11/2026.",
        )
        self.assertEqual(err_specialized.get("error_code"), "dimension_forbidden")
        self.assertNotIn("suggested_datasets", err_specialized)

        # 6. Out-of-scope domain queries for restricted roles surface permission_scope_warning without unrelated datasets,
        # while allowed report lookups (e.g. finance -> sales_order_price_gaps) are not blocked.
        from scripts.eval_erp_golden import _build_eval_grants
        role_backend = ReportBackend(ROOT, copy.deepcopy(CONFIG), _build_eval_grants(CONFIG), AsyncMock(return_value=[]))
        fin_denied = role_backend.retrieve("So sánh OEE trung bình của các nhóm máy trong tháng 10/2026.", {"id": "role:finance"})
        self.assertIn("permission_scope_warning", fin_denied.get("context_hints") or {})
        self.assertEqual(fin_denied.get("semantic_datasets"), [])
        fin_report_ok = role_backend.retrieve("Kiểm tra các dòng đơn hàng bán chưa link giá chuẩn của khách KH0015 từ 2026-10-01 đến 2026-10-20.", {"id": "role:finance"})
        self.assertNotIn("permission_scope_warning", fin_report_ok.get("context_hints") or {})

        async def plain_refusal_model(messages, specs):
            return {"content": "Xin lỗi, bạn không có quyền xem dữ liệu OEE."}

        res_forb = await run_agent("So sánh OEE trung bình của các nhóm máy trong tháng 10/2026.", user={"id": "role:finance"}, model=plain_refusal_model, backend=role_backend)
        self.assertEqual(res_forb["status"], "forbidden")

    async def test_latest_lookup_empty_guessed_date_emits_drop_date_hint(self):
        calls = []

        async def mock_db(sql, params, limits):
            calls.append((sql, params))
            if len(calls) == 1:
                return []
            return [{"day": "2026-04-24", "po_no": "001-2604-000609", "currency": "VND", "unit": "KG", "avg_price_vnd": 82673}]

        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 1, "reports": [], "semantic_datasets": ["purchase_order_lines"]}},
            mock_db,
        )
        res1 = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "purchase_order_lines",
                "dimensions": ["day", "po_no", "currency", "unit"],
                "metrics": ["avg_price_vnd"],
                "filters": [
                    {"field": "material", "op": "eq", "value": "ABS014B"},
                    {"field": "day", "op": "gte", "value": "2026-11-03"},
                    {"field": "day", "op": "lte", "value": "2026-12-03"},
                ],
                "order_by": [{"field": "day", "direction": "desc"}],
                "limit": 5,
            },
            user={"id": "u"},
            limits=Limits(),
            question="mã ABS014B đơn PO gần nhất mua giá nào?",
        )
        self.assertEqual(res1["status"], "empty")
        hint = res1.get("hint", "")
        self.assertIn("BỎ toàn bộ bộ lọc ngày", hint)
        self.assertIn("dimensions", hint)

        res2 = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "purchase_order_lines",
                "dimensions": ["day", "po_no", "currency", "unit"],
                "metrics": ["avg_price_vnd"],
                "filters": [{"field": "material", "op": "eq", "value": "ABS014B"}],
                "order_by": [{"field": "day", "direction": "desc"}],
                "limit": 5,
            },
            user={"id": "u"},
            limits=Limits(),
            question="mã ABS014B đơn PO gần nhất mua giá nào?",
        )
        self.assertEqual(res2["status"], "complete")
        self.assertEqual(res2["rows"][0]["avg_price_vnd"], 82673)

    async def test_verified_tool_result_codes_ground_followup_plan_filters(self):
        async def mock_db(sql, params, limits):
            if "dmnndungmay" in sql:
                return [{"machine": "DUC-0065", "stop_minutes": 15950.15}]
            return [{"machine": "DUC-0065", "availability_pct": 40.41, "oee_pct": 36.45}]

        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 1, "reports": [], "semantic_datasets": ["mes_downtime_lines", "mes_oee_daily"]}},
            mock_db,
        )
        rounds = 0

        async def two_hop_model(messages, specs):
            nonlocal rounds
            rounds += 1
            if rounds == 1:
                return {
                    "tool_calls": [{
                        "id": "t1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "mes_downtime_lines",
                                "dimensions": ["machine"],
                                "metrics": ["stop_minutes"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                                ],
                                "order_by": [{"field": "stop_minutes", "direction": "desc"}],
                                "limit": 5,
                            }),
                        },
                    }]
                }
            if rounds == 2:
                tool_payload = json.loads(messages[-1]["content"])
                self.assertIn("mes_oee_daily", tool_payload.get("next_step_note", ""))
                return {
                    "tool_calls": [{
                        "id": "t2",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "mes_oee_daily",
                                "dimensions": ["machine"],
                                "metrics": ["availability_pct", "oee_pct"],
                                "filters": [
                                    {"field": "machine", "op": "in", "value": ["DUC-0065"]},
                                    {"field": "day", "op": "gte", "value": "2026-10-01"},
                                    {"field": "day", "op": "lte", "value": "2026-10-31"},
                                ],
                                "order_by": [{"field": "machine", "direction": "asc"}],
                                "limit": 5,
                            }),
                        },
                    }]
                }
            srcs = [
                json.loads(m["content"])["sources"][0]["id"]
                for m in messages
                if m.get("role") == "tool" and "sources" in m.get("content", "")
            ]
            return {"content": json.dumps({"answer": "DUC-0065 dừng 15950.15 phút, OEE 36.45%.", "source_ids": srcs})}

        res = await run_agent(
            "Top 5 máy dừng lâu nhất tháng 10/2026 kèm OEE và khả dụng của từng máy",
            user={"id": "u"},
            model=two_hop_model,
            backend=backend,
        )
        self.assertEqual(res["metrics"]["tool_errors"], 0)
        self.assertEqual(res["status"], "answered")
        self.assertEqual(len(res["verified_results"]), 2)

    async def test_raw_sql_column_error_suggests_standard_field_and_ungrounded_drop_hint(self):
        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 1, "reports": [], "semantic_datasets": ["sales_delivery_lines", "planning_bom_and_alternatives"]}},
            db=None,
        )
        err = await backend.execute(
            "query_semantic_plan",
            {
                "dataset": "sales_delivery_lines",
                "dimensions": ["material", "unit"],
                "metrics": ["quantity"],
                "filters": [
                    {"field": "doc_no", "op": "eq", "value": "001-2611-002083"},
                    {"field": "ngay_ct", "op": "eq", "value": "2026-11-26"},
                ],
            },
            user={"id": "u"},
            limits=Limits(),
            question="Kiểm tra phiếu xuất bán số 001-2611-002083 ngày 2026-11-26 xuất những mã hàng nào",
        )
        self.assertEqual(err.get("error_code"), "filter_forbidden")
        self.assertIn("'ngay_ct' -> 'day'", err.get("hint", ""))
        self.assertIn("KHÔNG bỏ", err.get("hint", ""))

        with self.assertRaises(RequestPlanError) as err_ctx:
            require_semantic_request(
                "Tra danh mục nhựa thay thế và tỷ lệ hao hụt BOM KHSX theo mã thành phẩm.",
                [{
                    "dataset": "planning_bom_and_alternatives",
                    "dimensions": ["material"],
                    "metrics": ["loss_pct"],
                    "filters": [{"field": "product_code", "op": "eq", "value": "TP-001"}],
                }],
                CONFIG,
            )
        self.assertEqual(str(err_ctx.exception), "ungrounded_code_filter")
        self.assertIn("BỎ điều kiện 'product_code'", err_ctx.exception.hint)

    async def test_cross_module_risk_prioritizes_datasets_and_blocks_premature_conclusion(self):
        contracts = CONFIG["semantic_contracts"]
        all_ds = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 1, "reports": [], "semantic_datasets": sorted(contracts)}},
            db=None,
        ).semantic_datasets_for({"id": "u"}, include_cues=True)
        hints = extract_context_hints(
            "Đơn nào có nguy cơ trễ vì thiếu nguyên liệu dù đã có PO?",
            datasets=all_ds,
            contracts=contracts,
        )
        rec_ids = [d["id"] for d in hints.get("recommended_datasets", [])]
        for expected_ds in ("sales_order_lines", "bom_materials", "planning_stock_snapshot", "planning_pending_po"):
            self.assertIn(expected_ds, rec_ids)

        async def empty_db(sql, params, limits):
            return []

        backend = ReportBackend(
            ROOT,
            copy.deepcopy(CONFIG),
            {"u": {"erp_user_id": 1, "reports": [], "semantic_datasets": sorted(contracts)}},
            empty_db,
        )

        async def premature_model(messages, specs):
            if not any(m.get("role") == "tool" for m in messages):
                return {
                    "tool_calls": [{
                        "id": "c1",
                        "type": "function",
                        "function": {
                            "name": "query_semantic_plan",
                            "arguments": json.dumps({
                                "dataset": "sales_delivery_orders",
                                "dimensions": ["doc_no", "unit"],
                                "metrics": ["quantity"],
                                "filters": [
                                    {"field": "day", "op": "gte", "value": "2026-12-01"},
                                    {"field": "day", "op": "lte", "value": "2026-12-31"},
                                ],
                                "order_by": [{"field": "quantity", "direction": "desc"}],
                                "limit": 20,
                            }),
                        },
                    }]
                }
            srcs = [
                json.loads(m["content"])["sources"][0]["id"]
                for m in messages
                if m.get("role") == "tool" and "sources" in m.get("content", "")
            ]
            return {"content": json.dumps({"answer": "Không có đơn hàng nào có nguy cơ trễ.", "source_ids": srcs})}

        res = await run_agent(
            "Đơn nào có nguy cơ trễ vì thiếu nguyên liệu dù đã có PO?",
            user={"id": "u"},
            model=premature_model,
            backend=backend,
        )
        self.assertEqual(res["status"], "insufficient_evidence")
        self.assertNotIn("Không có đơn hàng nào có nguy cơ trễ", res["answer"])
        self.assertIn("BOM hiệu lực", res["answer"])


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
