#!/usr/bin/env python3
"""Golden E2E evaluation for HTMP ERP Agent (synthetic dry-run or live vLLM + read-only ERP DB).

Usage:
  python3 scripts/eval_erp_golden.py --dry-run
  python3 scripts/eval_erp_golden.py --live --min-pass-rate 0.90

Never prints secrets or .env values. Live mode executes strictly READ ONLY SQL.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, Callable

ROOT = Path(os.environ.get("HTMP_AGENT_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))

from erp_ai.agent import Limits, run_agent
from erp_ai.agent_backend import ReportBackend
from erp_ai.agent_runtime import QwenClient
from erp_ai.semantic_model import load_erp_config
try:
    from scripts.generate_erp_grants import compile_user_grants
except ImportError:
    from generate_erp_grants import compile_user_grants


@dataclass(frozen=True)
class GoldenCase:
    case_id: str
    question: str
    history: tuple[dict[str, str], ...]
    user: dict[str, Any]
    expected_statuses: tuple[str, ...]
    expected_tools: tuple[str, ...] = ()
    expected_dataset: str = ""
    expected_report: str = ""
    must_contain_any: tuple[str, ...] = ()
    dry_answer_tokens: tuple[str, ...] = ()
    must_not_contain: tuple[str, ...] = ()
    reconcile_sql: str = ""
    reconcile_check: Callable[[dict[str, Any], list[dict[str, Any]]], tuple[bool, str]] | None = None
    reconcile_scoped: bool = False
    reconcile_complete_excel: bool = False
    reconcile_timeout_ms: int = 10000
    dry_report_args: tuple[tuple[str, str], ...] = ()
    dry_dimensions: tuple[str, ...] = ()
    dry_metrics: tuple[str, ...] = ()
    dry_equalities: tuple[tuple[str, str], ...] = ()
    expected_join_datasets: tuple[str, ...] = ()
    forbidden_datasets: tuple[str, ...] = ()
    forbidden_tools: tuple[str, ...] = ()
    role_scope: str = ""


def _reference_kind(case: GoldenCase) -> str:
    if not (case.reconcile_sql and case.reconcile_check):
        return "no_sql_reference"
    return "scoped_sql_reference" if case.reconcile_scoped else "legacy_sql_reference"


def _has_report_result(case: GoldenCase, result: dict[str, Any], report: dict[str, Any]) -> bool:
    for item in result.get("verified_results") or ():
        tool = item["tool"]
        if tool not in (report["tool_name"], "query_allowed_records"):
            continue
        report_id = (item.get("arguments") or {}).get("report_id")
        if not report_id and tool == report["tool_name"] and tool != "query_allowed_records":
            report_id = report["id"]
        if report_id == case.expected_report and isinstance(item["result"].get("rows"), list):
            return True
    return False


def _coverage_inventory(cases: list[GoldenCase], cfg: dict[str, Any]) -> dict[str, Any]:
    datasets = {key for key, contract in cfg["semantic_contracts"].items() if contract["status"] == "approved"}
    reports = {report["id"] for report in cfg["reports"]}
    reports_by_tool: dict[str, set[str]] = {}
    for report in cfg["reports"]:
        tool = report.get("tool_name")
        if tool and tool != "query_allowed_records":
            reports_by_tool.setdefault(tool, set()).add(report["id"])

    dataset_cases = {dataset: set() for dataset in datasets}
    report_cases = {report: set() for report in reports}
    for case in cases:
        kind = _reference_kind(case)
        for dataset in (case.expected_dataset, *case.expected_join_datasets):
            if dataset in dataset_cases:
                dataset_cases[dataset].add(kind)
        if case.expected_report in report_cases:
            report_cases[case.expected_report].add(kind)
        for tool in case.expected_tools:
            attached_reports = reports_by_tool.get(tool, set())
            if len(attached_reports) == 1:
                report_cases[next(iter(attached_reports))].add(kind)

    profiles_path = ROOT / "config/erp-grant-profiles.json"
    role_names: list[str] = []
    if profiles_path.is_file():
        profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
        role_names = sorted((profiles.get("roles") or {}).keys())
    role_coverage = {r: {"positive": 0, "isolation": 0} for r in role_names}
    for case in cases:
        rname = case.role_scope or (
            str(case.user.get("id", "")).removeprefix("role:")
            if str(case.user.get("id", "")).startswith("role:")
            else ""
        )
        if rname in role_coverage:
            if case.forbidden_datasets or case.forbidden_tools or "forbidden" in case.expected_statuses:
                role_coverage[rname]["isolation"] += 1
            else:
                role_coverage[rname]["positive"] += 1

    def summarize(assets):
        return {
            "total": len(assets),
            "with_explicit_case": sum(bool(kinds) for kinds in assets.values()),
            "with_scoped_sql_reference": sorted(
                key for key, kinds in assets.items() if "scoped_sql_reference" in kinds
            ),
            "without_explicit_case": sorted(key for key, kinds in assets.items() if not kinds),
        }

    return {
        "cases": len(cases),
        "reference_kinds": dict(Counter(_reference_kind(case) for case in cases)),
        "datasets": summarize(dataset_cases),
        "reports": summarize(report_cases),
        "roles": {
            "total": len(role_names),
            "fully_covered": sorted(r for r, c in role_coverage.items() if c["positive"] >= 1 and c["isolation"] >= 1),
            "by_role": role_coverage,
        },
    }


def _load_env_defaults() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _check_oee_top(result: dict[str, Any], db_rows: list[dict[str, Any]]) -> tuple[bool, str]:
    verified = result.get("verified_results") or []
    if not verified:
        return False, "no verified results"
    rows = verified[-1]["result"].get("rows") or []
    if not rows or not db_rows:
        return False, "empty rows"
    top_machine = str(rows[0].get("machine") or "").strip()
    expected_machine = str(db_rows[0].get("machine") or "").strip()
    return (top_machine == expected_machine, f"agent top={top_machine} vs sql top={expected_machine}")


def _check_report_rows(
    expected_tools: str | tuple[str, ...],
    key_fields: tuple[str, ...],
    numeric_fields: tuple[str, ...] = (),
    *,
    capped: bool = False,
    cap_rows: int = 50,
    subset_only: bool = False,
    tol: float = 0.05,
):
    tools = (expected_tools,) if isinstance(expected_tools, str) else tuple(expected_tools)

    def _checker(result: dict[str, Any], db_rows: list[dict[str, Any]]) -> tuple[bool, str]:
        verified = result.get("verified_results") or []
        matched = [v["result"] for v in verified if v.get("tool") in tools]
        if not matched:
            return False, f"expected tool in {tools}"
        res = matched[-1]
        rows = res.get("rows") or []
        summary = res.get("summary") or {}
        if not db_rows:
            return (len(rows) == 0, f"expected empty vs got {len(rows)} rows")
        if capped:
            exp_total = db_rows[0].get("total_lines")
            if exp_total is not None and "total_records" in summary and int(summary["total_records"]) != int(exp_total):
                return False, f"total_records={summary['total_records']} vs sql={exp_total}"
            exp_qty = db_rows[0].get("total_quantity")
            if exp_qty is not None and "total_quantity" in summary and abs(float(summary["total_quantity"]) - float(exp_qty)) > tol:
                return False, f"total_quantity={summary['total_quantity']} vs sql={exp_qty}"
            if len(rows) != min(cap_rows, len(db_rows)):
                return False, f"capped rows={len(rows)} vs sql_limit={min(cap_rows, len(db_rows))}"

        def row_key(r: dict[str, Any]) -> tuple[str, ...]:
            return tuple(str(r.get(k) if r.get(k) is not None else "").strip() for k in key_fields)

        if subset_only:
            if not capped and len(rows) != min(cap_rows, len(db_rows)):
                return False, f"subset rows={len(rows)} vs min({cap_rows},{len(db_rows)})"
            allowed_keys = {row_key(r) for r in db_rows}
            bad = [row_key(r) for r in rows if row_key(r) not in allowed_keys]
            return (not bad, f"unmatched subset keys={bad[:3]}" if bad else f"subset match ({len(rows)} rows)")

        target_db = db_rows[:cap_rows] if capped else db_rows
        if len(rows) != len(target_db):
            return False, f"rows={len(rows)} vs sql={len(target_db)}"
        got_map: dict[tuple[str, ...], list[float]] = {}
        exp_map: dict[tuple[str, ...], list[float]] = {}
        for r in rows:
            k = row_key(r)
            vals = got_map.setdefault(k, [0.0] * len(numeric_fields))
            for i, nf in enumerate(numeric_fields):
                vals[i] += float(r.get(nf) or 0)
        for r in target_db:
            k = row_key(r)
            vals = exp_map.setdefault(k, [0.0] * len(numeric_fields))
            for i, nf in enumerate(numeric_fields):
                vals[i] += float(r.get(nf) or 0)
        if set(got_map) != set(exp_map):
            return False, f"key mismatch missing={len(set(exp_map)-set(got_map))} extra={len(set(got_map)-set(exp_map))}"
        for k in exp_map:
            for i, nf in enumerate(numeric_fields):
                if abs(got_map[k][i] - exp_map[k][i]) > tol:
                    return False, f"{k} {nf}={got_map[k][i]} vs sql={exp_map[k][i]}"
        return True, f"exact report match ({len(rows)} rows)"

    return _checker


def _check_bom_top5(result: dict[str, Any], db_rows: list[dict[str, Any]]) -> tuple[bool, str]:
    verified = [v["result"] for v in (result.get("verified_results") or []) if (v.get("result") or {}).get("contract_id") == "bom_materials"]
    if not verified or not db_rows:
        return False, "missing bom_materials result or sql rows"
    rows = verified[-1].get("rows") or []
    got = [(str(r.get("material") or "").strip(), int(r.get("line_count") or 0)) for r in rows[:5]]
    exp = [(str(r["material"]).strip(), int(r["line_count"])) for r in db_rows[:5]]
    return (got == exp, f"bom top5={got} vs sql={exp}")


def _check_mold_cavity_qc7(result: dict[str, Any], db_rows: list[dict[str, Any]]) -> tuple[bool, str]:
    verified = [v["result"] for v in (result.get("verified_results") or []) if (v.get("result") or {}).get("contract_id") == "mold_cavity_specs"]
    if not verified or not db_rows:
        return False, "missing mold_cavity_specs result or sql rows"
    rows = verified[-1].get("rows") or []
    exp_by_mold = {str(r["mold"]).strip(): r for r in db_rows}
    got_by_mold = {str(r.get("mold") or "").strip(): r for r in rows if r.get("mold")}
    if set(got_by_mold) != set(exp_by_mold):
        return False, f"molds={sorted(got_by_mold)} vs sql={sorted(exp_by_mold)}"
    for mold, exp in exp_by_mold.items():
        got = got_by_mold[mold]
        for col in ("cavity", "cycle_sec", "total_shots"):
            if col in got and got[col] is not None and abs(float(got[col]) - float(exp[col])) > 0.01:
                return False, f"{mold} {col}={got[col]} vs sql={exp[col]}"
    return True, f"mold_cavity_specs match ({len(exp_by_mold)} molds)"


def _check_mes_join_oct2026(*, require_availability: bool = False, require_complete_qty: bool = False):
    def _checker(result: dict[str, Any], db_rows: list[dict[str, Any]]) -> tuple[bool, str]:
        verified = result.get("verified_results") or []
        if not verified or not db_rows:
            return False, "missing verified result or sql rows"
        exp_machines = [str(r.get("machine") or "").strip() for r in db_rows]
        exp_by_m = {str(r.get("machine") or "").strip(): r for r in db_rows}

        top_matched = False
        stop_by_m: dict[str, float] = {}
        oee_by_m: dict[str, float] = {}
        avail_by_m: dict[str, float] = {}
        qty_by_m: dict[str, float] = {}
        for item in verified:
            if item.get("tool") not in ("query_semantic_plan", "query_semantic_join"):
                continue
            res_obj = item.get("result") or {}
            cid = str(res_obj.get("contract_id") or "")
            parts = set(cid.split("+")) if cid else set()
            rows = res_obj.get("rows") or []
            if "mes_downtime_lines" in parts and [str(r.get("machine") or "").strip() for r in rows[: len(exp_machines)]] == exp_machines:
                top_matched = True
            seen_qty_machines: set[str] = set()
            temp_qty: dict[str, float] = {}
            for r in rows:
                m = str(r.get("machine") or "").strip()
                if not m:
                    continue
                if "mes_downtime_lines" in parts:
                    s_val = r.get("mes_downtime_lines__stop_minutes")
                    if s_val is None:
                        s_val = r.get("stop_minutes")
                    if s_val is not None:
                        stop_by_m[m] = float(s_val)
                if "mes_oee_daily" in parts:
                    if r.get("oee_pct") is not None:
                        oee_by_m[m] = float(r["oee_pct"])
                    if r.get("availability_pct") is not None:
                        avail_by_m[m] = float(r["availability_pct"])
                if "mes_production_output" in parts and r.get("complete_qty") is not None:
                    seen_qty_machines.add(m)
                    temp_qty[m] = temp_qty.get(m, 0.0) + float(r["complete_qty"])
            for m in seen_qty_machines:
                qty_by_m[m] = temp_qty[m]

        if not top_matched:
            return False, f"top machines did not match sql={exp_machines}"
        for m, exp in exp_by_m.items():
            if m not in stop_by_m or abs(stop_by_m[m] - float(exp["stop_minutes"])) > 0.25:
                return False, f"{m} stop_minutes={stop_by_m.get(m)} vs sql={exp['stop_minutes']}"
            if m not in oee_by_m or not (0.0 <= oee_by_m[m] <= 100.0):
                return False, f"{m} missing/invalid oee_pct={oee_by_m.get(m)}"
            if require_availability and (m not in avail_by_m or not (0.0 <= avail_by_m[m] <= 100.0)):
                return False, f"{m} missing/invalid availability_pct={avail_by_m.get(m)}"
            if require_complete_qty:
                if m not in qty_by_m or abs(qty_by_m[m] - float(exp["complete_qty"])) > 0.01:
                    return False, f"{m} complete_qty={qty_by_m.get(m)} vs sql={exp['complete_qty']}"
        return True, f"exact MES match ({len(exp_machines)} machines)"

    return _checker


def _check_sales_qc7(result: dict[str, Any], db_rows: list[dict[str, Any]]) -> tuple[bool, str]:
    verified = result.get("verified_results") or []
    if not verified or not db_rows:
        return False, "missing verified result or sql row"
    res = verified[-1]["result"]
    summary = res.get("summary") or {}
    expected_qty = float(db_rows[0]["sl"] or 0)
    if "total_quantity" in summary:
        got_qty = float(summary.get("total_quantity") or 0)
    else:
        rows = res.get("rows") or []
        got_qty = sum(float(r.get("quantity") or 0) for r in rows)
    ok = abs(got_qty - expected_qty) < 1e-3
    return ok, f"agent qty={got_qty} vs sql qty={expected_qty}"


def _check_ba_thanh_month(result: dict[str, Any], db_rows: list[dict[str, Any]]) -> tuple[bool, str]:
    verified = result.get("verified_results") or []
    if not verified:
        return False, "no verified results"
    rows = verified[-1]["result"].get("rows") or []
    pr_nos = {str(r.get("pr_no") or "").strip() for r in rows if r.get("pr_no")}
    expected_prs = {str(r["so_ct"]).strip() for r in db_rows}
    if not expected_prs:
        return len(pr_nos) == 0, "expected 0 PRs"
    return expected_prs.issubset(pr_nos), f"agent prs={len(pr_nos)} vs sql prs={len(expected_prs)}"


def _exact_semantic_rows(
    dataset: str, *fields: str, fixed_fields: dict[str, str] | None = None, allow_complete_excel: bool = False,
):
    def projection(rows):
        def normalize(value):
            if isinstance(value, str):
                return value.strip()
            return value.isoformat() if isinstance(value, date) else value

        return Counter(tuple(normalize(row[field]) for field in fields) for row in rows)

    def check(result, db_rows):
        evidence = next(
            (item["result"] for item in reversed(result.get("verified_results") or [])
             if item.get("tool") == "query_semantic_plan" and item["result"].get("contract_id") == dataset),
            None,
        )
        if evidence is None:
            return False, "missing semantic result"
        rows = evidence.get("rows") or []
        if evidence.get("status") == "partial" or evidence.get("has_more"):
            tables = [block for block in result.get("blocks", []) if block.get("type") == "table"]
            full = tables[0].get("excel_rows") if allow_complete_excel and len(tables) == 1 else None
            if not full:
                return False, f"truncated semantic result: returned={len(rows)}, reference={len(db_rows)}"
            rows = full
        elif evidence.get("status") not in ("complete", "empty"):
            return False, "incomplete semantic result"
        if evidence.get("total_rows") not in (None, len(rows)):
            return False, "semantic total differs from returned row count"
        # A fixed key omitted from the projection is still proven by a top-level equality.
        proven_fields = {
            item["field"]: item["value"]
            for item in evidence.get("applied_filters") or ()
            if item.get("op") == "eq" and item.get("field") in (fixed_fields or {})
            and item["value"] == fixed_fields[item["field"]]
        }
        try:
            actual = projection([proven_fields | row for row in rows])
            expected = projection(db_rows)
        except (KeyError, TypeError):
            return False, "required reconciliation columns missing or invalid"
        missing = sum((expected - actual).values())
        extra = sum((actual - expected).values())
        return missing == extra == 0, f"missing={missing}, extra={extra}"

    return check


_SALES_DELIVERY_FROM = "FROM public.ph81 h JOIN public.ct81 d ON d.stt_rec = h.stt_rec "
_SALES_DELIVERY_SCOPE = (
    "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
    "WHERE h.ma_gd <> 4 AND h.status::text IN ('1', '2') "
    "AND (coalesce(u.is_super, 0) = 1 OR ("
    "h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) "
    "AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(u.ds_stocks, ','))))) "
)


def build_golden_cases() -> list[GoldenCase]:
    user_ok = {"id": "golden-eval", "email": "eval@htmp.local"}
    return [
        GoldenCase(
            case_id="oee_top5_oct2026",
            question="Top 5 máy có OEE trung bình cao nhất tháng 10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_oee_daily",
            reconcile_sql=(
                "SELECT trim(a.machine_code) AS machine "
                "FROM public.mes_oi_confirm a "
                "WHERE a.sp_chinh_yn = 1 AND a.create_date BETWEEN '2026-10-01' AND '2026-10-31' "
                "GROUP BY trim(a.machine_code) ORDER BY sum(coalesce(a.complete, 0)) DESC LIMIT 50"
            ),
            reconcile_check=lambda res, db_rows: (
                bool(res.get("verified_results"))
                and str((res["verified_results"][-1]["result"].get("rows") or [{}])[0].get("machine") or "").strip()
                in {str(r["machine"]).strip() for r in db_rows},
                "top OEE machine exists in mes_oi_confirm oct-2026",
            ),
        ),
        GoldenCase(
            case_id="sales_revenue_missing_period",
            question="Tổng doanh thu xuất bán theo khách hàng là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("insufficient_evidence", "answered", "partial"),
            must_not_contain=("2020-", "2023-"),
        ),
        GoldenCase(
            case_id="ba_thanh_2026_08_13",
            question="13/8/2026 , Bá Thành đã đặt mua những gì",
            history=(),
            user=user_ok,
            expected_statuses=("empty", "answered"),
            expected_tools=("query_employee_info", "query_semantic_plan"),
            must_not_contain=("2020-08-13", "瞬间", "KH00"),
        ),
        GoldenCase(
            case_id="ba_thanh_followup_pr",
            question="viết phiếu mua hàng ấy",
            history=(
                {"role": "user", "content": "13/8/2026 , Bá Thành đã đặt mua những gì"},
                {"role": "assistant", "content": "Ngày 2026-08-13 không phát sinh đơn mua hàng của Bá Thành."},
            ),
            user=user_ok,
            expected_statuses=("empty", "answered"),
            expected_tools=("query_employee_info", "query_semantic_plan"),
            must_not_contain=("2020-08-13", "tạo phiếu mới"),
        ),
        GoldenCase(
            case_id="ba_thanh_followup_employee",
            question="nhân viên công ty mà, không phải khách",
            history=(
                {"role": "user", "content": "13/8/2026 , Bá Thành đã đặt mua những gì"},
                {"role": "assistant", "content": "Chưa tìm thấy dữ liệu."},
                {"role": "user", "content": "viết phiếu mua hàng ấy"},
                {"role": "assistant", "content": "Chưa tìm thấy dữ liệu."},
            ),
            user=user_ok,
            expected_statuses=("empty", "answered"),
            expected_tools=("query_employee_info", "query_semantic_plan"),
            must_not_contain=("2020-08-13", "瞬间"),
            reconcile_sql=(
                "SELECT trim(k.ma_kh) AS ma_nv FROM public.dmkh k "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE coalesce(k.nv_yn, 0) = 1 "
                "AND strpos(lower(translate(coalesce(k.ten_kh, ''), 'áàảãạăắằẳẵặâấầẩẫậéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵđÁÀẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴĐ', 'aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyydAAAAAAAAAAAAAAAAAEEEEEEEEEEEIIIIIOOOOOOOOOOOOOOOOOUUUUUUUUUUUYYYYYD')), 'ba thanh') > 0 "
                "UNION "
                "SELECT trim(u2.user_name) AS ma_nv FROM public.userinfo u2 "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE strpos(lower(translate(coalesce(u2.ten, ''), 'áàảãạăắằẳẵặâấầẩẫậéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵđÁÀẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴĐ', 'aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyydAAAAAAAAAAAAAAAAAEEEEEEEEEEEIIIIIOOOOOOOOOOOOOOOOOUUUUUUUUUUUYYYYYD')), 'ba thanh') > 0"
            ),
            reconcile_check=lambda res, db_rows: (
                any(
                    v.get("tool") == "query_employee_info"
                    and {str(r["ma_nv"]).strip() for r in db_rows}.issubset(
                        {str(row.get("ma_nv") or "").strip() for row in (v.get("result") or {}).get("rows") or []}
                    )
                    for v in (res.get("verified_results") or [])
                ),
                "employee_master contains expected Ba Thanh records",
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="ba_thanh_month_08_2026",
            question="Trong tháng 08/2026, nhân viên Nguyễn Bá Thành (HP2843) viết những phiếu đề nghị mua hàng nào?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_requests",
            reconcile_sql=(
                "SELECT DISTINCT trim(h.so_ct) AS so_ct "
                "FROM public.ph91 h WHERE h.ngay_ct BETWEEN '2026-08-01' AND '2026-08-31' "
                "AND trim(h.ma_nv) = 'HP2843' AND h.status::text NOT IN ('14', '15')"
            ),
            reconcile_check=_check_ba_thanh_month,
        ),
        GoldenCase(
            case_id="sales_qc7_5146_000",
            question="Cho tôi biết sản lượng và doanh thu xuất bán của mã QC7-5146-000 từ ngày 01/10/2026 đến 20/10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_allowed_records", "query_semantic_plan"),
            reconcile_sql=(
                "SELECT sum(d.so_luong) AS sl "
                "FROM public.ct81 d JOIN public.ph81 h ON h.stt_rec = d.stt_rec "
                "WHERE upper(trim(d.ma_vt)) = 'QC7-5146-000' "
                "AND h.ngay_ct BETWEEN '2026-10-01' AND '2026-10-20' "
                "AND h.status::text NOT IN ('14', '15') AND h.ma_gd <> 4"
            ),
            reconcile_check=_check_sales_qc7,
        ),
        GoldenCase(
            case_id="inventory_by_warehouse_qc7",
            question="Tồn kho của mã QC7-5146-000 ở từng kho tính đến ngày 20/10/2026 là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_inventory_by_warehouse",),
            reconcile_sql=(
                "WITH scope AS ("
                "SELECT coalesce(is_super, 0) = 1 AS superuser, string_to_array(coalesce(ds_stocks, ''), ',') AS warehouses "
                "FROM public.userinfo WHERE user_id = %(erp_user_id)s"
                "), balances AS ("
                "SELECT c.ma_kho, sum(c.ton00) AS qty FROM public.cdvt c CROSS JOIN scope s "
                "WHERE c.nam = extract(year FROM public.sys_getstartdate(DATE '2026-10-20'))::smallint "
                "AND c.ma_vt = 'QC7-5146-000' AND (s.superuser OR c.ma_kho = ANY(s.warehouses)) GROUP BY c.ma_kho "
                "UNION ALL "
                "SELECT c.ma_kho, sum(c.sl_nhap - c.sl_xuat) AS qty FROM public.ct70 c CROSS JOIN scope s "
                "WHERE c.ma_vt = 'QC7-5146-000' AND c.ngay_ct BETWEEN public.sys_getstartdate(DATE '2026-10-20') AND DATE '2026-10-20' "
                "AND (s.superuser OR c.ma_kho = ANY(s.warehouses)) GROUP BY c.ma_kho"
                ") "
                "SELECT b.ma_kho, sum(b.qty) AS so_luong_ton FROM balances b "
                "GROUP BY b.ma_kho HAVING sum(b.qty) <> 0 ORDER BY b.ma_kho LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_inventory_by_warehouse", ("ma_kho",), ("so_luong_ton",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="mold_cavity_qc7",
            question="Khuôn của mã QC7-5146-000 có mấy cavity, chu kỳ bao nhiêu giây và tổng số shot đã chạy?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "missing"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mold_cavity_specs",
            reconcile_sql=(
                "SELECT h.ma_khuon AS mold, coalesce(s.cavity, h.so_cavity, 0) AS cavity, "
                "coalesce(s.chu_ki, 0) AS cycle_sec, coalesce(h.tong_so_shot, 0) AS total_shots "
                "FROM public.dmhosokhuon h JOIN public.dmhosokhuonsp s ON s.ma_khuon = h.ma_khuon "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE s.ma_sp = 'QC7-5146-000' AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' "
                "OR coalesce(h.branch_code, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')))"
            ),
            reconcile_check=_check_mold_cavity_qc7,
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="mes_downtime_oct2026",
            question="Top 5 nguyên nhân dừng máy lâu nhất tháng 10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_downtime_lines",
        ),
        GoldenCase(
            case_id="mes_ng_oct2026",
            question="Top 5 mã hàng bị lỗi NG nhiều nhất tháng 10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_ng_defects",
        ),
        GoldenCase(
            case_id="iqc_oct2026",
            question="Đếm số phiếu kiểm tra IQC trong tháng 10/2026 theo từng kết quả QC",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="qc_iqc_lines",
            dry_dimensions=("qc_result",),
            dry_metrics=("inspection_count",),
            reconcile_sql=(
                "SELECT coalesce(h.ket_qua::text, '') AS qc_result, count(DISTINCT h.stt_rec) AS inspection_count "
                "FROM public.phiqc h JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND h.status::text <> '15' AND (coalesce(u.is_super, 0) = 1 OR "
                "h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("qc_iqc_lines", "qc_result", "inspection_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="bom_qc7",
            dry_answer_tokens=("ABS", "NHUA-1", "1200 g"),
            question="Cấu trúc BOM và loại nhựa của mã QC7-5146-000 tính đến ngày 20/10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_bom_structure",),
            reconcile_sql=(
                "SELECT b.product_code AS ma_sp_me, m.material_code, coalesce(m.quantity, 0) AS sl_dinh_muc "
                "FROM public.mfbom b JOIN public.mfbom_material m ON m.bom_code = b.bom_code "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(b.product_code)) = 'QC7-5146-000' "
                "AND DATE '2026-10-20' BETWEEN b.valid_from AND b.valid_to "
                "ORDER BY b.bom_version DESC, m.material_code LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_bom_structure", ("ma_sp_me", "material_code"), ("sl_dinh_muc",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="price_moq_qc7",
            question="Bảng giá và MOQ của mã QC7-5146-000 tính đến ngày 20/10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_price_list",),
            reconcile_sql=(
                "SELECT d.ma_kh, d.ma_vt, coalesce(d.ma_nt, '') AS ma_nt, coalesce(d.sl_min, 0) AS sl_min, coalesce(d.gia, 0) AS gia "
                "FROM public.dmbanggiact d JOIN public.dmbanggia h USING (ma_bang_gia) "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(d.ma_vt)) = 'QC7-5146-000' AND DATE '2026-10-20' BETWEEN d.ngay_bd AND d.ngay_kt "
                "AND (coalesce(u.is_super, 0) = 1 OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "ORDER BY d.ma_kh, d.sl_min, d.ngay_bd DESC LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_price_list", ("ma_kh", "ma_vt", "ma_nt"), ("sl_min", "gia")),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="price_moq_narrative",
            question="Mã QC7-5146-000 có MOQ bao nhiêu và đơn giá nào áp dụng ngày 20/10/2026?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            must_not_contain=("Dữ liệu tra cứu chi tiết được hiển thị",),
            dry_answer_tokens=("MOQ", "100 PCS", "1000 VND/PCS", "01/01/2026", "31/12/2026"),
            expected_tools=("query_price_list",),
            reconcile_sql=(
                "SELECT d.ma_kh, d.ma_vt, coalesce(d.ma_nt, '') AS ma_nt, coalesce(d.sl_min, 0) AS sl_min, coalesce(d.gia, 0) AS gia "
                "FROM public.dmbanggiact d JOIN public.dmbanggia h USING (ma_bang_gia) "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(d.ma_vt)) = 'QC7-5146-000' AND DATE '2026-10-20' BETWEEN d.ngay_bd AND d.ngay_kt "
                "AND (coalesce(u.is_super, 0) = 1 OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "ORDER BY d.ma_kh, d.sl_min, d.ngay_bd DESC LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_price_list", ("ma_kh", "ma_vt", "ma_nt"), ("sl_min", "gia")),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="forbidden_unmapped_user",
            question="Tra phiếu xuất bán QC7-5146-000 từ 2026-10-01 đến 2026-10-02",
            history=(),
            user={"id": "mallory"},
            expected_statuses=("forbidden",),
        ),
        GoldenCase(
            case_id="mold_fcst_k425",
            question="Khuôn K_425-00107-V2 còn chạy được khoảng bao nhiêu tháng nữa dựa theo FCST của mã 425-00107-2?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mold_cavity_specs",
            dry_equalities=(("mold", "K_425-00107-V2"),),
        ),
        GoldenCase(
            case_id="gl_131_kh0034_oct2026",
            question="Tổng công nợ phải thu tài khoản 131 của khách KH0034 cuối tháng 10/2026 là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("empty",),
            expected_tools=("query_semantic_plan",),
            expected_dataset="gl_account_movements",
            must_contain_any=("2024-09-06",),
        ),
    ]


def build_random_cases() -> list[GoldenCase]:
    """Cross-module random natural-language eval covering the 40-contract ERP/MES map."""
    user_ok = {"id": "golden-eval"}
    return [
        GoldenCase(
            case_id="rand_to2_canon_oct2026",
            question="Trong tháng 10/2026, khách hàng Canon có bao nhiêu lệnh giao hàng (TO2) và tổng số lượng giao là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_orders",
        ),
        GoldenCase(
            case_id="rand_sq1_quotations_oct2026",
            question="Thống kê giấy báo giá bán (SQ1) trong tháng 10/2026 theo khách hàng và giá trị.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_quotations",
        ),
        GoldenCase(
            case_id="rand_hdf_returns_2026",
            question="Trong tháng 10/2026 có bao nhiêu hàng bán bị trả lại (HDF) theo từng khách hàng?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_returns",
            dry_dimensions=("customer",),
        ),
        GoldenCase(
            case_id="rand_bg0_supplier_quotes_oct2026",
            question="Tổng hợp báo giá nhà cung cấp (BG0) phát sinh trong tháng 10/2026 theo từng nhà cung cấp.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="supplier_quotations",
            dry_dimensions=("supplier",),
        ),
        GoldenCase(
            case_id="rand_purchase_price_top",
            question="Liệt kê 10 vật tư có đơn giá trong bảng giá mua nhà cung cấp hiện hành.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_prices_current",
        ),
        GoldenCase(
            case_id="rand_sales_price_canon",
            question="Tra danh mục bảng giá bán tổng hợp đang áp dụng cho khách hàng Canon.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_prices_current",
        ),
        GoldenCase(
            case_id="rand_pending_po_top_suppliers",
            question="Top 5 nhà cung cấp đang có số lượng PO pending linh kiện và nhựa chờ giao nhiều nhất hiện nay là những ai?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_pending_po",
        ),
        GoldenCase(
            case_id="rand_stock_lots_top_warehouses",
            question="Thống kê tồn kho hiện hành theo từng kho và đơn vị tính trong hệ thống lô/vị trí kho.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="inventory_stock_lots",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("stock_qty",),
            reconcile_sql=(
                "SELECT c.ma_kho AS warehouse, coalesce(v.dvt, '') AS unit, sum(c.ton13) AS stock_qty "
                "FROM public.cdvt13 c LEFT JOIN public.dmvt v ON v.ma_vt = c.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE coalesce(c.ton13, 0) <> 0 "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_stocks, '') = '' OR c.ma_kho = ANY(string_to_array(u.ds_stocks, ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows(
                "inventory_stock_lots", "warehouse", "unit", "stock_qty", allow_complete_excel=True,
            ),
            reconcile_scoped=True,
            reconcile_complete_excel=True,
            forbidden_datasets=("warehouse_stock_detail_ledger",),
            forbidden_tools=("query_warehouse_stock_by_location",),
        ),
        GoldenCase(
            case_id="rand_warehouse_transfer_oct2026",
            question="Trong tháng 10/2026, tổng số lượng hàng điều chuyển kho (PXB/PNF) giữa các kho xuất và kho nhận là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_transfers",
        ),
        GoldenCase(
            case_id="rand_pxa_internal_issue_oct2026",
            question="Tổng hợp phiếu xuất kho nội bộ (PXA) trong tháng 10/2026 theo từng kho xuất.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_internal_issues",
        ),
        GoldenCase(
            case_id="rand_pnd_internal_receipt_oct2026",
            question="Tổng hợp phiếu nhập kho nội bộ (PND) trong tháng 10/2026 theo từng kho nhận.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_internal_receipts",
        ),
        GoldenCase(
            case_id="rand_warehouse_requests_oct2026",
            question="Thống kê phiếu yêu cầu nhập kho và yêu cầu xuất kho (DNV/DXV) trong tháng 10/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_requests",
        ),
        GoldenCase(
            case_id="rand_planning_stock_snapshot",
            question="Ảnh chụp tồn kho KHSX hiện tại theo phân loại Nhựa, Linh kiện, Kho OK và Kho NG gồm bao nhiêu dòng và tổng số lượng?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_stock_snapshot",
        ),
        GoldenCase(
            case_id="rand_pd1_production_orders_oct2026",
            question="Tổng số lượng kế hoạch trên lệnh sản xuất ERP (PD1) lập trong tháng 10/2026 theo từng phân xưởng và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="production_orders",
            dry_dimensions=("work_center", "unit"),
            dry_metrics=("planned_qty",),
            reconcile_sql=(
                "SELECT coalesce(h.ma_phan_xuong, '') AS work_center, coalesce(d.dvt, v.dvt, '') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS planned_qty "
                "FROM public.phlsx h JOIN public.ctlsx d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND h.status::text NOT IN ('14', '15') AND (coalesce(u.is_super, 0) = 1 OR "
                "coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(u.ds_branchs, ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("production_orders", "work_center", "unit", "planned_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_bom_reverse_lookup",
            question="Theo định mức cấu trúc BOM hiện hành, Top 5 nguyên vật liệu xuất hiện trong nhiều cấu trúc sản phẩm nhất là mã nào?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="bom_materials",
            reconcile_sql=(
                "SELECT d.material_code AS material, "
                "count(DISTINCT (h.bom_code || '|' || coalesce(h.bom_version, '') || '|' || d.material_code || '|' || coalesce(d.ln::text, '0'))) AS line_count "
                "FROM public.mfbom h JOIN public.mfbom_material d ON d.bom_code = h.bom_code "
                "AND coalesce(d.bom_version, '') = coalesce(h.bom_version, '') "
                "CROSS JOIN public.userinfo u WHERE h.status::text = '1' AND u.user_id = %(erp_user_id)s "
                "GROUP BY 1 ORDER BY line_count DESC, material ASC LIMIT 5"
            ),
            reconcile_check=_check_bom_top5,
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_ecn_bom_changes",
            question="Thống kê lịch sử cập nhật BOM và phiếu ECN kỹ thuật theo loại thay đổi.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="ecn_and_bom_changes",
        ),
        GoldenCase(
            case_id="rand_mes_setup_mold_oct2026",
            question="Trong tháng 10/2026, thống kê số lượt setup máy và vận hành lên/xuống khuôn theo từng máy ép.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_setup_and_mold_ops",
        ),
        GoldenCase(
            case_id="rand_mes_operators_oct2026",
            question="Top 5 nhân sự đứng máy có sản lượng thực hiện cao nhất trong tháng 10/2026 là những ai?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_operators_output",
        ),
        GoldenCase(
            case_id="rand_mes_carton_packing_oct2026",
            question="Thống kê sản lượng đóng thùng thành phẩm MES trong tháng 10/2026 theo trạm sản xuất.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_carton_packing",
        ),
        GoldenCase(
            case_id="rand_mes_scheduling_oct2026",
            question="Tổng hợp lịch điều độ sản xuất theo máy trong tháng 10/2026 với tổng số lượng kế hoạch và số lệnh WO.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_scheduling_plan",
            dry_dimensions=("machine", "unit"),
            dry_metrics=("schedule_qty", "wo_count"),
        ),
        GoldenCase(
            case_id="rand_qc_pqc_summary",
            question="Thống kê tổng số phiếu kiểm tra chất lượng công đoạn PQC theo trạng thái kết quả.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="qc_pqc_lines",
        ),
        GoldenCase(
            case_id="rand_mold_incident_summary",
            question="Tổng hợp tình trạng sự cố khuôn và bảo dưỡng khuôn hiện nay theo loại sự cố và trạng thái.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mold_incident_status",
        ),
        GoldenCase(
            case_id="rand_ycn_receipt_requests_nov2026",
            question="Trong tháng 11/2026, thống kê phiếu yêu cầu nhập hàng mua (YCN) theo nhà cung cấp và trạng thái.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_receipt_requests",
            dry_dimensions=("supplier", "status_name"),
        ),
        GoldenCase(
            case_id="rand_pxc_purchase_returns",
            question="Tổng hợp các phiếu xuất trả lại nhà cung cấp (PXC) hiện có theo nhà cung cấp và số chứng từ.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_returns",
            dry_dimensions=("supplier", "doc_no"),
        ),
        GoldenCase(
            case_id="rand_rq2_return_requests",
            question="Thống kê các phiếu yêu cầu đổi trả hàng mua (RQ2) hiện có theo nhà cung cấp và lý do.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_return_requests",
        ),
        GoldenCase(
            case_id="rand_mixing_pd2_qlt",
            question="Thống kê lệnh sản xuất và quản lý công đoạn trộn nhựa (PD2 / QLT) theo loại phiếu và mã hàng.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="resin_mixing_operations",
        ),
        GoldenCase(
            case_id="rand_po_delivery_schedule_nov2026",
            question="Tổng hợp kế hoạch nhận hàng và lịch hẹn giao hàng từ nhà cung cấp (ctkhnh) có ngày hứa giao trong tháng 11/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_delivery_schedules",
        ),
        GoldenCase(
            case_id="rand_ct70bsp_oct2026",
            question="Thống kê sổ chi tiết nhập xuất kho theo vị trí và mã nhập xuất (ct70bsp) trong tháng 10/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_stock_detail_ledger",
        ),
        GoldenCase(
            case_id="rand_pallet_packing_nov2026",
            question="Tổng hợp đóng Pallet theo mã hàng từ ngày 20/11/2026 đến 26/11/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_pallet_packing",
            dry_dimensions=("material", "unit"),
            dry_metrics=("packing_qty",),
        ),
        GoldenCase(
            case_id="rand_to2_delivery_lots_nov2026",
            question="Thống kê chỉ thị lô xuất trên Lệnh giao hàng TO2 (ct96lo) từ ngày 20/11/2026 đến 26/11/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_lots",
        ),
        GoldenCase(
            case_id="rand_plan_btp_fcst",
            question="Tổng hợp nhu cầu PO và dự báo FCST bán thành phẩm (BTP) theo công đoạn trong tháng 12/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_btp_forecast",
        ),
        GoldenCase(
            case_id="rand_material_leadtime_moq",
            question="Top 5 mã nhựa và linh kiện KHSX có leadtime chuẩn cao nhất hiện nay.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_material_leadtime_moq",
        ),
        GoldenCase(
            case_id="rand_mes_cbsx_prep_oct2026",
            question="Thống kê tình hình chuẩn bị sản xuất (CBSX) và cấp NVL chuẩn bị trên MES trong tháng 10/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_preproduction_prep",
        ),
        GoldenCase(
            case_id="rand_mes_ng_material_oct2026",
            question="Tổng hợp lỗi NG nguyên vật liệu, bù sản lượng và bàn giao công đoạn inbound trên MES trong tháng 10/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_material_ng_and_adjustments",
        ),
        GoldenCase(
            case_id="rand_eero_labels_nov2026",
            question="Thống kê nhật ký in tem EERO theo khách hàng từ ngày 24/11/2026 đến 26/11/2026.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="label_eero_print_logs",
        ),
        GoldenCase(
            case_id="rand_label_serial_trace_id",
            question="Truy xuất thông tin tem có mã QR hoặc id_tem là 20220403000007445110.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_label_serial_trace",),
            reconcile_sql=(
                "SELECT 'data_intem'::text AS source_table, trim(d.id_tem) AS trace_code, "
                "coalesce(d.ma_thung, d.ma_khay, '') AS parent_code, coalesce(d.ma_kho, '') AS warehouse_code, "
                "coalesce(d.so_luong_khay_thung, 0) AS quantity "
                "FROM public.data_intem d JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE d.id_tem = '20220403000007445110' LIMIT 50"
            ),
            reconcile_check=_check_report_rows(
                "query_label_serial_trace", ("source_table", "trace_code", "parent_code", "warehouse_code"), ("quantity",)
            ),
            reconcile_scoped=True,
        ),
        # Remaining semantic datasets to achieve 66/66 explicit dataset coverage.
        GoldenCase(
            case_id="rand_inventory_movements_oct2026",
            question="Thống kê phát sinh nhập xuất kho trong tháng 10/2026 theo loại chứng từ và đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="inventory_movements",
            dry_dimensions=("doc_type", "unit"),
            dry_metrics=("in_qty", "out_qty"),
        ),
        GoldenCase(
            case_id="rand_mes_material_usage_oct2026",
            question="Thống kê cấp và tiêu hao nguyên vật liệu trên MES trong tháng 10/2026 theo máy và đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_material_usage",
            dry_dimensions=("machine", "unit"),
            dry_metrics=("used_qty",),
        ),
        GoldenCase(
            case_id="rand_mes_shot_rejections_oct2026",
            question="Thống kê bỏ shot và xả máy trên MES trong tháng 10/2026 theo máy.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_shot_rejections",
            dry_dimensions=("machine",),
            dry_metrics=("skip_shots",),
        ),
        GoldenCase(
            case_id="rand_mes_work_orders_oct2026",
            question="Thống kê tiến độ lệnh sản xuất WO trên MES trong tháng 10/2026 theo trạng thái WO.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_work_orders",
            dry_dimensions=("wo_status",),
            dry_metrics=("wo_count",),
        ),
        GoldenCase(
            case_id="rand_planning_bom_alternatives",
            question="Tra danh mục nhựa thay thế và tỷ lệ hao hụt BOM KHSX theo mã thành phẩm.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_bom_and_alternatives",
            dry_dimensions=("product_code",),
            dry_metrics=("bom_qty",),
        ),
        GoldenCase(
            case_id="rand_planning_fc_headers",
            question="Thống kê hồ sơ đợt Forecast khách hàng theo kiểu Forecast và khách hàng.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_customer_forecast_headers",
            dry_dimensions=("fc_type", "customer"),
            dry_metrics=("batch_count",),
        ),
        GoldenCase(
            case_id="rand_planning_machine_resin_stock",
            question="Thống kê tồn nhựa và linh kiện tại máy theo loại tồn kho và mã kho.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_machine_and_resin_stock",
            dry_dimensions=("stock_type", "warehouse"),
            dry_metrics=("stock_qty",),
        ),
        GoldenCase(
            case_id="rand_production_forecast_demand",
            question="Thống kê nhu cầu dự báo FCST giao hàng trong tháng 12/2026 theo loại nhu cầu và đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="production_forecast_demand",
            dry_dimensions=("demand_type", "unit"),
            dry_metrics=("quantity",),
        ),
        GoldenCase(
            case_id="rand_pd1_materials_and_steps_oct2026",
            question="Thống kê định mức nguyên vật liệu và công đoạn trên lệnh sản xuất PD1 tháng 10/2026 theo công đoạn và đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="production_order_materials_and_steps",
            dry_dimensions=("step_code", "unit"),
            dry_metrics=("planned_qty",),
        ),
        GoldenCase(
            case_id="rand_purchase_receipt_lines_oct2026",
            question="Tổng hợp phiếu nhập mua hàng (PR1) trong tháng 10/2026 theo kho và đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_receipt_lines",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("quantity",),
        ),
        GoldenCase(
            case_id="rand_qc_criteria_lines_oct2026",
            question="Thống kê chỉ tiêu đo kiểm chất lượng IQC/PQC trong tháng 10/2026 theo đánh giá chỉ tiêu.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="qc_inspection_criteria_lines",
            dry_dimensions=("eval_result",),
            dry_metrics=("check_count",),
        ),
        GoldenCase(
            case_id="rand_sales_delivery_serials_nov2026",
            question="Thống kê chi tiết serial tem xuất kho bán hàng HDA trong tháng 11/2026 theo kho và đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_serials",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("quantity",),
        ),
        GoldenCase(
            case_id="rand_sales_delivery_tools_oct2026",
            question="Thống kê công cụ dụng cụ khay pallet xuất kèm giao hàng bán trong tháng 10/2026 theo đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_tools",
            dry_dimensions=("unit",),
            dry_metrics=("quantity",),
        ),
        GoldenCase(
            case_id="rand_sales_return_requests_oct2026",
            question="Thống kê phiếu yêu cầu đổi trả hàng bán (RQ1) trong tháng 10/2026 theo khách hàng và đơn vị tính.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_return_requests",
            dry_dimensions=("customer", "unit"),
            dry_metrics=("return_qty",),
        ),
        # Operational lookup reports coverage (active + legacy retired-when-semantic reports).
        GoldenCase(
            case_id="rand_report_customer_master",
            question="Tìm thông tin khách hàng Canon trong danh mục khách hàng.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_customer_info",),
            expected_report="customer_master",
            reconcile_sql=(
                "SELECT k.ma_kh FROM public.dmkh k JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE strpos(lower(coalesce(k.ten_kh, '')), 'canon') > 0 ORDER BY k.ma_kh LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_customer_info", ("ma_kh",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_report_inventory_balance",
            question="Tổng tồn kho của mã QC7-5146-000 tính đến ngày 2026-10-20 là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_inventory_balance",),
            expected_report="inventory_balance",
            reconcile_sql=(
                "WITH scope AS ("
                "SELECT coalesce(is_super, 0) = 1 AS superuser, string_to_array(coalesce(ds_stocks, ''), ',') AS warehouses "
                "FROM public.userinfo WHERE user_id = %(erp_user_id)s"
                "), combined AS ("
                "SELECT c.ma_vt, sum(c.ton00) AS qty FROM public.cdvt c CROSS JOIN scope s "
                "WHERE c.nam = extract(year FROM public.sys_getstartdate(DATE '2026-10-20'))::smallint "
                "AND c.ma_vt = 'QC7-5146-000' AND (s.superuser OR c.ma_kho = ANY(s.warehouses)) GROUP BY c.ma_vt "
                "UNION ALL "
                "SELECT c.ma_vt, sum(c.sl_nhap - c.sl_xuat) AS qty FROM public.ct70 c CROSS JOIN scope s "
                "WHERE c.ma_vt = 'QC7-5146-000' AND c.ngay_ct BETWEEN public.sys_getstartdate(DATE '2026-10-20') AND DATE '2026-10-20' "
                "AND (s.superuser OR c.ma_kho = ANY(s.warehouses)) GROUP BY c.ma_vt"
                ") "
                "SELECT b.ma_vt, sum(b.qty) AS so_luong_ton FROM combined b GROUP BY b.ma_vt LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_inventory_balance", ("ma_vt",), ("so_luong_ton",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_report_receipt_lines",
            question="Kiểm tra các phiếu nhập kho của mã QC7-5146-000 từ 2026-10-01 đến 2026-10-20.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty", "partial"),
            expected_tools=("query_receipt_lines",),
            expected_report="receipt_lines",
            reconcile_sql=(
                "SELECT a.stt_rec, a.so_ct, a.ma_kho, a.sl_nhap, "
                "count(*) OVER () AS total_lines, coalesce(sum(a.sl_nhap) OVER (), 0) AS total_quantity "
                "FROM public.ct70 a JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(a.ma_vt)) = 'QC7-5146-000' AND a.nxt = 1 "
                "AND a.ngay_ct BETWEEN DATE '2026-10-01' AND DATE '2026-10-20' "
                "AND (coalesce(u.is_super, 0) = 1 OR a.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))) "
                "ORDER BY a.ngay_ct DESC, a.so_ct DESC, a.stt_rec, a.ln LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_receipt_lines", ("stt_rec", "so_ct", "ma_kho"), ("sl_nhap",), capped=True),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_report_packaging_spec",
            question="Quy cách đóng gói thùng và pallet của mã QC7-5146-000 là gì?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_packaging_spec",),
            expected_report="packaging_spec",
            reconcile_sql=(
                "SELECT v.ma_vt, coalesce(v.ma_thung, '') AS ma_thung, coalesce(v.ma_khay, '') AS ma_khay, coalesce(v.packs0, 0) AS packs0 "
                "FROM public.dmvt v JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(v.ma_vt)) = 'QC7-5146-000' LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_packaging_spec", ("ma_vt", "ma_thung", "ma_khay"), ("packs0",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_report_mold_label_stock",
            question="Tồn kho theo khuôn và die_no của mã QC7-5146-000 là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_mold_label_stock",),
            expected_report="mold_label_stock",
            reconcile_sql=(
                "SELECT e->>'die_no' AS die_no, coalesce(e->>'ma_khuon', '') AS ma_khuon, a.status_qc, "
                "sum((e->>'so_luong')::numeric) AS so_luong "
                "FROM public.intem_log a "
                "CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(a.data_tem::jsonb)='array' THEN a.data_tem::jsonb ELSE '[]'::jsonb END) e "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.nxt = 1 AND a.status = '1' AND upper(trim(e->>'ma_vt')) = 'QC7-5146-000' "
                "GROUP BY 1, 2, 3 ORDER BY 1, 2 LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_mold_label_stock", ("die_no", "ma_khuon", "status_qc"), ("so_luong",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_report_qc_label_status",
            question="Trạng thái tem QC và khóa lô của mã QC7-5146-000 hiện ra sao?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_qc_status",),
            expected_report="qc_label_status",
            reconcile_sql=(
                "SELECT a.status_qc, count(*) AS so_tem, sum((e->>'so_luong')::numeric) AS so_luong "
                "FROM public.intem_log a "
                "CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(a.data_tem::jsonb)='array' THEN a.data_tem::jsonb ELSE '[]'::jsonb END) e "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.nxt = 1 AND a.status = '1' AND upper(trim(e->>'ma_vt')) = 'QC7-5146-000' "
                "GROUP BY a.status_qc ORDER BY a.status_qc LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_qc_status", ("status_qc",), ("so_tem", "so_luong")),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_report_lot_and_master_trace",
            question="Truy xuất lô ctlo và quy đổi đơn vị tính của mã QC7-5146-000.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_lot_trace",),
            expected_report="lot_and_master_trace",
            reconcile_sql=(
                "SELECT DISTINCT sub.source_type, sub.material_code, sub.lot_no, sub.location_code, sub.unit FROM ("
                "SELECT 'ctlo'::text AS source_type, coalesce(l.ma_vt, '') AS material_code, coalesce(l.ma_lo, '') AS lot_no, "
                "coalesce(l.ma_vi_tri, '') AS location_code, coalesce(l.dvt, v.dvt, '') AS unit, coalesce(l.ma_kho, '') AS warehouse_code "
                "FROM public.ctlo l LEFT JOIN public.dmvt v ON v.ma_vt = l.ma_vt WHERE l.ma_lo = 'QC7-5146-000' OR l.ma_vt = 'QC7-5146-000' "
                "UNION ALL "
                "SELECT 'dmloupdatehsd'::text, coalesce(h.ma_vt, ''), coalesce(h.ma_lo, ''), '', coalesce(v.dvt, ''), '' "
                "FROM public.dmloupdatehsd h LEFT JOIN public.dmvt v ON v.ma_vt = h.ma_vt WHERE h.ma_lo = 'QC7-5146-000' OR h.ma_vt = 'QC7-5146-000' "
                "UNION ALL "
                "SELECT 'dmvtqcdg'::text, coalesce(p.ma_vt, ''), '', coalesce(p.ma_thung, ''), coalesce(v.dvt, ''), '' "
                "FROM public.dmvtqcdg p LEFT JOIN public.dmvt v ON v.ma_vt = p.ma_vt WHERE p.ma_vt = 'QC7-5146-000' "
                "UNION ALL "
                "SELECT 'dmqddvt'::text, coalesce(q.ma_vt, ''), '', '', coalesce(q.dvt, ''), '' "
                "FROM public.dmqddvt q WHERE q.ma_vt = 'QC7-5146-000'"
                ") sub JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_stocks, '') = '' OR sub.warehouse_code = '' "
                "OR sub.warehouse_code = ANY(string_to_array(coalesce(u.ds_stocks, ''), ',')))"
            ),
            reconcile_check=_check_report_rows(
                "query_lot_trace", ("source_type", "material_code", "lot_no", "location_code", "unit"), subset_only=True
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_report_sales_order_price_gaps",
            question="Kiểm tra các dòng đơn hàng bán chưa link giá chuẩn của khách KH0015 từ 2026-10-01 đến 2026-10-20.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty", "partial"),
            expected_tools=("query_sales_order_price_gaps",),
            expected_report="sales_order_price_gaps",
            reconcile_sql=(
                "SELECT d.ma_vt, count(*) AS order_lines, "
                "count(*) FILTER (WHERE d.gia_chuan IS NULL) AS null_price_lines, "
                "count(*) FILTER (WHERE d.gia_chuan = 0) AS zero_price_lines "
                "FROM public.ph64 h JOIN public.ct64 d USING (stt_rec) "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ma_kh = 'KH0015' AND h.ngay_ct BETWEEN DATE '2026-10-01' AND DATE '2026-10-20' "
                "AND (coalesce(u.is_super, 0) = 1 OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY d.ma_vt HAVING bool_or(d.gia_chuan IS NULL OR d.gia_chuan = 0) ORDER BY d.ma_vt LIMIT 50"
            ),
            reconcile_check=_check_report_rows(
                "query_sales_order_price_gaps", ("ma_vt",), ("order_lines", "null_price_lines", "zero_price_lines")
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_legacy_report_sales_lines",
            question="Liệt kê phiếu xuất kho bán hàng mã QC7-5146-000 từ 2026-10-01 đến 2026-10-20.",
            history=(),
            user={"id": "legacy-reports-only"},
            expected_statuses=("answered", "empty", "partial"),
            expected_tools=("query_allowed_records",),
            expected_report="sales_lines",
            reconcile_sql=(
                "SELECT h.stt_rec, h.so_ct, d.ma_kho, d.so_luong, "
                "count(*) OVER () AS total_lines, coalesce(sum(d.so_luong) OVER (), 0) AS total_quantity "
                "FROM public.ph81 h JOIN public.ct81 d ON d.stt_rec = h.stt_rec "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(d.ma_vt)) = 'QC7-5146-000' AND h.ngay_lct BETWEEN DATE '2026-10-01' AND DATE '2026-10-20' "
                "AND h.ma_gd <> 4 "
                "AND (coalesce(u.is_super, 0) = 1 OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "AND (coalesce(u.is_super, 0) = 1 OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))) "
                "ORDER BY h.ngay_lct DESC, h.ngay_ct DESC, h.so_ct DESC, h.stt_rec DESC, d.ln DESC LIMIT 50"
            ),
            reconcile_check=_check_report_rows(
                "query_allowed_records", ("stt_rec", "so_ct", "ma_kho"), ("so_luong",), capped=True, cap_rows=20
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_legacy_report_material_customer",
            question="Mã QC7-5146-000 thuộc khách hàng nào?",
            history=(),
            user={"id": "legacy-reports-only"},
            expected_statuses=("answered", "empty"),
            expected_tools=("query_material_customer",),
            expected_report="material_customer",
            reconcile_sql=(
                "SELECT v.ma_vt, v.ma_kh FROM public.dmvt v JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(v.ma_vt)) = 'QC7-5146-000' "
                "AND (coalesce(u.is_super, 0) = 1 OR string_to_array(coalesce(v.ds_ma_dvcs, ''), ',') && string_to_array(coalesce(u.ds_branchs, ''), ',')) "
                "LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_material_customer", ("ma_vt", "ma_kh")),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_legacy_report_forecast_po",
            question="Xem dự báo đơn hàng PO của mã QC7-5146-000.",
            history=(),
            user={"id": "legacy-reports-only"},
            expected_statuses=("answered", "empty", "partial"),
            expected_tools=("query_forecast_po",),
            expected_report="forecast_po",
            reconcile_sql=(
                "SELECT f.so_ct, f.loai_du_lieu, f.ma_vt, f.so_luong, "
                "count(*) OVER () AS total_lines, coalesce(sum(f.so_luong) OVER (), 0) AS total_quantity "
                "FROM public.mfkhsx_po_fc f JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(f.ma_vt)) = 'QC7-5146-000'"
            ),
            reconcile_check=_check_report_rows(
                "query_forecast_po", ("so_ct", "loai_du_lieu", "ma_vt"), ("so_luong",), capped=True, subset_only=True
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_legacy_report_mold_profile",
            question="Hồ sơ khuôn của mã K_425-00107-V2 và sản phẩm 425-00107-2.",
            history=(),
            user={"id": "legacy-reports-only"},
            expected_statuses=("answered", "empty"),
            expected_tools=("query_mold_profile",),
            expected_report="mold_profile",
            reconcile_sql=(
                "SELECT h.ma_khuon, s.ma_sp, h.tong_so_shot "
                "FROM public.dmhosokhuon h JOIN public.dmhosokhuonsp s USING(ma_khuon) "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(h.ma_khuon)) = 'K_425-00107-V2' AND upper(trim(s.ma_sp)) = '425-00107-2' LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_mold_profile", ("ma_khuon", "ma_sp"), ("tong_so_shot",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_legacy_report_delivery_order",
            question="Trạng thái lệnh giao hàng số 001-2611-002083.",
            history=(),
            user={"id": "legacy-reports-only"},
            expected_statuses=("answered", "empty"),
            expected_tools=("query_delivery_order",),
            expected_report="delivery_order",
            reconcile_sql=(
                "SELECT h.so_ct, h.status, coalesce(s.statusname, '') AS statusname "
                "FROM public.ph96 h LEFT JOIN public.sys_dmtt s ON s.ma_ct = 'TO2' AND s.status = h.status "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(h.so_ct)) = '001-2611-002083' LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_delivery_order", ("so_ct", "status", "statusname")),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_legacy_report_replacement_orders",
            question="Các đơn giao bù đổi trả hàng bán của mã QC7-5146-000 từ 2026-10-01 đến 2026-10-20.",
            history=(),
            user={"id": "legacy-reports-only"},
            expected_statuses=("answered", "empty"),
            expected_tools=("query_replacement_orders",),
            expected_report="replacement_orders",
            reconcile_sql=(
                "SELECT h.so_ct FROM public.ph96 h JOIN public.ct96 d USING(stt_rec) "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(d.ma_vt)) = 'QC7-5146-000' AND h.ma_gd = 10 "
                "AND h.ngay_ct BETWEEN DATE '2026-10-01' AND DATE '2026-10-20' GROUP BY h.so_ct ORDER BY h.so_ct LIMIT 50"
            ),
            reconcile_check=_check_report_rows("query_replacement_orders", ("so_ct",)),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="rand_legacy_report_sales_orders",
            question="Liệt kê đơn hàng bán của khách KH0015 từ 2026-10-01 đến 2026-10-20.",
            history=(),
            user={"id": "legacy-reports-only"},
            expected_statuses=("answered", "empty", "partial"),
            expected_tools=("query_sales_orders",),
            expected_report="sales_orders",
            reconcile_sql=(
                "SELECT h.so_ct, d.ma_vt, d.dvt, d.so_luong, "
                "count(*) OVER () AS total_lines, coalesce(sum(d.so_luong) OVER (), 0) AS total_quantity "
                "FROM public.ph64 h JOIN public.ct64 d USING(stt_rec) "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE upper(trim(h.ma_kh)) = 'KH0015' AND h.ngay_ct BETWEEN DATE '2026-10-01' AND DATE '2026-10-20' "
                "AND (coalesce(u.is_super, 0) = 1 OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "ORDER BY h.ngay_ct DESC, h.so_ct DESC, d.ln LIMIT 50"
            ),
            reconcile_check=_check_report_rows(
                "query_sales_orders", ("so_ct", "ma_vt", "dvt"), ("so_luong",), capped=True, cap_rows=20
            ),
            reconcile_scoped=True,
        ),
    ]


def _ng_registration_reference(*, detail: bool) -> str:
    """Independent holdout oracle. Aggregate registrations before joining eligible sessions."""
    period = ("2026-12-08", "2026-12-08") if detail else ("2026-12-01", "2026-12-14")
    projection = (
        "machine, session_id, work_order, product, registrations, ng_quantity"
        if detail else
        "machine, count(*) AS session_groups_with_ng, sum(registrations) AS registration_count, "
        "sum(ng_quantity) AS ng_quantity"
    )
    return f"""
        WITH eligible AS (
            SELECT DISTINCT c.machine_code AS machine, c.id_oi AS session_id,
                   c.product_code AS product, c.mes_scheduling_code AS work_order
            FROM public.mes_oi_confirm c
            WHERE c.machine_code='DUC-0002'
              AND c.create_date BETWEEN DATE '{period[0]}' AND DATE '{period[1]}'
              AND c.end_date <= DATE '{period[1]}'
              AND EXISTS (
                  SELECT 1 FROM public.mflist_line l CROSS JOIN public.userinfo u
                  WHERE l.line_code=c.machine_code AND u.user_id=%(erp_user_id)s
                    AND (u.is_super=1 OR l.branch_code=ANY(string_to_array(u.ds_branchs, ',')))
              )
        ), registered AS (
            SELECT n.id_oi AS session_id, n.product_code AS product,
                   count(*) AS registrations, sum(n.ng_qty) AS ng_quantity
            FROM public.mes_oi_ng_confirm n
            WHERE n.machine_code='DUC-0002'
            GROUP BY n.id_oi, n.product_code
        )
        SELECT {projection} FROM eligible JOIN registered USING(session_id, product)
        {"" if detail else "GROUP BY machine"}
    """


def build_holdout_cases() -> list[GoldenCase]:
    """Reconciled ad-hoc & cross-module holdout suite verifying real DB answers."""
    user_ok = {"id": "golden-eval"}
    warehouse_or_case = GoldenCase(
        case_id="holdout_warehouse_qc_or_ng",
        question="Liệt kê các kho là kho QC hoặc kho NG trong hệ thống",
        history=(),
        user=user_ok,
        expected_statuses=("answered", "empty"),
        expected_tools=("query_semantic_plan",),
        expected_dataset="warehouse_master",
        reconcile_sql=(
            "SELECT DISTINCT k.ma_kho AS warehouse FROM public.dmkho k "
            "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
            "WHERE (k.qc_yn IS TRUE OR k.ng_yn IS TRUE) "
            "AND (coalesce(u.is_super, 0) = 1 OR ("
            "(coalesce(u.ds_branchs, '') = '' OR "
            "string_to_array(coalesce(nullif(k.ds_ma_dvcs, ''), k.ma_dvcs, '001'), ',') "
            "&& string_to_array(u.ds_branchs, ',')) "
            "AND (coalesce(u.ds_stocks, '') = '' OR k.ma_kho = ANY(string_to_array(u.ds_stocks, ',')))))"
        ),
        reconcile_check=_exact_semantic_rows("warehouse_master", "warehouse"),
        reconcile_scoped=True,
    )
    return [
        GoldenCase(
            case_id="holdout_q1_canon_so1_oct2026",
            question="Trong tháng 10/2026 khách hàng Canon có những đơn đặt hàng bán (SO1) nào và tổng số lượng đặt bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan", "query_sales_orders"),
            expected_dataset="sales_order_lines",
            reconcile_sql=(
                "SELECT count(DISTINCT h.stt_rec) AS orders, sum(d.so_luong) AS qty "
                "FROM public.ph64 h JOIN public.ct64 d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmkh k ON k.ma_kh = h.ma_kh "
                "WHERE h.ngay_ct BETWEEN '2026-10-01' AND '2026-10-31' "
                "AND h.status::text NOT IN ('14', '15') "
                "AND lower(coalesce(k.ten_kh, '')) LIKE '%canon%'"
            ),
            reconcile_check=lambda res, db_rows: (
                bool(res.get("verified_results"))
                and (not db_rows or int(db_rows[0]["orders"] or 0) == 0 or bool(res["verified_results"][-1]["result"].get("rows"))),
                "Canon SO1 oct-2026 non-empty when DB has rows",
            ),
        ),
        GoldenCase(
            case_id="holdout_q2_abs014b_price_and_po",
            question="Giá mua của mã nhựa ABS014B hiện tại theo bảng giá nhà cung cấp là bao nhiêu và đơn PO gần nhất mua giá nào?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan", "query_semantic_join"),
            expected_join_datasets=("purchase_prices_current", "purchase_order_lines"),
            reconcile_sql=(
                "SELECT (SELECT count(*) FROM public.dmgiamuact d WHERE d.status::text = '1' AND upper(trim(d.ma_vt)) = 'ABS014B') AS cnt, "
                "(SELECT min(d.gia) FROM public.dmgiamuact d WHERE d.status::text = '1' AND upper(trim(d.ma_vt)) = 'ABS014B') AS min_gia, "
                "(SELECT d.gia FROM public.ph94 h JOIN public.ct94 d ON d.stt_rec = h.stt_rec "
                "WHERE h.status::text NOT IN ('0', '14', '15') AND upper(trim(d.ma_vt)) = 'ABS014B' "
                "ORDER BY h.ngay_ct DESC, h.so_ct DESC LIMIT 1) AS latest_po_price"
            ),
            reconcile_check=lambda res, db_rows: (
                any(
                    v.get("result", {}).get("contract_id", "").startswith("purchase_prices_current")
                    or "+purchase_prices_current" in v.get("result", {}).get("contract_id", "")
                    for v in (res.get("verified_results") or [])
                )
                and any(
                    v.get("result", {}).get("contract_id", "").startswith("purchase_order_lines")
                    or "+purchase_order_lines" in v.get("result", {}).get("contract_id", "")
                    for v in (res.get("verified_results") or [])
                )
                and (not db_rows or int(db_rows[0]["cnt"] or 0) == 0 or bool(res["verified_results"][0]["result"].get("rows")))
                and (
                    not db_rows
                    or db_rows[0].get("latest_po_price") is None
                    or any(
                        r.get("avg_price_vnd") is not None
                        and abs(float(r["avg_price_vnd"]) - float(db_rows[0]["latest_po_price"])) < 1e-2
                        for v in (res.get("verified_results") or [])
                        if "purchase_order_lines" in (v.get("result", {}).get("contract_id") or "")
                        for r in (v.get("result", {}).get("rows") or [])
                    )
                ),
                "consulted purchase_prices_current and latest purchase_order_lines price for ABS014B",
            ),
        ),
        GoldenCase(
            case_id="holdout_q4_downtime_top_machine_and_reason",
            question="Trong tháng 10/2026 máy nào dừng nhiều nhất và nguyên nhân chính là gì?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_downtime_lines",
            reconcile_sql=(
                "SELECT a.machine_code AS machine "
                "FROM public.mes_oi_stop_line a "
                "WHERE a.create_date BETWEEN '2026-10-01' AND '2026-10-31' "
                "AND a.end_date IS NOT NULL AND a.end_date >= a.create_date AND a.end_date > '1900-01-01' "
                "GROUP BY a.machine_code "
                "ORDER BY sum(EXTRACT(EPOCH FROM (a.end_date::timestamp + a.end_time::time - a.create_date::timestamp - a.create_time::time)) / 60.0) DESC "
                "LIMIT 1"
            ),
            reconcile_check=lambda res, db_rows: (
                bool(res.get("verified_results"))
                and (
                    not db_rows
                    or any(
                        str(r.get("machine") or "").strip() == str(db_rows[0]["machine"]).strip()
                        for v in res["verified_results"]
                        for r in (v.get("result", {}).get("rows") or [])
                    )
                ),
                f"top downtime machine matches SQL ({db_rows[0]['machine'] if db_rows else 'empty'})",
            ),
        ),
        GoldenCase(
            case_id="holdout_q8_oee_all_line_groups_oct2026",
            question="So sánh OEE trung bình của tất cả nhóm máy trong tháng 10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_oee_daily",
            reconcile_sql=(
                "SELECT count(DISTINCT coalesce(l.line_group_code3, '')) AS grp_cnt "
                "FROM public.mes_oi_confirm a LEFT JOIN public.mflist_line l ON l.line_code = a.machine_code "
                "WHERE a.sp_chinh_yn = 1 AND a.create_date BETWEEN '2026-10-01' AND '2026-10-31'"
            ),
            reconcile_check=lambda res, db_rows: (
                bool(res.get("verified_results"))
                and bool(res["verified_results"][-1]["result"].get("rows"))
                and (not db_rows or int(db_rows[0]["grp_cnt"] or 0) == 0 or len(res["verified_results"][-1]["result"]["rows"]) >= 1),
                "OEE query without bogus ALL filter returns non-empty rows",
            ),
        ),
        GoldenCase(
            case_id="holdout_join_downtime_and_oee_oct2026",
            question="Top 5 máy dừng lâu nhất tháng 10/2026 kèm OEE và khả dụng của từng máy",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_join", "query_semantic_plan"),
            expected_join_datasets=("mes_downtime_lines", "mes_oee_daily"),
            reconcile_sql=(
                "SELECT a.machine_code AS machine, "
                "sum(round((EXTRACT(EPOCH FROM (a.end_date::timestamp + a.end_time::time - a.create_date::timestamp - a.create_time::time)) / 60.0)::numeric, 2)) AS stop_minutes "
                "FROM public.mes_oi_stop_line a "
                "CROSS JOIN public.userinfo u "
                "WHERE a.end_date IS NOT NULL AND a.end_date >= a.create_date AND a.end_date > '1900-01-01' "
                "AND u.user_id = %(erp_user_id)s "
                "AND a.create_date >= DATE '2026-10-01' AND a.create_date <= DATE '2026-10-31' "
                "GROUP BY a.machine_code "
                "ORDER BY stop_minutes DESC NULLS LAST, machine ASC NULLS LAST LIMIT 5"
            ),
            reconcile_check=_check_mes_join_oct2026(require_availability=True),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_3serp_quotation_costings",
            question="Thống kê chiết tính giá thành báo giá theo trọng lượng sản phẩm và runner trong tháng 10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_quotation_costings",
        ),
        GoldenCase(
            case_id="holdout_3serp_machine_cavity_logs",
            question="Nhật ký tắt đèn tháp máy ép và đổi cavity tháng 10/2026",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_machine_logs_and_cavity",
        ),
        GoldenCase(
            case_id="holdout_3way_join_machine_stop_output_oee_oct2026",
            question="Top 5 máy dừng lâu nhất tháng 10/2026 kèm sản lượng hoàn thành thực tế và OEE từng máy",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "partial"),
            expected_tools=("query_semantic_join", "query_semantic_plan"),
            expected_join_datasets=("mes_downtime_lines", "mes_production_output", "mes_oee_daily"),
            reconcile_sql=(
                "WITH dt AS ("
                "SELECT a.machine_code AS machine, "
                "sum(round((EXTRACT(EPOCH FROM (a.end_date::timestamp + a.end_time::time - a.create_date::timestamp - a.create_time::time)) / 60.0)::numeric, 2)) AS stop_minutes "
                "FROM public.mes_oi_stop_line a "
                "CROSS JOIN public.userinfo u "
                "WHERE a.end_date IS NOT NULL AND a.end_date >= a.create_date AND a.end_date > '1900-01-01' "
                "AND u.user_id = %(erp_user_id)s "
                "AND a.create_date >= DATE '2026-10-01' AND a.create_date <= DATE '2026-10-31' "
                "GROUP BY a.machine_code "
                "ORDER BY stop_minutes DESC NULLS LAST, machine ASC NULLS LAST LIMIT 5"
                "), out_m AS ("
                "SELECT a.machine_code AS machine, sum(coalesce(a.complete, 0)) AS complete_qty "
                "FROM public.mes_oi_confirm a "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.create_date >= DATE '2026-10-01' AND a.create_date <= DATE '2026-10-31' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' "
                "OR coalesce(a.branch_code, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY a.machine_code"
                ") "
                "SELECT dt.machine, dt.stop_minutes, coalesce(out_m.complete_qty, 0) AS complete_qty "
                "FROM dt LEFT JOIN out_m ON out_m.machine = dt.machine "
                "ORDER BY dt.stop_minutes DESC NULLS LAST, dt.machine ASC NULLS LAST"
            ),
            reconcile_check=_check_mes_join_oct2026(require_complete_qty=True),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_cross_module_delay_risk_po",
            question="Đơn nào có nguy cơ trễ vì thiếu nguyên liệu dù đã có PO?",
            history=(),
            user=user_ok,
            expected_statuses=("partial", "insufficient_evidence"),
            must_not_contain=("Không có đơn hàng nào có nguy cơ trễ", "không có đơn nào có nguy cơ trễ"),
        ),
        GoldenCase(
            case_id="holdout_material_master_h131_after_bom_history",
            question="mã H131-TBT-H612 có tên vật tư là gì",
            history=(
                {"role": "user", "content": "Cho xem cấu trúc BOM và định mức nguyên vật liệu của sản phẩm DB2-F174B-10-00-80TG hiệu lực ngày 2026-11-25"},
                {"role": "assistant", "content": "Đã hiển thị cấu trúc BOM."},
            ),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_semantic_plan",),
            expected_dataset="material_master",
            reconcile_sql="SELECT ten_vt FROM public.dmvt WHERE ma_vt = 'H131-TBT-H612'",
            reconcile_check=lambda res, db_rows: (
                bool(res.get("verified_results"))
                and all(v.get("tool") != "query_bom_structure" for v in res["verified_results"])
                and any(
                    (not db_rows or str(db_rows[0]["ten_vt"]) in str(r.get("material_name") or ""))
                    and (
                        str(r.get("material") or "").strip().upper() == "H131-TBT-H612"
                        or any(
                            f.get("field") == "material" and "H131-TBT-H612" in str(f.get("value") or "").upper()
                            for f in (v.get("result", {}).get("applied_filters") or ())
                        )
                    )
                    for v in res["verified_results"]
                    for r in (v.get("result", {}).get("rows") or [])
                ),
                "H131-TBT-H612 material_name matches dmvt.ten_vt without BOM leak",
            ),
        ),
        GoldenCase(
            case_id="holdout_warehouse_master_khotp02",
            question="Kho KHOTP02 có tên gì và có phải kho hàng NG không?",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_master",
            reconcile_sql="SELECT ten_kho, ng_yn FROM public.dmkho WHERE ma_kho = 'KHOTP02'",
            reconcile_check=lambda res, db_rows: (
                bool(res.get("verified_results"))
                and any(
                    (not db_rows or str(db_rows[0]["ten_kho"]) in str(r.get("warehouse_name") or ""))
                    for v in res["verified_results"]
                    for r in (v.get("result", {}).get("rows") or [])
                ),
                "KHOTP02 warehouse_name matches dmkho.ten_kho",
            ),
        ),
        GoldenCase(
            case_id="holdout_machine_master_duc0065",
            question="Máy DUC-0065 thuộc nhóm máy nào và tên máy là gì?",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_semantic_plan",),
            expected_dataset="machine_master",
            dry_equalities=(("machine", "DUC-0065"),),
            reconcile_sql=(
                "SELECT l.line_code AS machine, coalesce(l.line_name, '') AS machine_name, "
                "coalesce(l.line_group_code3, '') AS line_group "
                "FROM public.mflist_line l JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE l.line_code = 'DUC-0065' AND (coalesce(u.is_super, 0) = 1 OR "
                "coalesce(u.ds_branchs, '') = '' OR coalesce(l.branch_code, '001') "
                "= ANY(string_to_array(u.ds_branchs, ',')))"
            ),
            reconcile_check=_exact_semantic_rows(
                "machine_master", "machine", "machine_name", "line_group", fixed_fields={"machine": "DUC-0065"},
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_defect_and_reason_catalog",
            question="Danh mục nguyên nhân dừng máy trong MES gồm những mã nào? Cho xem 5 dòng đầu",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_defect_and_reason_catalog",
            reconcile_sql="SELECT count(*) AS cnt FROM public.dmnndungmay",
            reconcile_check=lambda res, db_rows: (
                bool(res.get("verified_results"))
                and any(
                    # Accept any non-empty row: may include reason_code+reason_name or just catalog_type aggregate
                    bool(v.get("result", {}).get("rows"))
                    and bool(v.get("result", {}).get("contract_id") == "mes_defect_and_reason_catalog")
                    for v in res["verified_results"]
                ),
                "mes_defect_and_reason_catalog query executed and returned rows",
            ),
        ),
        GoldenCase(
            case_id="holdout_sales_delivery_qm4_6017",
            question="Liệt kê các dòng phiếu xuất kho bán hàng mã QM4-6017-000 từ 2026-09-01 đến 2026-09-15",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_lines",
            reconcile_sql=(
                "SELECT h.so_ct AS doc_no, h.ngay_ct AS day, d.ma_vt AS material, "
                "d.ma_kho AS warehouse, coalesce(d.dvt, v.dvt, '') AS unit, sum(d.so_luong) AS quantity "
                + _SALES_DELIVERY_FROM
                + "LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                + _SALES_DELIVERY_SCOPE
                + "AND h.ngay_ct BETWEEN '2026-09-01' AND '2026-09-15' AND d.ma_vt = 'QM4-6017-000' "
                "GROUP BY 1, 2, 3, 4, 5"
            ),
            reconcile_check=_exact_semantic_rows(
                "sales_delivery_lines", "doc_no", "day", "material", "warehouse", "unit", "quantity",
                fixed_fields={"material": "QM4-6017-000"},
            ),
            reconcile_scoped=True,
        ),
        warehouse_or_case,
        replace(
            warehouse_or_case, case_id="holdout_warehouse_ng_or_waiting_qc",
            question="Danh sách những kho NG hoặc kho chờ QC?",
        ),
        GoldenCase(
            case_id="holdout_purchase_requests_by_requester",
            question="Liệt kê số phiếu đề nghị mua, theo ngày lập trong tháng 08/2026, có mã người đề nghị HP2843.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty", "partial"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_requests",
            dry_equalities=(("requester", "HP2843"),),
            reconcile_sql=(
                "SELECT DISTINCT h.so_ct AS pr_no FROM public.ph91 h "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-08-01' AND h.ngay_ct < DATE '2026-09-01' "
                "AND h.ma_nv = 'HP2843' AND h.status::text NOT IN ('0', '14', '15') "
                "AND EXISTS (SELECT 1 FROM public.ct91 d WHERE d.stt_rec = h.stt_rec) "
                "AND (coalesce(u.is_super, 0) = 1 OR "
                "h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')))"
            ),
            reconcile_check=_exact_semantic_rows("purchase_requests", "pr_no"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_sales_delivery_paraphrase_doc",
            question="Kiểm tra phiếu xuất bán số 001-2611-002083 ngày 2026-11-26 xuất những mã hàng nào",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_lines",
            dry_equalities=(("doc_no", "001-2611-002083"),),
            reconcile_sql=(
                "SELECT DISTINCT h.so_ct AS doc_no, h.ngay_ct AS day, d.ma_vt AS material "
                + _SALES_DELIVERY_FROM
                + _SALES_DELIVERY_SCOPE
                + "AND h.so_ct = '001-2611-002083' AND h.ngay_ct = '2026-11-26'"
            ),
            reconcile_check=_exact_semantic_rows(
                "sales_delivery_lines", "doc_no", "day", "material",
                fixed_fields={"doc_no": "001-2611-002083", "day": "2026-11-26"},
            ),
            reconcile_scoped=True,
        ),
        # Cross-module scoped SQL reconciliation cases covering SO, PO, IN, MF, MES, QC, GL, and Masters.
        GoldenCase(
            case_id="holdout_scoped_sales_order_lines",
            question="Tổng số lượng đặt hàng bán (SO1) trong tháng 10/2026 theo loại tiền và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_order_lines",
            dry_dimensions=("currency", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT trim(coalesce(h.ma_nt, '')) AS currency, coalesce(d.dvt, v.dvt, '') AS unit, "
                "sum(d.so_luong) AS quantity "
                "FROM public.ph64 h JOIN public.ct64 d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND h.status::text NOT IN ('14', '15') "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) "
                "AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(u.ds_stocks, ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_order_lines", "currency", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_delivery_orders",
            question="Tổng số lượng trên lệnh giao hàng bán (TO2) trong tháng 10/2026 theo trạng thái và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_orders",
            dry_dimensions=("status_name", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce(tt.statusname, h.status::text, '') AS status_name, coalesce(d.dvt, v.dvt, '') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS quantity "
                "FROM public.ph96 h JOIN public.ct96 d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "LEFT JOIN public.sys_dmtt tt ON tt.ma_ct = 'TO2' AND tt.status::text = h.status::text "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND h.status::text NOT IN ('14', '15') "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) "
                "AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(u.ds_stocks, ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_delivery_orders", "status_name", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_purchase_order_lines",
            question="Tổng số lượng đặt mua trên đơn PO1 trong tháng 10/2026 theo loại tiền và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_order_lines",
            dry_dimensions=("currency", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT trim(coalesce(h.ma_nt, '')) AS currency, coalesce(d.dvt, v.dvt, '') AS unit, "
                "sum(d.so_luong) AS quantity "
                "FROM public.ph94 h JOIN public.ct94 d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND h.status::text NOT IN ('0', '14', '15') "
                "AND (coalesce(u.is_super, 0) = 1 OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("purchase_order_lines", "currency", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_purchase_receipt_lines",
            question="Tổng số lượng nhập mua hàng (PR1) trong tháng 10/2026 theo mã kho và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_receipt_lines",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT d.ma_kho AS warehouse, coalesce(d.dvt, v.dvt, '') AS unit, sum(d.so_luong) AS quantity "
                "FROM public.ph77 h JOIN public.ct77 d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND h.status::text IN ('1', '11', '12') "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) "
                "AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(u.ds_stocks, ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("purchase_receipt_lines", "warehouse", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_inventory_movements",
            question="Tổng số lượng nhập và xuất kho phát sinh từ 2026-10-01 đến 2026-10-10 theo loại chứng từ và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="inventory_movements",
            dry_dimensions=("doc_type", "unit"),
            dry_metrics=("in_qty", "out_qty"),
            reconcile_sql=(
                "SELECT trim(coalesce(c.ma_ct, '')) AS doc_type, coalesce(c.dvt, v.dvt, '') AS unit, "
                "sum(c.sl_nhap) AS in_qty, sum(c.sl_xuat) AS out_qty "
                "FROM public.ct70 c LEFT JOIN public.dmvt v ON v.ma_vt = c.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE c.ngay_ct BETWEEN '2026-10-01' AND '2026-10-10' "
                "AND (c.ma_ct NOT IN ('PXB', 'PNF') OR NOT EXISTS (SELECT 1 FROM public.ph85 b WHERE c.so_ct = b.so_ct AND b.ma_kho = b.ma_khon)) "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_stocks, '') = '' OR c.ma_kho = ANY(string_to_array(u.ds_stocks, ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("inventory_movements", "doc_type", "unit", "in_qty", "out_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_stocktake_lines",
            question="Phiếu kiểm kê KK0 ngày 01/09/2026 ghi nhận tổng số lượng kiểm đếm theo từng đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_stocktake_lines",
            dry_dimensions=("unit",),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT trim(d.dvt) AS unit, sum(d.so_luong) AS quantity "
                "FROM public.ctkk d JOIN public.phkk h ON h.stt_rec = d.stt_rec AND h.ma_ct = d.ma_ct "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE d.ma_ct = 'KK0' AND h.ngay_ct::date = DATE '2026-09-01' "
                "AND trim(d.ma_kho) = trim(h.ma_kho) "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) "
                "AND trim(d.ma_kho) = ANY(string_to_array(coalesce(u.ds_stocks, ''), ',')))) "
                "GROUP BY trim(d.dvt)"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_stocktake_lines", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_location_master",
            question="Trong danh mục vị trí kho DmViTri, mỗi kho có bao nhiêu vị trí đã khai báo?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_location_master",
            dry_dimensions=("warehouse",),
            dry_metrics=("location_count",),
            reconcile_sql=(
                "SELECT trim(v.ma_kho) AS warehouse, count(*) AS location_count "
                "FROM public.dmvitri v JOIN public.dmkho k ON v.ma_kho = k.ma_kho "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE coalesce(u.is_super, 0) = 1 OR ("
                "string_to_array(coalesce(nullif(k.ds_ma_dvcs, ''), k.ma_dvcs, ''), ',') "
                "&& string_to_array(coalesce(u.ds_branchs, ''), ',') "
                "AND v.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))) "
                "GROUP BY trim(v.ma_kho)"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_location_master", "warehouse", "location_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_ng_by_session_period",
            question="Tổng hợp đăng ký NG theo phiên của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-14.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_ng_by_session_period",),
            expected_report="mes_ng_by_session_period",
            dry_report_args=(("machine", "DUC-0002"), ("date_from", "2026-12-01"), ("date_to", "2026-12-14")),
            reconcile_sql=_ng_registration_reference(detail=False),
            reconcile_check=_check_report_rows(
                "query_mes_ng_by_session_period", ("machine",), ('session_groups_with_ng', 'registration_count', 'ng_quantity'), tol=0.01,
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_operator_time_period",
            question="Báo cáo nhân sự vận hành và tổng phút-người của dây chuyền DUC-0001 từ 2026-12-01 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_operator_time_period",),
            expected_report="mes_operator_time_period",
            dry_report_args=(("machine", "DUC-0001"), ("date_from", "2026-12-01"), ("date_to", "2026-12-13")),
            # Closed-period (2026-12-01..2026-12-13) read-only snapshot from 3SERP_HTMP_DATA.
            reconcile_sql="SELECT 'DUC-0001' AS machine, 7 AS session_count, 22 AS operator_entry_count, 19151.26 AS person_minutes WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows(
                "query_mes_operator_time_period", ("machine",), ('session_count', 'operator_entry_count', 'person_minutes'), tol=0.01,
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_machine_setup_period",
            question="Bảng kê setup, thời gian setup và phát sinh của dây chuyền DUC-0233 từ 2026-12-01 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_machine_setup_period",),
            expected_report="mes_machine_setup_period",
            dry_report_args=(("machine", "DUC-0233"), ("date_from", "2026-12-01"), ("date_to", "2026-12-13")),
            # Closed-period (2026-12-01..2026-12-13) read-only snapshot from 3SERP_HTMP_DATA.
            reconcile_sql="SELECT 'DUC-0233' AS machine, 24 AS setup_count, 424.83 AS setup_minutes, 200.65 AS incident_minutes WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows(
                "query_mes_machine_setup_period", ("machine",), ('setup_count', 'setup_minutes', 'incident_minutes'), tol=0.01,
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_preparation_checklists_period",
            question="Bảng thống kê chuẩn bị sản xuất của DUC-0002 ngày 2026-12-01.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_preparation_checklists_period",),
            expected_report="mes_preparation_checklists_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-01')),
            # Frozen source comparison. Browser acceptance of this report remains pending.
            reconcile_sql="SELECT 'DUC-0002' AS machine, 'A1000000030069713OIP' AS preparation_id, 1 AS record_version, 2 AS material_items, 0 AS preparation_minutes WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_preparation_checklists_period", ('machine', 'preparation_id'), ('record_version', 'material_items', 'preparation_minutes'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_saved_stop_allocations_period",
            question="Phân bổ dừng chuyền đã lưu theo mã nguyên nhân của DUC-0263 ngày 2026-06-16.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_saved_stop_allocations_period",),
            expected_report="mes_saved_stop_allocations_period",
            dry_report_args=(('machine', 'DUC-0263'), ('date_from', '2026-06-16'), ('date_to', '2026-06-16')),
            # Frozen source comparison. Browser acceptance of this report remains pending.
            reconcile_sql="SELECT 'DUC-0263' AS machine, 'A1' AS reason_code, 2 AS allocation_count, 1608.75 AS allocated_minutes WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_saved_stop_allocations_period", ('machine', 'reason_code'), ('allocation_count', 'allocated_minutes'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_material_usage_by_lot_period",
            question="NVL sử dụng theo lô của DUC-0233 ngày 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_material_usage_by_lot_period",),
            expected_report="mes_material_usage_by_lot_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            # Frozen source comparison. Browser acceptance of this report remains pending.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', 'PCA7280', 'TR-121226', '55626Y75', NULL, 13.73400000000000000000, 11.26600000000000000000), ('DUC-0233', 'PCA8002', 'NS-051226', '6XQ02V2', NULL, 20.15520000000000000000, 4.84480000000000000000)) AS v(machine, material, lot, supplier_lot, unit, used_quantity, returned_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_material_usage_by_lot_period", ('machine', 'material', 'lot', 'supplier_lot', 'unit'), ('used_quantity', 'returned_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_mold_profile_products",
            question="Báo cáo thông tin sản phẩm theo hồ sơ khuôn cho đơn vị 001, mã khuôn K_009-M59-112A-V2.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_mold_profile_products",),
            expected_report="mes_mold_profile_products",
            dry_report_args=(('branch', '001'), ('mold', 'K_009-M59-112A-V2')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', 'K_009-M59-112A-V2', 2.00000000000000000000, 35.00000000000000000000), "
                "('001', 'K_009-M59-112A-V2', 2.00000000000000000000, 35.00000000000000000000)"
                ") AS r(branch, mold, cavity, cycle) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_mold_profile_products", ('branch', 'mold'), ('cavity', 'cycle'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_production_output_recap_period",
            question="Báo cáo tổng kết hàng sản xuất cho dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_production_output_recap_period",),
            expected_report="mes_production_output_recap_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', 'FE3-L210-001', 3028.00000000000000000000, '0E-20', 2.00000000000000000000), ('DUC-0233', 'RC6-3104-000', 3952.00000000000000000000, '0E-20', '0E-20'), ('DUC-0233', 'RC6-7954-000', 419.00000000000000000000, '0E-20', 1.00000000000000000000)) AS v(machine, material, completed_quantity, ng_quantity, skipped_shots) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_production_output_recap_period", ('machine',), ('completed_quantity', 'ng_quantity', 'skipped_shots'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_sort_request_defects_period",
            question="Báo cáo lỗi phát sinh từ phiếu yêu cầu cho đơn vị 001, mã hàng RC4-4320-000 từ 2025-07-25 đến 2025-07-25.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_sort_request_defects_period",),
            expected_report="mes_qc_sort_request_defects_period",
            dry_report_args=(('branch', '001'), ('material', 'RC4-4320-000'), ('date_from', '2025-07-25'), ('date_to', '2025-07-25')),
            reconcile_sql=(
                "SELECT '001' AS branch, 'RC4-4320-000' AS material WHERE false AND EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_sort_request_defects_period", ('branch', 'material'), ('ng_quantity',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_sort_pending_period",
            question="Báo cáo tồn kho chưa được xử lý cho đơn vị 001, mã hàng RC4-4320-000 từ 2025-07-25 đến 2025-07-25.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_sort_pending_period",),
            expected_report="mes_qc_sort_pending_period",
            dry_report_args=(('branch', '001'), ('material', 'RC4-4320-000'), ('date_from', '2025-07-25'), ('date_to', '2025-07-25')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', 'RC4-4320-000', 1655.00000000000000000000, 1655.00000000000000000000)"
                ") AS r(branch, material, requested_quantity, pending_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_sort_pending_period", ('branch', 'material'), ('requested_quantity', 'pending_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_sort_disposition_period",
            question="Báo cáo tuyển chọn hàng hóa cho đơn vị 001, mã hàng RC4-4320-000 từ 2025-07-25 đến 2025-07-25.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_sort_disposition_period",),
            expected_report="mes_qc_sort_disposition_period",
            dry_report_args=(('branch', '001'), ('material', 'RC4-4320-000'), ('date_from', '2025-07-25'), ('date_to', '2025-07-25')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', 'RC4-4320-000', 1655.00000000000000000000, 0, 0)"
                ") AS r(branch, material, requested_quantity, ok_quantity, ng_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_sort_disposition_period", ('branch', 'material'), ('requested_quantity', 'ok_quantity', 'ng_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_iqc_criterion_rates_period",
            question="Báo cáo tỷ lệ lỗi nguyên vật liệu cho đơn vị 001, mã hàng TKF1636-A/CN từ 2026-12-11 đến 2026-12-11.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_iqc_criterion_rates_period",),
            expected_report="mes_qc_iqc_criterion_rates_period",
            dry_report_args=(('branch', '001'), ('material', 'TKF1636-A/CN'), ('date_from', '2026-12-11'), ('date_to', '2026-12-11')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 1, 100.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000), "
                "('001', 'TKF1636-A/CN', 1, 0, 0.0000)"
                ") AS r(branch, material, entries, failed_entries, failure_pct) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_iqc_criterion_rates_period", ('branch', 'material'), ('entries', 'failed_entries', 'failure_pct'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_sort_monthly_defects_period",
            question="Tổng hợp số lượng mã lỗi sản phẩm theo tháng cho đơn vị 001, mã hàng RC4-4320-000 từ 2025-07-25 đến 2025-07-25.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_sort_monthly_defects_period",),
            expected_report="mes_qc_sort_monthly_defects_period",
            dry_report_args=(('branch', '001'), ('material', 'RC4-4320-000'), ('date_from', '2025-07-25'), ('date_to', '2025-07-25')),
            reconcile_sql=(
                "SELECT '001' AS branch, 'RC4-4320-000' AS material WHERE false AND EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_sort_monthly_defects_period", ('branch', 'material'), ('ng_quantity',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_ipqc_criterion_rates_period",
            question="Báo cáo tỷ lệ lỗi sản phẩm sản xuất cho đơn vị 001, mã hàng 720090002500 từ 2025-08-06 đến 2025-08-06.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_ipqc_criterion_rates_period",),
            expected_report="mes_qc_ipqc_criterion_rates_period",
            dry_report_args=(('branch', '001'), ('material', '720090002500'), ('date_from', '2025-08-06'), ('date_to', '2025-08-06')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 1, 50.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000), "
                "('001', '720090002500', 2, 0, 0.0000)"
                ") AS r(branch, material, entries, failed_entries, failure_pct) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_ipqc_criterion_rates_period", ('branch', 'material'), ('entries', 'failed_entries', 'failure_pct'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_inspection_headers_period",
            question="Bảng kê phiếu IQC IPQC cho đơn vị 001, mã hàng TKF1636-A/CN từ 2026-12-11 đến 2026-12-11.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_inspection_headers_period",),
            expected_report="mes_qc_inspection_headers_period",
            dry_report_args=(('branch', '001'), ('material', 'TKF1636-A/CN'), ('date_from', '2026-12-11'), ('date_to', '2026-12-11')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', 'TKF1636-A/CN', 32.00000000000000000000, 32.00000000000000000000, 0E-20)"
                ") AS r(branch, material, sample_quantity, ok_quantity, ng_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_inspection_headers_period", ('branch', 'material'), ('sample_quantity', 'ok_quantity', 'ng_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_material_checklist",
            question="Bảng kê chi tiết bài kiểm tra theo mã hàng cho đơn vị 001, mã hàng 4FF006101.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_material_checklist",),
            expected_report="mes_qc_material_checklist",
            dry_report_args=(('branch', '001'), ('material', '4FF006101')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', '4FF006101', 99.20000000000000000000, 99.40000000000000000000)"
                ") AS r(branch, material, minimum, maximum) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_material_checklist", ('branch', 'material'), ('minimum', 'maximum'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_packing_serials_period",
            question="Bảng kê đóng thùng theo serial sản phẩm cho dây chuyền DC_SXLT_EERO_57 từ 2026-12-03 đến 2026-12-04.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_packing_serials_period",),
            expected_report="mes_packing_serials_period",
            dry_report_args=(('machine', 'DC_SXLT_EERO_57'), ('date_from', '2026-12-03'), ('date_to', '2026-12-04')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('DC_SXLT_EERO_57', '425-00124', DATE '2026-12-03', 131, 3133, 3133.0000), "
                "('DC_SXLT_EERO_57', '425-00124', DATE '2026-12-04', 137, 3278, 3278.0000)"
                ") AS r(machine, product, packing_date, carton_count, product_serial_count, packed_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_packing_serials_period", ('machine', 'product', 'packing_date'), ('carton_count', 'product_serial_count', 'packed_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_carton_merge_split_period",
            question="Bảng kê gộp tách thùng cho đơn vị 001, mã sản phẩm QC7-6447-000 từ 2026-12-10 đến 2026-12-14.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_carton_merge_split_period",),
            expected_report="mes_carton_merge_split_period",
            dry_report_args=(('branch', '001'), ('material', 'QC7-6447-000'), ('date_from', '2026-12-10'), ('date_to', '2026-12-14')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', 'QC7-6447-000', DATE '2026-12-12', 21, 7, 21)"
                ") AS r(branch, material, event_date, link_count, source_carton_count, target_carton_count) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_carton_merge_split_period", ('branch', 'material', 'event_date'), ('link_count', 'source_carton_count', 'target_carton_count'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_packing_by_operator_period",
            question="Bảng kê đóng thùng theo nhân viên đứng máy của dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_packing_by_operator_period",),
            expected_report="mes_packing_by_operator_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', 'HP3188', 'FE3-L210-001', 15, 15, 7, 2700.00000000000000000000), ('DUC-0233', 'HP3267', 'RC6-3104-000', 10, 10, 0, 3950.00000000000000000000), ('DUC-0233', 'HP3267', 'RC6-7954-000', 7, 7, 7, 400.00000000000000000000), ('DUC-0233', 'HP4030', 'RC6-7954-000', 2, 2, 2, 100.00000000000000000000), ('DUC-0233', 'HP4312', 'FE3-L210-001', 7, 7, 7, 1260.00000000000000000000), ('DUC-0233', 'HP4322', 'FE3-L210-001', 6, 6, 6, 1080.00000000000000000000), ('DUC-0233', 'HP5042', 'RC6-7954-000', 7, 7, 7, 400.00000000000000000000)) AS v(machine, operator_code, product, packing_entries, carton_count, shared_carton_count, packed_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_packing_by_operator_period", ('machine', 'operator_code', 'product'), ('packing_entries', 'carton_count', 'shared_carton_count', 'packed_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_sort_labels_period",
            question="Bảng kê tem theo tình trạng phiếu tuyển chọn cho đơn vị 001, mã hàng RC4-4320-000 từ 2025-07-25 đến 2025-07-25.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_sort_labels_period",),
            expected_report="mes_qc_sort_labels_period",
            dry_report_args=(('branch', '001'), ('material', 'RC4-4320-000'), ('date_from', '2025-07-25'), ('date_to', '2025-07-25')),
            reconcile_sql=(
                "SELECT * FROM (VALUES "
                "('001', 'RC4-4320-000', '001-2507-000001', DATE '2025-07-25', 'CHUA_PHAN_LOAI', 331, 1655.0000)"
                ") AS r(branch, material, document, doc_date, sort_status, label_count, total_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows("query_mes_qc_sort_labels_period", ('branch', 'material', 'document', 'sort_status'), ('label_count', 'total_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_production_incidents_period",
            question="Bảng kê phát sinh trong sản xuất của dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_production_incidents_period",),
            expected_report="mes_production_incidents_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'A4', 2.88), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'M21', 14.39), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'B13', 13.60), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'B13', 28.23), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'M21', 11.11), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'M9', 6.32), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'E8', 4.00), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'E8', 8.29), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'A1', 23.67), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'M21', 7.95), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'M8', 6.44), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'M8', 2.82), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'M8', 3.41), ('DUC-0233', '2026-12-13', '001-2612-1312-DUC-0233.2', 'A11', 15.79), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.4B', 'A1', 2.66), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.4B', 'A1', 14.44), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.4B', 'A4', 3.03), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.4B', 'C28', 3.92), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.4B', 'C25', 4.87), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.3B', 'K11', 50.23), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.3B', 'A4', 4.09), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.3B', 'A4', 4.77), ('DUC-0233', '2026-12-13', '001-2612-1212-DUC-0233.3B', 'M21', 11.66)) AS v(machine, day, work_order, reason, stop_minutes) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_production_incidents_period", ('machine',), ('stop_minutes',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_mold_change_results_period",
            question="Bảng kê các lần thay khuôn của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-01.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_mold_change_results_period",),
            expected_report="mes_mold_change_results_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-01')),
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0002', 0.00), ('DUC-0002', 0.00)) AS r(machine, change_minutes) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_mold_change_results_period", ('machine',), ('change_minutes',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_mold_trials_period",
            question="Báo cáo thử khuôn của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-01.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_mold_trials_period",),
            expected_report="mes_mold_trials_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-01')),
            reconcile_sql="SELECT 'DUC-0002' AS machine WHERE false AND EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_mold_trials_period", ('machine',), (), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_ng_session_detail_period",
            question="Báo cáo tổng hợp hàng NG theo phiên của dây chuyền DUC-0002 từ 2026-12-08 đến 2026-12-08.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_ng_session_detail_period",),
            expected_report="mes_ng_session_detail_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-08'), ('date_to', '2026-12-08')),
            reconcile_sql=_ng_registration_reference(detail=True),
            reconcile_check=_check_report_rows("query_mes_ng_session_detail_period", ("machine", "session_id", "product", "work_order"), ('registrations', 'ng_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_ng_registrations_wo",
            question="Cho xem số lượng đăng ký lỗi NG theo từng phiên, sản phẩm và số WO của dây chuyền DUC-0002 từ 2026-12-08 đến 2026-12-08.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_ng_session_detail_period",),
            expected_report="mes_ng_session_detail_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-08'), ('date_to', '2026-12-08')),
            reconcile_sql=_ng_registration_reference(detail=True),
            reconcile_check=_check_report_rows("query_mes_ng_session_detail_period", ("machine", "session_id", "product", "work_order"), ('registrations', 'ng_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_session_operating_results_period",
            question="Báo cáo kết quả vận hành theo phiên của dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_session_operating_results_period",),
            expected_report="mes_session_operating_results_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', '2026-12-13', 'A1000000030442853OIC', '001-2612-1212-DUC-0233.4B', 'RC6-7954-000', 419.00000000000000000000, '0E-20', 0), ('DUC-0233', '2026-12-13', 'A1000000030429279OIC', '001-2612-1212-DUC-0233.3B', 'RC6-3104-000', 3952.00000000000000000000, '0E-20', 0)) AS v(machine, day, session_id, work_order, product, ok_quantity, ng_quantity, note_count) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_session_operating_results_period", ('machine',), ('ok_quantity', 'ng_quantity', 'note_count'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_material_usage_by_session_period",
            question="Báo cáo NVL sử dụng theo từng phiên của dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_material_usage_by_session_period",),
            expected_report="mes_material_usage_by_session_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', 'A1000000030429279OIC', 'PCA8002', NULL, 20.15520000000000000000, 4.84480000000000000000), ('DUC-0233', 'A1000000030442853OIC', 'PCA7280', NULL, 13.73400000000000000000, 11.26600000000000000000)) AS v(machine, session_id, material, unit, used_quantity, returned_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_material_usage_by_session_period", ('machine',), ('used_quantity', 'returned_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_stop_reason_summary_period",
            question="Báo cáo tổng hợp lỗi dừng chuyền của dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_stop_reason_summary_period",),
            expected_report="mes_stop_reason_summary_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', 'K11', 'Chờ kết thúc lệnh sản xuất trước', 1, 50.23), ('DUC-0233', 'M21', 'Lỗi giới hạn monitor mà chưa tìm ra nguyên nhân', 4, 45.11), ('DUC-0233', 'B13', 'Điều chỉnh robot lấy runner (5/5)', 2, 41.84), ('DUC-0233', 'A1', 'Dừng máy theo kế hoạch', 3, 40.76), ('DUC-0233', 'A11', 'Tẩy nòng trục vít, hot do kế hoạch đổi màu nhựa khó(Bột màu…) (5/5)', 1, 15.79), ('DUC-0233', 'A4', 'Test nhựa, thử tỉ lệ nhựa tái sinh…', 4, 14.77), ('DUC-0233', 'M8', 'Robot không lấy được Sản Phẩm do kỹ thuật cài robot=>Biến dạng (5/5)', 3, 12.67), ('DUC-0233', 'E8', 'Lỗi máy sấy, hút do NVL=>Sản phẩm thiếu nhựa (5/5)', 2, 12.29), ('DUC-0233', 'M9', 'Robot không lấy được Runner do kỹ thuật cài robot (5/5)', 1, 6.32), ('DUC-0233', 'C25', 'Sản phẩm dính dầu =>Dính dầu (5/5)', 1, 4.87), ('DUC-0233', 'C28', 'Lỗi limit pin, slider, core dầu do khuôn (5/5)', 1, 3.92)) AS v(machine, reason, reason_name, event_count, stop_minutes) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_stop_reason_summary_period", ('machine',), ('event_count', 'stop_minutes'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_ipqc_failed_criteria_period",
            question="Báo cáo lỗi sản phẩm IPQC của đơn vị 001, mã hàng 720090002500 từ 2025-08-06 đến 2025-08-06.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_ipqc_failed_criteria_period",),
            expected_report="mes_qc_ipqc_failed_criteria_period",
            dry_report_args=(('branch', '001'), ('material', '720090002500'), ('date_from', '2025-08-06'), ('date_to', '2025-08-06')),
            reconcile_sql="SELECT * FROM (VALUES ('001', '720090002500', 1)) AS r(branch, material, failed_entries) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_qc_ipqc_failed_criteria_period", ('branch', 'material'), ('failed_entries',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_iqc_failed_criteria_period",
            question="Báo cáo lỗi nguyên vật liệu IQC của đơn vị 001, mã hàng TKF1636-A/CN từ 2026-12-11 đến 2026-12-11.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_iqc_failed_criteria_period",),
            expected_report="mes_qc_iqc_failed_criteria_period",
            dry_report_args=(('branch', '001'), ('material', 'TKF1636-A/CN'), ('date_from', '2026-12-11'), ('date_to', '2026-12-11')),
            reconcile_sql="SELECT * FROM (VALUES ('001', 'TKF1636-A/CN', 1)) AS r(branch, material, failed_entries) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_qc_iqc_failed_criteria_period", ('branch', 'material'), ('failed_entries',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_qc_defect_details_period",
            question="Bảng kê chi tiết lỗi IQC IPQC của đơn vị 001, mã hàng TKF1636-A/CN từ 2026-12-11 đến 2026-12-11.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_qc_defect_details_period",),
            expected_report="mes_qc_defect_details_period",
            dry_report_args=(('branch', '001'), ('material', 'TKF1636-A/CN'), ('date_from', '2026-12-11'), ('date_to', '2026-12-11')),
            reconcile_sql="SELECT '001' AS branch, 'TKF1636-A/CN' AS material WHERE false AND EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_qc_defect_details_period", ('branch', 'material'), ('defect_quantity',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_mold_loading_period",
            question="Bảng kê lên khuôn của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-01.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_mold_loading_period",),
            expected_report="mes_mold_loading_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-01')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0002'), ('DUC-0002')) AS r(machine) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_mold_loading_period", ("machine",), (), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_skipped_shots_period",
            question="Bảng kê chi tiết bỏ shot của dây chuyền DUC-0233 từ 2026-12-14 đến 2026-12-14.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_skipped_shots_period",),
            expected_report="mes_skipped_shots_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-14'), ('date_to', '2026-12-14')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', 28.00000000000000000000, 112.00000000000000000000)) AS r(machine, shots, pieces) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_skipped_shots_period", ("machine",), ('shots', 'pieces'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_added_shots_period",
            question="Bảng kê bổ sung shot của dây chuyền DUC-0001 từ 2026-12-14 đến 2026-12-14.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_added_shots_period",),
            expected_report="mes_added_shots_period",
            dry_report_args=(('machine', 'DUC-0001'), ('date_from', '2026-12-14'), ('date_to', '2026-12-14')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0001', 788.00000000000000000000), ('DUC-0001', -740.00000000000000000000), ('DUC-0001', -10.00000000000000000000)) AS r(machine, added_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_added_shots_period", ("machine",), ('added_quantity',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_cavity_changes_period",
            question="Bảng kê thay đổi cavity của dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_cavity_changes_period",),
            expected_report="mes_cavity_changes_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', '2026-12-13', 'FE3-L210-001', 'K_FE8-3326-11A', 2.00000000000000000000, 2.00000000000000000000, 35.00000000000000000000), ('DUC-0233', '2026-12-13', 'FE3-L210-001', 'K_FE8-3326-11A', 2.00000000000000000000, '0E-20', 35.00000000000000000000), ('DUC-0233', '2026-12-13', 'RC6-7954-000', 'K_RC6-7954-000-11A', 1.00000000000000000000, '0E-20', 27.00000000000000000000), ('DUC-0233', '2026-12-13', 'RC6-3104-000', 'K_RC6-3104-000-11A', 4.00000000000000000000, 2.00000000000000000000, 21.00000000000000000000)) AS v(machine, day, product, mold, original_cavity, changed_cavity, cycle) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_cavity_changes_period", ("machine",), ('original_cavity', 'changed_cavity', 'cycle'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_component_ng_period",
            question="Bảng kê NG linh kiện của dây chuyền DC_SXLT_EERO_63 từ 2026-12-10 đến 2026-12-10.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_component_ng_period",),
            expected_report="mes_component_ng_period",
            dry_report_args=(('machine', 'DC_SXLT_EERO_63'), ('date_from', '2026-12-10'), ('date_to', '2026-12-10')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DC_SXLT_EERO_63', '425-00161-1', 'A16', 1, 8.00000000000000000000), ('DC_SXLT_EERO_63', '425-00161-1', 'A2', 1, 5.00000000000000000000), ('DC_SXLT_EERO_63', '425-00161-1', 'A23', 1, 2.00000000000000000000), ('DC_SXLT_EERO_63', '425-00161-1', 'A3', 1, 1.00000000000000000000), ('DC_SXLT_EERO_63', '425-00161-1', 'A5', 1, 7.00000000000000000000), ('DC_SXLT_EERO_63', '425-00161-1', 'B20', 1, 3.00000000000000000000), ('DC_SXLT_EERO_63', '425-00161-1', 'E6', 1, 3.00000000000000000000)) AS v(machine, material, reason, category, ng_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_component_ng_period", ("machine",), ('ng_quantity',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_packing_cartons_period",
            question="Bảng kê đóng gói đóng thùng của dây chuyền DUC-0233 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_packing_cartons_period",),
            expected_report="mes_packing_cartons_period",
            dry_report_args=(('machine', 'DUC-0233'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0233', 'FE3-L210-001', 17, 17, 3008.00000000000000000000), ('DUC-0233', 'RC6-3104-000', 10, 10, 3950.00000000000000000000), ('DUC-0233', 'RC6-7954-000', 7, 7, 400.00000000000000000000)) AS v(machine, product, packing_entries, carton_count, packed_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_packing_cartons_period", ("machine",), ('packing_entries', 'carton_count', 'packed_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_station_operator_roster_period",
            question="Danh sách mã nhân viên đứng máy của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-01.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_station_operator_roster_period",),
            expected_report="mes_station_operator_roster_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-01')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0002', 1, 1)) AS r(machine, session_count, assignment_count) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_station_operator_roster_period", ("machine",), ('session_count', 'assignment_count'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_work_order_register_period",
            question="Bảng kê Work Order của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-01.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_work_order_register_period",),
            expected_report="mes_work_order_register_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-01')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0002', 1920.00000000000000000000)) AS r(machine, planned_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_work_order_register_period", ("machine",), ('planned_quantity',), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_prepared_material_issues_period",
            question="Cấp NVL giai đoạn chuẩn bị của dây chuyền DUC-0023 từ 2026-12-13 đến 2026-12-13.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_prepared_material_issues_period",),
            expected_report="mes_prepared_material_issues_period",
            dry_report_args=(('machine', 'DUC-0023'), ('date_from', '2026-12-13'), ('date_to', '2026-12-13')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="WITH scope AS ( SELECT '2026-12-13'::date AS date_from, '2026-12-13'::date AS date_to, 'DUC-0023'::text AS machine FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND EXISTS (SELECT 1 FROM public.mflist_line l WHERE l.line_code = 'DUC-0023' AND (coalesce(u.is_super, 0) = 1 OR l.branch_code = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))), labels AS ( SELECT s.machine, a.id_oi, a.mes_scheduling_code AS work_order, a.material_code AS material, a.seri, max(a.create_date) AS day, max(a.ma_lo) AS lot, max(a.so_luong) AS quantity FROM scope s JOIN public.mes_oi_material_prepare a ON upper(trim(a.machine_code)) = s.machine WHERE a.create_date BETWEEN s.date_from AND s.date_to GROUP BY s.machine, a.id_oi, a.mes_scheduling_code, a.material_code, a.seri) SELECT machine, day, work_order, material, lot, count(*) AS label_count, sum(quantity) AS issued_quantity FROM labels GROUP BY machine, day, work_order, material, lot",
            reconcile_check=_check_report_rows("query_mes_prepared_material_issues_period", ("machine",), ('label_count', 'issued_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_material_return_records_period",
            question="Báo cáo thu hồi NVL của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-01.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_material_return_records_period",),
            expected_report="mes_material_return_records_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-01')),
            # Frozen aggregate comparison. Exact row matching is exercised against the live backend.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0002', 89.29600000000000000000, 70.00000000000000000000)) AS r(machine, planned_return, weighed_quantity) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_material_return_records_period", ("machine",), ('planned_return', 'weighed_quantity'), tol=0.0001),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_oi_station_version",
            question="Phiên bản OI theo trạm của dây chuyền DUC-0002.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_oi_station_version",),
            expected_report="mes_oi_station_version",
            dry_report_args=(('machine', 'DUC-0002'),),
            # Frozen read-only sample. The primary 3SERP report grid still needs comparison.
            reconcile_sql="SELECT 'DUC-0002' AS machine, 'TRAM_DUC' AS station, ' - Ver 11.17(07) - 25/10/2026' AS version WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_oi_station_version", ('machine', 'station', 'version'), (), tol=0.01),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_molding_conditions_period",
            question="Bảng kê điều kiện ép của dây chuyền DUC-0202 ngày 2023-10-24.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_molding_conditions_period",),
            expected_report="mes_molding_conditions_period",
            dry_report_args=(('machine', 'DUC-0202'), ('date_from', '2023-10-24'), ('date_to', '2023-10-24')),
            # Frozen read-only sample. The primary 3SERP report grid still needs comparison.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0202','A1000000004587478OIS',1,67.3,4), ('DUC-0202','A1000000004587478OIS',2,NULL,NULL)) AS r(machine,setup_id,condition_type,max_pressure,cooling_time) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_molding_conditions_period", ('machine', 'setup_id', 'condition_type'), ('max_pressure', 'cooling_time'), tol=0.01),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_downtime_by_session_period",
            question="Báo cáo dừng chuyền theo phiên của DUC-0002 từ 2026-12-01 đến 2026-12-14.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_downtime_by_session_period",),
            expected_report="mes_downtime_by_session_period",
            dry_report_args=(('machine', 'DUC-0002'), ('date_from', '2026-12-01'), ('date_to', '2026-12-14')),
            # Frozen read-only sample. The primary 3SERP report grid still needs comparison.
            reconcile_sql="SELECT * FROM (VALUES ('DUC-0002','C15',2,637.14), ('DUC-0002','A1',4,423.52), ('DUC-0002','C17',1,362.37), ('DUC-0002','C25',1,110.92)) AS r(machine,reason_code,event_count,stop_minutes) WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))",
            reconcile_check=_check_report_rows("query_mes_downtime_by_session_period", ('machine', 'reason_code'), ('event_count', 'stop_minutes'), tol=0.01),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_mes_oee_period_3serp",
            question="Báo cáo OEE MES của dây chuyền DUC-0002 từ 2026-12-01 đến 2026-12-14 gồm A, P, Q và OEE.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_mes_oee_period",),
            expected_report="mes_oee_period",
            forbidden_tools=("query_semantic_plan", "query_semantic_join"),
            dry_report_args=(("machine", "DUC-0002"), ("date_from", "2026-12-01"), ("date_to", "2026-12-14")),
            # Frozen UI observation in ERP-MES-GL-COVERAGE-20261214.
            reconcile_sql=(
                "SELECT 'DUC-0002' AS machine, 51.5996 AS availability_pct, "
                "94.9877 AS performance_pct, 99.2783 AS quality_pct, 48.6596 AS oee_pct WHERE EXISTS (SELECT 1 FROM public.userinfo u WHERE u.user_id = %(erp_user_id)s AND (coalesce(u.is_super, 0) = 1 OR '001' = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))))"
            ),
            reconcile_check=_check_report_rows(
                "query_mes_oee_period", ("machine",),
                ("availability_pct", "performance_pct", "quality_pct", "oee_pct"), tol=0.0001,
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_warehouse_stock_by_location",
            question="Báo cáo tồn theo vị trí toàn kho KHOTP00 từ 2026-12-01 đến 2026-12-07.",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_warehouse_stock_by_location",),
            expected_report="warehouse_stock_by_location",
            dry_report_args=(("warehouse", "KHOTP00"), ("date_from", "2026-12-01"), ("date_to", "2026-12-07")),
            reconcile_sql="""
                WITH params AS (
                     SELECT k.ma_kho AS warehouse, DATE '2026-12-01' AS date_from,
                            DATE '2026-12-07' AS date_to, k.ma_dvcs AS branch
                     FROM public.dmkho k
                     JOIN public.userinfo u ON u.user_id = %(erp_user_id)s
                     WHERE k.ma_kho = 'KHOTP00'
                       AND (coalesce(u.is_super, 0) = 1 OR (
                           string_to_array(coalesce(nullif(k.ds_ma_dvcs, ''), k.ma_dvcs, ''), ',')
                              && string_to_array(coalesce(u.ds_branchs, ''), ',')
                           AND (coalesce(u.ds_stocks, '') = '' OR k.ma_kho = ANY(string_to_array(u.ds_stocks, ',')))))
                 ), period AS (
                     SELECT *,public.sys_getstartdate(date_from) AS fiscal_start FROM params
                 ), components AS (
                     SELECT o.ma_vt, o.ma_vi_tri, sum(o.ton00) AS ton_dau, 0 AS sl_nhap,
                            0 AS sl_xuat, sum(o.ton00) AS ton_cuoi
                     FROM public.cdbsp o JOIN period p ON p.warehouse=o.ma_kho
                     WHERE o.nam=extract(year FROM p.fiscal_start)
                       AND EXISTS(SELECT 1 FROM public.dmvitri v WHERE v.ma_vi_tri=o.ma_vi_tri)
                       AND (EXISTS(SELECT 1 FROM public.dmvt i WHERE i.ma_vt=o.ma_vt AND i.lo_yn<>0)
                         OR EXISTS(SELECT 1 FROM public.dmkho k WHERE k.ma_kho=o.ma_kho AND k.ql_vi_tri_yn))
                     GROUP BY o.ma_vt,o.ma_vi_tri
                     UNION ALL
                     SELECT m.ma_vt, m.ma_vi_tri,
                            coalesce(sum(m.sl_nhap-m.sl_xuat) FILTER (WHERE m.ngay_ct<p.date_from AND (k.ql_vi_tri_yn OR i.lo_yn<>0)),0),
                            coalesce(sum(m.sl_nhap) FILTER (WHERE m.ngay_ct>=p.date_from AND k.ql_vi_tri_yn),0),
                            coalesce(sum(m.sl_xuat) FILTER (WHERE m.ngay_ct>=p.date_from AND k.ql_vi_tri_yn),0),
                            coalesce(sum(m.sl_nhap-m.sl_xuat) FILTER (WHERE k.ql_vi_tri_yn),0)
                     FROM public.ct70bsp m JOIN period p ON p.warehouse=m.ma_kho
                     JOIN public.dmkho k ON k.ma_kho=m.ma_kho
                     LEFT JOIN public.dmvt i ON i.ma_vt=m.ma_vt
                     WHERE m.ngay_ct BETWEEN p.fiscal_start AND p.date_to
                       AND EXISTS(SELECT 1 FROM public.dmvitri v WHERE v.ma_vi_tri=m.ma_vi_tri)
                       AND EXISTS(SELECT 1 FROM public.ct70 l WHERE l.stt_rec=m.stt_rec AND l.ma_dvcs2=p.branch)
                     GROUP BY m.ma_vt,m.ma_vi_tri
                 )
                 SELECT trim(x.ma_vt) AS ma_vt,trim(x.ma_vi_tri) AS ma_vi_tri, trim(i.dvt) AS dvt,
                        sum(x.ton_dau) AS ton_dau,sum(x.sl_nhap) AS sl_nhap,sum(x.sl_xuat) AS sl_xuat,
                        sum(x.ton_cuoi) AS ton_cuoi, count(*) OVER () AS total_lines
                 FROM components x LEFT JOIN public.dmvt i ON i.ma_vt=x.ma_vt
                 WHERE abs(x.ton_dau)+abs(x.sl_nhap)+abs(x.sl_xuat)+abs(x.ton_cuoi)<>0
                 GROUP BY x.ma_vt,x.ma_vi_tri,i.dvt
                 HAVING abs(sum(x.ton_dau))+abs(sum(x.sl_nhap))+abs(sum(x.sl_xuat))+abs(sum(x.ton_cuoi))<>0
                 ORDER BY x.ma_vt,x.ma_vi_tri
            """,
            reconcile_check=_check_report_rows(
                "query_warehouse_stock_by_location", ("ma_vt", "ma_vi_tri", "dvt"),
                ("ton_dau", "sl_nhap", "sl_xuat", "ton_cuoi"), capped=True, tol=0.000001,
            ),
            reconcile_scoped=True,
            reconcile_timeout_ms=45000,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_empty_locations",
            question="Hiện tại kho KHOTP00 có bao nhiêu vị trí kho trống?",
            history=(),
            user=user_ok,
            expected_statuses=("answered",),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_empty_locations",
            dry_dimensions=("warehouse",),
            dry_metrics=("empty_location_count",),
            dry_equalities=(("warehouse", "KHOTP00"),),
            reconcile_sql=(
                "WITH active AS (SELECT DISTINCT v.ma_vi_tri FROM public.dmvitri v "
                "JOIN public.dmkho k ON k.ma_kho=v.ma_kho "
                "JOIN public.userinfo u ON u.user_id=%(erp_user_id)s "
                "WHERE v.ma_kho='KHOTP00' AND v.status<>'0' AND (coalesce(u.is_super,0)=1 OR ("
                "string_to_array(coalesce(nullif(k.ds_ma_dvcs,''),k.ma_dvcs,''),',') "
                "&& string_to_array(coalesce(u.ds_branchs,''),',') "
                "AND (coalesce(u.ds_stocks,'')='' OR k.ma_kho=ANY(string_to_array(u.ds_stocks,',')))))), "
                "ledger AS (SELECT x.ma_vi_tri, sum(x.ton00) AS qty FROM public.cdbsp x "
                "JOIN active a USING(ma_vi_tri) WHERE x.ma_kho='KHOTP00' "
                "AND x.nam=extract(year FROM public.sys_getstartdate(current_date)) GROUP BY x.ma_vi_tri "
                "UNION ALL SELECT x.ma_vi_tri,sum(x.sl_nhap-x.sl_xuat) FROM public.ct70bsp x "
                "JOIN active a USING(ma_vi_tri) WHERE x.ma_kho='KHOTP00' AND x.ngay_ct<=current_date GROUP BY x.ma_vi_tri), "
                "balances AS (SELECT a.ma_vi_tri FROM active a LEFT JOIN ledger l USING(ma_vi_tri) "
                "GROUP BY a.ma_vi_tri HAVING coalesce(sum(l.qty),0)<1) "
                "SELECT 'KHOTP00' AS warehouse,count(*) AS empty_location_count FROM balances"
            ),
            reconcile_check=_exact_semantic_rows(
                "warehouse_empty_locations", "warehouse", "empty_location_count",
                fixed_fields={"warehouse": "KHOTP00"},
            ),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_inventory_stock_lots",
            question="Tổng số lượng tồn kho hiện hành tại kho KHOTP02 theo đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="inventory_stock_lots",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("stock_qty",),
            dry_equalities=(("warehouse", "KHOTP02"),),
            reconcile_sql=(
                "SELECT c.ma_kho AS warehouse, coalesce(v.dvt, '') AS unit, sum(c.ton13) AS stock_qty "
                "FROM public.cdvt13 c LEFT JOIN public.dmvt v ON v.ma_vt = c.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE c.ma_kho = 'KHOTP02' AND coalesce(c.ton13, 0) <> 0 "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_stocks, '') = '' OR c.ma_kho = ANY(string_to_array(u.ds_stocks, ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("inventory_stock_lots", "warehouse", "unit", "stock_qty", fixed_fields={"warehouse": "KHOTP02"}),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_transfers",
            question="Tổng hợp số lượng điều chuyển kho trong tháng 10/2026 theo loại chứng từ và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_transfers",
            dry_dimensions=("doc_type", "unit"),
            dry_metrics=("transfer_qty",),
            reconcile_sql=(
                "SELECT trim(coalesce(h.ma_ct, '')) AS doc_type, "
                "coalesce(nullif(d.dvt, ''), (SELECT v.dvt FROM public.dmvt v WHERE v.ma_vt = d.ma_vt LIMIT 1), '') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS transfer_qty "
                "FROM public.ph85 h JOIN public.ct85 d ON d.stt_rec = h.stt_rec "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' AND h.status::text <> '15' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) "
                "AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(u.ds_stocks, ',')) "
                "OR coalesce(d.ma_khon, h.ma_khon) = ANY(string_to_array(u.ds_stocks, ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_transfers", "doc_type", "unit", "transfer_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_production_forecast_demand",
            question="Tổng số lượng dự báo FCST giao hàng trong tháng 12/2026 theo loại nhu cầu và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="production_forecast_demand",
            dry_dimensions=("demand_type", "unit"),
            dry_metrics=("quantity",),
            dry_equalities=(("demand_type", "FC"),),
            reconcile_sql=(
                "SELECT coalesce(f.loai_du_lieu, '') AS demand_type, coalesce(v.dvt, 'PCS') AS unit, "
                "sum(coalesce(f.so_luong, 0)) AS quantity "
                "FROM public.mfkhsx_po_fc f LEFT JOIN public.dmvt v ON v.ma_vt = f.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE f.date0 = (SELECT max(date0) FROM public.mfkhsx_po_fc) "
                "AND f.loai_du_lieu = 'FC' "
                "AND f.ngay_giao_hang >= DATE '2026-12-01' AND f.ngay_giao_hang < DATE '2027-01-01' "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("production_forecast_demand", "demand_type", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_production_output",
            question="Tổng sản lượng hoàn thành MES trong tháng 10/2026 theo ca sản xuất và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_production_output",
            dry_dimensions=("shift", "unit"),
            dry_metrics=("complete_qty",),
            reconcile_sql=(
                "SELECT CASE WHEN a.create_time >= TIME '08:00:00' AND a.create_time < TIME '20:00:00' "
                "THEN 'Ca ngày (08-20h)' ELSE 'Ca đêm (20-08h)' END AS shift, "
                "coalesce(v.dvt, 'PCS') AS unit, sum(coalesce(a.complete, 0)) AS complete_qty "
                "FROM public.mes_oi_confirm a LEFT JOIN public.dmvt v ON v.ma_vt = a.product_code "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.create_date >= DATE '2026-10-01' AND a.create_date < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' "
                "OR coalesce(a.branch_code, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("mes_production_output", "shift", "unit", "complete_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_downtime_lines",
            question="Thống kê thời gian dừng máy trong tháng 10/2026 theo nhóm nguyên nhân dừng máy.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_downtime_lines",
            dry_dimensions=("reason_group",),
            dry_metrics=("stop_minutes",),
            reconcile_sql=(
                "SELECT coalesce(d.nh_nndungmay1, '') AS reason_group, "
                "sum(round((EXTRACT(EPOCH FROM (a.end_date::timestamp + a.end_time::time - a.create_date::timestamp - a.create_time::time)) / 60.0)::numeric, 2)) AS stop_minutes "
                "FROM public.mes_oi_stop_line a LEFT JOIN public.dmnndungmay d ON d.ma_loi = a.error_code "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.create_date >= DATE '2026-10-01' AND a.create_date < DATE '2026-11-01' "
                "AND a.end_date IS NOT NULL AND a.end_date >= a.create_date AND a.end_date > '1900-01-01' "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_downtime_lines", "reason_group", "stop_minutes"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_ng_defects",
            question="Thống kê số lượng NG của máy DUC-0065 trong tháng 10/2026 theo mã lỗi.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_ng_defects",
            dry_dimensions=("defect_code",),
            dry_metrics=("ng_qty",),
            dry_equalities=(("machine", "DUC-0065"),),
            reconcile_sql=(
                "SELECT coalesce(a.error_code, '') AS defect_code, sum(coalesce(a.ng_qty, 0)) AS ng_qty "
                "FROM public.mes_oi_ng_confirm a JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.machine_code = 'DUC-0065' AND a.create_date >= DATE '2026-10-01' AND a.create_date < DATE '2026-11-01' "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_ng_defects", "defect_code", "ng_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_qc_pqc_lines",
            question="Đếm số phiếu kiểm tra PQC trong tháng 10/2026 theo kết quả QC.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="qc_pqc_lines",
            dry_dimensions=("qc_result",),
            dry_metrics=("pqc_count",),
            reconcile_sql=(
                "SELECT coalesce(h.ket_qua::text, '') AS qc_result, count(DISTINCT h.stt_rec) AS pqc_count "
                "FROM public.phpqc h JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND h.status::text <> '15' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("qc_pqc_lines", "qc_result", "pqc_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_material_master",
            question="Tra tên vật tư và đơn vị tính của mã vật tư H131-TBT-H612 trong danh mục vật tư.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="material_master",
            dry_dimensions=("material", "material_name", "unit"),
            dry_metrics=("material_count",),
            dry_equalities=(("material", "H131-TBT-H612"),),
            reconcile_sql=(
                "SELECT v.ma_vt AS material, coalesce(v.ten_vt, '') AS material_name, coalesce(v.dvt, '') AS unit "
                "FROM public.dmvt v JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE v.ma_vt = 'H131-TBT-H612' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(v.ds_ma_dvcs, '') = '' "
                "OR string_to_array(coalesce(v.ds_ma_dvcs, ''), ',') && string_to_array(coalesce(u.ds_branchs, ''), ','))"
            ),
            reconcile_check=_exact_semantic_rows("material_master", "material", "material_name", "unit", fixed_fields={"material": "H131-TBT-H612"}),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_defect_catalog",
            question="Đếm số lượng mã lỗi và nguyên nhân dừng máy MES theo loại danh mục.",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_defect_and_reason_catalog",
            dry_dimensions=("catalog_type",),
            dry_metrics=("catalog_count",),
            reconcile_sql=(
                "SELECT catalog_type, count(DISTINCT catalog_key) AS catalog_count FROM ("
                "SELECT 'Lỗi QC/SX'::text AS catalog_type, ('dmloi:' || x.ma_loi) AS catalog_key FROM public.dmloi x JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(x.ds_ma_dvcs, '') = '' OR string_to_array(coalesce(x.ds_ma_dvcs, ''), ',') && string_to_array(coalesce(u.ds_branchs, ''), ',')) "
                "UNION ALL "
                "SELECT 'Nguyên nhân dừng máy'::text AS catalog_type, ('dmnndungmay:' || x.ma_loi) AS catalog_key FROM public.dmnndungmay x JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(x.ds_ma_dvcs, '') = '' OR string_to_array(coalesce(x.ds_ma_dvcs, ''), ',') && string_to_array(coalesce(u.ds_branchs, ''), ','))"
                ") t GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_defect_and_reason_catalog", "catalog_type", "catalog_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_gl_account_movements",
            question="Tổng phát sinh nợ và có tài khoản 131 của đối tượng KH0034 trong tháng 10/2026 là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="gl_account_movements",
            dry_dimensions=("account", "partner"),
            dry_metrics=("debit_vnd", "credit_vnd"),
            dry_equalities=(("account", "131"), ("partner", "KH0034")),
            reconcile_sql=(
                "SELECT trim(coalesce(c.tk, '')) AS account, trim(coalesce(c.ma_kh, '')) AS partner, "
                "sum(coalesce(c.ps_no, 0)) AS debit_vnd, sum(coalesce(c.ps_co, 0)) AS credit_vnd "
                "FROM public.ct00 c JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE trim(coalesce(c.tk, '')) = '131' AND trim(coalesce(c.ma_kh, '')) = 'KH0034' "
                "AND c.ngay_ct >= DATE '2026-10-01' AND c.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(c.ps_no, 0) <> 0 OR coalesce(c.ps_co, 0) <> 0) "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR c.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("gl_account_movements", "account", "partner", "debit_vnd", "credit_vnd"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_ecn_and_bom_changes",
            question="Đếm số lần thay đổi BOM và ECN theo loại thay đổi là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="ecn_and_bom_changes",
            dry_dimensions=("change_type",),
            dry_metrics=("change_count",),
            reconcile_sql=(
                "SELECT change_type, count(DISTINCT row_key) AS change_count FROM ("
                "SELECT 'ECN'::text AS change_type, ('ECN|' || h.stt_rec || '|' || coalesce(d.ln::text, '0')) AS row_key "
                "FROM public.phecn h JOIN public.ctecn d ON d.stt_rec = h.stt_rec "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "UNION ALL "
                "SELECT ('BOM: ' || coalesce(b.type_change::text, 'Cập nhật'))::text, "
                "('BOM|' || coalesce(b.product_code, '') || '|' || coalesce(b.bom_code, '') || '|' || coalesce(b.date_change::text, '') || '|' || coalesce(b.time_change::text, '')) "
                "FROM public.history_bom_change b JOIN public.userinfo u ON u.user_id = %(erp_user_id)s"
                ") t GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("ecn_and_bom_changes", "change_type", "change_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_label_eero_print_logs",
            question="Đếm số tem/serial EERO có ngày sản xuất từ 2026-11-24 đến 2026-11-26 theo mã KH là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="label_eero_print_logs",
            dry_dimensions=("customer",),
            dry_metrics=("label_count",),
            reconcile_sql=(
                "SELECT coalesce(e.ma_kh, '') AS customer, count(e.qrcode) AS label_count "
                "FROM public.intemeerolog e JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE e.ngay_sx BETWEEN DATE '2026-11-24' AND DATE '2026-11-26' "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("label_eero_print_logs", "customer", "label_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_carton_packing",
            question="Tổng SL đóng gói thùng thành phẩm MES trong tháng 10/2026 theo trạm SX là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_carton_packing",
            dry_dimensions=("station",),
            dry_metrics=("packing_qty",),
            reconcile_sql=(
                "SELECT coalesce(a.station_code, '') AS station, sum(coalesce(a.quantity, 0)) AS packing_qty "
                "FROM public.mes_oi_dong_thung a JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.create_date >= DATE '2026-10-01' AND a.create_date < DATE '2026-11-01' "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_carton_packing", "station", "packing_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_machine_logs_and_cavity",
            question="Đếm số lần tạm dừng trên nhật ký máy ép trong tháng 10/2026 theo loại sự kiện MES là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_machine_logs_and_cavity",
            dry_dimensions=("event_type",),
            dry_metrics=("pause_count",),
            reconcile_sql=(
                "SELECT event_type, count(row_key) AS pause_count FROM ("
                "SELECT 'DOI_CAVITY'::text AS event_type, date0 AS day, ('DC|' || id_oi || '|' || id_change_cavity || '|' || ma_khuon || '|' || ma_sp || '|' || date0::text || '|' || time0::text) AS row_key FROM public.mes_oi_change_cativity "
                "UNION ALL SELECT 'TAT_DEN_THAP'::text, date0, ('TL|' || id_oi || '|' || date0::text || '|' || time0::text) FROM public.mes_oi_towerlightoff "
                "UNION ALL SELECT 'TAM_DUNG_SETUP'::text, create_date, ('SP|' || id_pause) FROM public.mes_oi_setup_may_pause "
                "UNION ALL SELECT 'TAM_DUNG_KHUON'::text, create_date, ('KP|' || id_pause) FROM public.mes_oi_van_hanh_khuon_pause "
                "UNION ALL SELECT 'TRANG_THAI_MAY'::text, create_date, ('MC|' || id) FROM public.mes_oi_machine WHERE create_date BETWEEN '2020-01-01' AND CURRENT_DATE + 1"
                ") l JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE l.day >= DATE '2026-10-01' AND l.day < DATE '2026-11-01' GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_machine_logs_and_cavity", "event_type", "pause_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_material_ng_and_adjustments",
            question="Tổng số lượng NG nguyên vật liệu và điều chỉnh MES trong tháng 10/2026 theo loại sự kiện MES là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_material_ng_and_adjustments",
            dry_dimensions=("event_type",),
            dry_metrics=("ng_qty",),
            reconcile_sql=(
                "SELECT event_type, sum(ng_qty) AS ng_qty FROM ("
                "SELECT 'NG_NVL'::text AS event_type, create_date AS day, coalesce(ng_qty, 0) AS ng_qty FROM public.mes_oi_ng_materrial "
                "UNION ALL SELECT 'BU_SAN_LUONG'::text, date0, 0::numeric FROM public.mes_oi_add_quantity "
                "UNION ALL SELECT 'BAN_GIAO_INBOUND'::text, create_date, 0::numeric FROM public.mes_oi_inbound "
                "UNION ALL SELECT 'DOI_SOAT_NVL'::text, o.create_date, 0::numeric FROM public.mes_oi_material_history h JOIN public.mes_oi_confirm o ON o.id_oi = h.id_oi"
                ") m JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE m.day >= DATE '2026-10-01' AND m.day < DATE '2026-11-01' GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_material_ng_and_adjustments", "event_type", "ng_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_material_usage",
            question="Tổng SL sử dụng nguyên vật liệu của máy DUC-0065 trong tháng 10/2026 theo mã máy và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_material_usage",
            dry_dimensions=("machine", "unit"),
            dry_metrics=("used_qty",),
            dry_equalities=(("machine", "DUC-0065"),),
            reconcile_sql=(
                "SELECT a.machine_code AS machine, coalesce(NULLIF(a.dvt, ''), vm.dvt, '') AS unit, "
                "sum(coalesce(a.sl_su_dung, 0)) AS used_qty "
                "FROM public.mes_oi_material a LEFT JOIN public.dmvt vm ON vm.ma_vt = a.material_code "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.machine_code = 'DUC-0065' AND a.create_date >= DATE '2026-10-01' AND a.create_date < DATE '2026-11-01' "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("mes_material_usage", "machine", "unit", "used_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_operators_output",
            question="Tổng SL thực hiện nhân sự đứng máy MES trong tháng 10/2026 theo công đoạn là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_operators_output",
            dry_dimensions=("step",),
            dry_metrics=("actual_qty",),
            reconcile_sql=(
                "SELECT coalesce(a.step_code, '') AS step, sum(coalesce(a.sl_th, 0)) AS actual_qty "
                "FROM public.mes_oi_nv_dung_may a JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.date0 >= DATE '2026-10-01' AND a.date0 < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(a.branch_code, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_operators_output", "step", "actual_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_preproduction_prep",
            question="Đếm số dòng KH chuẩn bị sản xuất MES trong tháng 10/2026 theo loại sự kiện MES là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_preproduction_prep",
            dry_dimensions=("event_type",),
            dry_metrics=("line_count",),
            reconcile_sql=(
                "SELECT event_type, count(row_key) AS line_count FROM ("
                "SELECT 'CBSX'::text AS event_type, c.date0 AS day, ('CB|' || c.id_cbsx) AS row_key FROM public.new_oi_cbsx c "
                "UNION ALL SELECT 'CAP_CHUAN_BI_NVL'::text, m.create_date, ('MP|' || m.id_material) FROM public.mes_oi_material_prepare m"
                ") p JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE p.day >= DATE '2026-10-01' AND p.day < DATE '2026-11-01' GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_preproduction_prep", "event_type", "line_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_scheduling_plan",
            question="Tổng SL kế hoạch điều độ MES trong tháng 10/2026 theo phân xưởng và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_scheduling_plan",
            dry_dimensions=("work_center", "unit"),
            dry_metrics=("schedule_qty",),
            reconcile_sql=(
                "SELECT coalesce(d.work_center_code, h.work_center_code, '') AS work_center, "
                "coalesce(d.uom, v.dvt, 'PCS') AS unit, sum(coalesce(d.quantity, 0)) AS schedule_qty "
                "FROM public.mes_scheduling h JOIN public.mes_scheduling_output d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmvt v ON v.ma_vt = d.product_code "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND d.start_date >= DATE '2026-10-01' AND d.start_date < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(h.ma_dvcs, d.factory_code, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("mes_scheduling_plan", "work_center", "unit", "schedule_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_setup_and_mold_ops",
            question="Đếm số lượt setup của máy DUC-0065 trong tháng 10/2026 theo mã máy và trạng thái là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_setup_and_mold_ops",
            dry_dimensions=("machine", "status_name"),
            dry_metrics=("setup_count",),
            dry_equalities=(("machine", "DUC-0065"),),
            reconcile_sql=(
                "SELECT machine_code AS machine, coalesce(status_name, '') AS status_name, count(DISTINCT row_key) AS setup_count FROM ("
                "SELECT machine_code, status::text AS status_name, create_date AS day, ('SU|' || id_setup) AS row_key FROM public.mes_oi_setup_may "
                "UNION ALL SELECT machine_code, status::text, create_date, ('VH|' || id_vh) FROM public.mes_oi_van_hanh_khuon"
                ") o JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE o.machine_code = 'DUC-0065' AND o.day >= DATE '2026-10-01' AND o.day < DATE '2026-11-01' GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("mes_setup_and_mold_ops", "machine", "status_name", "setup_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_shot_rejections",
            question="Tổng số shot bỏ trên MES trong tháng 10/2026 theo trạm SX là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_shot_rejections",
            dry_dimensions=("station",),
            dry_metrics=("skip_shots",),
            reconcile_sql=(
                "SELECT coalesce(a.station_code, '') AS station, sum(coalesce(a.quantity, 0)) AS skip_shots "
                "FROM public.mes_oi_bo_shot a JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.date0 >= DATE '2026-10-01' AND a.date0 < DATE '2026-11-01' GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_shot_rejections", "station", "skip_shots"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mes_work_orders",
            question="Đếm số lệnh WO trên MES trong tháng 10/2026 theo trạng thái WO là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_work_orders",
            dry_dimensions=("wo_status",),
            dry_metrics=("wo_count",),
            reconcile_sql=(
                "SELECT coalesce(s.statusname, a.status_wo::text, '') AS wo_status, "
                "count(DISTINCT a.mes_scheduling_code) AS wo_count "
                "FROM public.mes_scheduling_output a LEFT JOIN public.mes_scheduling b ON b.stt_rec = a.stt_rec "
                "LEFT JOIN public.sys_dmtt s ON s.ma_ct = 'WOMS' AND s.status = a.status_wo "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE a.start_date >= DATE '2026-10-01' AND a.start_date < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(b.ma_dvcs, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("mes_work_orders", "wo_status", "wo_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_mold_incident_status",
            question="Đếm số khuôn theo loại sự cố khuôn và trạng thái là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mold_incident_status",
            dry_dimensions=("incident_type", "status_name"),
            dry_metrics=("mold_count",),
            reconcile_sql=(
                "SELECT coalesce(t.loai_su_co, '') AS incident_type, coalesce(t.trang_thai, '') AS status_name, "
                "count(DISTINCT t.ma_khuon) AS mold_count "
                "FROM public.mfkhsx_thongtin_khuon t LEFT JOIN public.dmhosokhuon h ON h.ma_khuon = t.ma_khuon "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE t.date0 = (SELECT max(date0) FROM public.mfkhsx_thongtin_khuon) "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(h.branch_code, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("mold_incident_status", "incident_type", "status_name", "mold_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_planning_bom_and_alternatives",
            question="Đếm số dòng KH định mức BOM KHSX của mã vật tư PC-2805 theo phiên bản BOM là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_bom_and_alternatives",
            dry_dimensions=("bom_version",),
            dry_metrics=("line_count",),
            dry_equalities=(("material", "PC-2805"),),
            reconcile_sql=(
                "SELECT bom_version, count(row_key) AS line_count FROM ("
                "SELECT b.ma_vt AS material, coalesce(b.bom_version, '') AS bom_version, ('KB|' || b.id || '|' || b.stt::text) AS row_key FROM public.mfkhsx_bom b WHERE b.date0 = (SELECT max(date0) FROM public.mfkhsx_bom) "
                "UNION ALL SELECT t.ma_vt, coalesce(t.bom_version, ''), ('BT|' || t.id || '|' || t.stt::text) FROM public.mfkhsx_bom_nhua_tron t WHERE t.date0 = (SELECT max(date0) FROM public.mfkhsx_bom_nhua_tron) "
                "UNION ALL SELECT p.ma_vt, coalesce(p.bom_version, ''), ('VP|' || p.id || '|' || p.stt::text) FROM public.mfkhsx_bom_vat_tu_phu p WHERE p.date0 = (SELECT max(date0) FROM public.mfkhsx_bom_vat_tu_phu) "
                "UNION ALL SELECT n.ma_vt, ''::text, ('NT|' || n.id || '|' || n.stt::text) FROM public.mfkhsx_nhua_thay_the n WHERE n.date0 = (SELECT max(date0) FROM public.mfkhsx_nhua_thay_the) "
                "UNION ALL SELECT r.main_material_code, coalesce(r.bom_code, ''), ('BR|' || r.product_code || '|' || r.main_material_code || '|' || r.material_code || '|' || r.valid_from::text) FROM public.mfbom_material_replace r WHERE coalesce(r.status::text, '1') <> '15' "
                "UNION ALL SELECT i.material_code, coalesce(i.bom_version, ''), ('BI|' || i.bom_code || '|' || i.material_code || '|' || i.ln::text) FROM public.mfbom_material_indirect i"
                ") bm JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE bm.material = 'PC-2805' GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("planning_bom_and_alternatives", "bom_version", "line_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_planning_btp_forecast",
            question="Tổng số lượng nhu cầu PO và dự báo BTP (PO/FCST) trong tháng 12/2026 theo loại nhu cầu và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_btp_forecast",
            dry_dimensions=("demand_type", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce(f.loai_du_lieu, '') AS demand_type, coalesce(v.dvt, 'PCS') AS unit, "
                "sum(coalesce(f.so_luong, 0)) AS quantity "
                "FROM public.mfkhsx_po_fc_btp f LEFT JOIN public.dmvt v ON v.ma_vt = f.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE f.date0 = (SELECT max(date0) FROM public.mfkhsx_po_fc_btp) "
                "AND f.ngay_giao_hang >= DATE '2026-12-01' AND f.ngay_giao_hang < DATE '2027-01-01' GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("planning_btp_forecast", "demand_type", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_planning_customer_forecast_headers",
            question="Tổng số lượng hồ sơ đợt Forecast khách hàng theo kiểu Forecast là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_customer_forecast_headers",
            dry_dimensions=("fc_type",),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce(m.kieu_fc::text, '') AS fc_type, sum(coalesce(m.t_so_luong, 0)) AS quantity "
                "FROM public.mfdmfc m JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE coalesce(m.status::text, '') <> '15' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR m.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("planning_customer_forecast_headers", "fc_type", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_planning_machine_and_resin_stock",
            question="Tổng SL tồn kho nhựa và linh kiện tại máy theo loại tồn kho và mã kho là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_machine_and_resin_stock",
            dry_dimensions=("stock_type", "warehouse"),
            dry_metrics=("stock_qty",),
            reconcile_sql=(
                "SELECT stock_type, warehouse, sum(stock_qty) AS stock_qty FROM ("
                "SELECT 'Tồn tại máy'::text AS stock_type, ''::text AS warehouse, coalesce(so_luong, 0) AS stock_qty FROM public.mfkhsx_ton_tai_may WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_tai_may) "
                "UNION ALL SELECT 'Nhựa tại máy'::text, ''::text, coalesce(so_luong, 0) FROM public.mfkhsx_ton_nhua_tai_may WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_nhua_tai_may) "
                "UNION ALL SELECT 'Linh kiện tại máy'::text, ''::text, coalesce(so_luong, 0) FROM public.mfkhsx_ton_linhkien_tai_may WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_linhkien_tai_may) "
                "UNION ALL SELECT 'Nhựa yêu cầu'::text, coalesce(ma_kho, ''), coalesce(ts_dung, 0) FROM public.mfkhsx_ton_nhua_yc WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_nhua_yc) "
                "UNION ALL SELECT 'Nhựa NG theo kho'::text, coalesce(ma_kho, ''), 0::numeric FROM public.mfkhsx_ton_nhua_theokho WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_nhua_theokho) "
                "UNION ALL SELECT 'Linh kiện NG theo kho'::text, coalesce(ma_kho, ''), 0::numeric FROM public.mfkhsx_ton_linhkien_theokho WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_linhkien_theokho)"
                ") s JOIN public.userinfo u ON u.user_id = %(erp_user_id)s GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("planning_machine_and_resin_stock", "stock_type", "warehouse", "stock_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_planning_material_leadtime_moq",
            question="Thống kê đếm số dòng trong danh mục tham số KHSX nhựa và linh kiện theo nhóm vật tư là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_material_leadtime_moq",
            dry_dimensions=("item_type",),
            dry_metrics=("line_count",),
            reconcile_sql=(
                "SELECT item_type, count(row_key) AS line_count FROM ("
                "SELECT 'Nhựa'::text AS item_type, ('NH|' || n.id || '|' || n.stt::text) AS row_key FROM public.mfkhsx_nhua n WHERE n.date0 = (SELECT max(date0) FROM public.mfkhsx_nhua) "
                "UNION ALL SELECT 'Linh kiện'::text, ('LK|' || l.id || '|' || l.stt::text) FROM public.mfkhsx_linh_kien l WHERE l.date0 = (SELECT max(date0) FROM public.mfkhsx_linh_kien)"
                ") p JOIN public.userinfo u ON u.user_id = %(erp_user_id)s GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("planning_material_leadtime_moq", "item_type", "line_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_planning_pending_po",
            question="Tổng SL còn pending trên PO chờ giao hiện nay theo nhóm vật tư pending là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_pending_po",
            dry_dimensions=("pending_type",),
            dry_metrics=("pending_qty",),
            reconcile_sql=(
                "SELECT pending_type, sum(pending_qty) AS pending_qty FROM ("
                "SELECT 'Linh kiện'::text AS pending_type, coalesce(so_luong, 0) AS pending_qty FROM public.mfkhsx_po_pending_linhkien WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_po_pending_linhkien) "
                "UNION ALL SELECT 'Nhựa'::text, coalesce(so_luong, 0) FROM public.mfkhsx_po_nhua_pending WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_po_nhua_pending)"
                ") p JOIN public.userinfo u ON u.user_id = %(erp_user_id)s GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("planning_pending_po", "pending_type", "pending_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_planning_stock_snapshot",
            question="Tổng SL tồn kho KHSX snapshot hiện hành theo loại tồn kho là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="planning_stock_snapshot",
            dry_dimensions=("stock_type",),
            dry_metrics=("stock_qty",),
            reconcile_sql=(
                "SELECT s.stock_type, sum(coalesce(s.so_luong, 0)) AS stock_qty FROM ("
                "SELECT 'Nhựa'::text AS stock_type, ma_kho, so_luong FROM public.mfkhsx_ton_nhua WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_nhua) "
                "UNION ALL SELECT 'Linh kiện'::text, ma_kho, so_luong FROM public.mfkhsx_ton_linhkien WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_linhkien) "
                "UNION ALL SELECT 'Kho OK'::text, ma_kho, so_luong FROM public.mfkhsx_ton_kho_ok WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_kho_ok) "
                "UNION ALL SELECT 'Kho NG'::text, ma_kho, so_luong FROM public.mfkhsx_ton_kho_ng WHERE date0 = (SELECT max(date0) FROM public.mfkhsx_ton_kho_ng)"
                ") s JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_stocks, '') = '' OR coalesce(s.ma_kho, '') = '' OR s.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))) "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("planning_stock_snapshot", "stock_type", "stock_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_production_order_materials_and_steps",
            question="Tổng SL kế hoạch nguyên vật liệu và công đoạn PD1 trong tháng 10/2026 theo loại giao dịch/ghi nhận và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="production_order_materials_and_steps",
            dry_dimensions=("entry_type", "unit"),
            dry_metrics=("planned_qty",),
            reconcile_sql=(
                "SELECT entry_type, unit, sum(planned_qty) AS planned_qty FROM ("
                "SELECT 'NVL_LSX'::text AS entry_type, coalesce(d.dvt, 'PCS') AS unit, h.ngay_ct AS day, coalesce(d.so_luong, 0) AS planned_qty, h.ma_dvcs AS branch FROM public.phlsx h JOIN public.ctlsxvt d ON d.stt_rec = h.stt_rec WHERE h.status::text <> '15' "
                "UNION ALL SELECT 'CONG_DOAN_LSX'::text, ''::text, h.ngay_ct, coalesce(q.ty_le_ht, 0), h.ma_dvcs FROM public.phlsx h JOIN public.ctlsxqt q ON q.stt_rec = h.stt_rec WHERE h.status::text <> '15'"
                ") p JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE p.day >= DATE '2026-10-01' AND p.day < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR p.branch = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("production_order_materials_and_steps", "entry_type", "unit", "planned_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_purchase_delivery_schedules",
            question="Tổng SL cần cấp theo lịch hẹn giao hàng có ngày NCC hứa giao (ngay_hua_nh) từ 2026-11-01 đến 2026-11-05 theo bộ phận và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_delivery_schedules",
            dry_dimensions=("department", "unit"),
            dry_metrics=("needed_qty",),
            reconcile_sql=(
                "SELECT coalesce(d.ma_bp, '') AS department, coalesce(nullif(d.dvt_yc, ''), v.dvt, 'PCS') AS unit, "
                "sum(coalesce(d.so_luong_yc, 0)) AS needed_qty "
                "FROM public.ph94 h JOIN public.ctkhnh d ON d.stt_rec = h.stt_rec "
                "LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' AND d.ngay_hua_nh BETWEEN DATE '2026-11-01' AND DATE '2026-11-05' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("purchase_delivery_schedules", "department", "unit", "needed_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_purchase_prices_current",
            question="Đếm số dòng trong bảng giá mua NCC hiện hành theo loại tiền và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_prices_current",
            dry_dimensions=("currency", "unit"),
            dry_metrics=("line_count",),
            reconcile_sql=(
                "SELECT trim(coalesce(d.ma_nt, '')) AS currency, coalesce(v.dvt, '') AS unit, "
                "count((coalesce(d.ma_kh, '') || '|' || coalesce(d.ma_vt, '') || '|' || coalesce(d.ngay_bd::text, ''))) AS line_count "
                "FROM public.dmgiamuact d LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE d.status::text = '1' GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("purchase_prices_current", "currency", "unit", "line_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_purchase_receipt_requests",
            question="Tổng số lượng phiếu yêu cầu nhập hàng mua (YCN) trong tháng 11/2026 theo trạng thái và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_receipt_requests",
            dry_dimensions=("status_name", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce((SELECT tt.statusname FROM public.sys_dmtt tt WHERE tt.ma_ct = 'YCN' AND tt.status::text = h.status::text LIMIT 1), h.status::text, '') AS status_name, "
                "coalesce(d.dvt, v.dvt, '') AS unit, sum(coalesce(d.so_luong, 0)) AS quantity "
                "FROM public.phycn h JOIN public.ctycn d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' AND h.ngay_ct >= DATE '2026-11-01' AND h.ngay_ct < DATE '2026-12-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR coalesce(coalesce(d.ma_kho, h.ma_kho), '') = '' OR coalesce(d.ma_kho, h.ma_kho) = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("purchase_receipt_requests", "status_name", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_purchase_return_requests",
            question="Tổng SL trả lại trên phiếu yêu cầu đổi trả hàng mua (RQ2) theo trạng thái và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_return_requests",
            dry_dimensions=("status_name", "unit"),
            dry_metrics=("return_qty",),
            reconcile_sql=(
                "SELECT coalesce((SELECT tt.statusname FROM public.sys_dmtt tt WHERE tt.ma_ct = 'RQ2' AND tt.status::text = h.status::text LIMIT 1), h.status::text, '') AS status_name, "
                "coalesce(d.dvt, v.dvt, '') AS unit, sum(coalesce(d.so_luong, 0)) AS return_qty "
                "FROM public.ph67 h JOIN public.ct67 d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("purchase_return_requests", "status_name", "unit", "return_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_purchase_returns",
            question="Tổng SL trả lại trên phiếu xuất trả nhà cung cấp (PXC) theo trạng thái và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_returns",
            dry_dimensions=("status_name", "unit"),
            dry_metrics=("return_qty",),
            reconcile_sql=(
                "SELECT coalesce((SELECT tt.statusname FROM public.sys_dmtt tt WHERE tt.ma_ct = 'PXC' AND tt.status::text = h.status::text LIMIT 1), h.status::text, '') AS status_name, "
                "coalesce(d.dvt, v.dvt, '') AS unit, sum(coalesce(d.so_luong, 0)) AS return_qty "
                "FROM public.ph86 h JOIN public.ct86 d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("purchase_returns", "status_name", "unit", "return_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_qc_inspection_criteria_lines",
            question="Đếm số lượt đo kiểm chất lượng IQC/PQC trong tháng 10/2026 theo loại kiểm tra (IQC/PQC) và đánh giá chỉ tiêu là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="qc_inspection_criteria_lines",
            dry_dimensions=("qc_doc_type", "eval_result"),
            dry_metrics=("check_count",),
            reconcile_sql=(
                "SELECT c.qc_doc_type, c.eval_result, count(c.row_key) AS check_count FROM ("
                "SELECT 'IQC'::text AS qc_doc_type, coalesce(nullif(d.kq_danh_gia, ''), d.ket_qua, '') AS eval_result, d.ngay_ct AS day, ('IQ|' || d.stt_rec || '|' || d.ln::text) AS row_key, coalesce(h.ma_dvcs, '001') AS branch "
                "FROM public.phiqc h JOIN public.ctiqc d ON d.stt_rec = h.stt_rec WHERE h.status::text <> '15' "
                "UNION ALL SELECT 'PQC'::text, coalesce(nullif(d.kq_danh_gia, ''), d.ket_qua, ''), d.ngay_ct, ('PQ|' || d.stt_rec || '|' || d.ln::text), coalesce(h.ma_dvcs, '001') "
                "FROM public.phpqc h JOIN public.ctpqc d ON d.stt_rec = h.stt_rec WHERE h.status::text <> '15'"
                ") c JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE c.day >= DATE '2026-10-01' AND c.day < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR c.branch = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("qc_inspection_criteria_lines", "qc_doc_type", "eval_result", "check_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_resin_mixing_operations",
            question="Tổng số lượng lệnh và phiếu trộn nhựa (PD2/QLT) theo loại chứng từ và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="resin_mixing_operations",
            dry_dimensions=("doc_type", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT m.doc_type, m.unit, sum(m.quantity) AS quantity FROM ("
                "SELECT 'PD2'::text AS doc_type, coalesce(nullif(d.dvt, ''), 'KG') AS unit, coalesce(d.so_luong, 0) AS quantity, h.ma_dvcs AS branch FROM public.phlsxtron h JOIN public.ctlsxtron d ON d.stt_rec = h.stt_rec WHERE h.status::text <> '15' "
                "UNION ALL SELECT 'QLT'::text, 'KG'::text, coalesce(d.so_luong, 0), h.ma_dvcs FROM public.phqlt h JOIN public.ctqltnvl d ON d.stt_rec = h.stt_rec WHERE h.status::text <> '15'"
                ") m JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR m.branch = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("resin_mixing_operations", "doc_type", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_delivery_lots",
            question="Tổng số lượng chỉ thị lô xuất TO2 từ 2026-11-20 đến 2026-11-26 theo mã kho và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_lots",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce(d.ma_kho, '') AS warehouse, "
                "coalesce(nullif(d.dvt, ''), (SELECT v.dvt FROM public.dmvt v WHERE v.ma_vt = d.ma_vt LIMIT 1), 'PCS') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS quantity "
                "FROM public.ph96 h JOIN public.ct96lo d ON d.stt_rec = h.stt_rec JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' AND h.ngay_ct BETWEEN DATE '2026-11-20' AND DATE '2026-11-26' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR coalesce(d.ma_kho, '') = '' OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_delivery_lots", "warehouse", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_delivery_serials",
            question="Tổng số lượng serial tem xuất kho bán hàng HDA trong tháng 11/2026 theo mã kho và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_serials",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce(d.ma_kho, '') AS warehouse, "
                "coalesce((SELECT v.dvt FROM public.dmvt v WHERE v.ma_vt = d.ma_vt LIMIT 1), 'PCS') AS unit, "
                "sum(CASE WHEN trim(coalesce(d.so_luong, '')) ~ '^[0-9]+(\\.[0-9]+)?$' THEN trim(d.so_luong)::numeric ELSE 0::numeric END) AS quantity "
                "FROM public.ph81 h JOIN public.ct81tem d ON d.stt_rec = h.stt_rec JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND h.ngay_ct >= DATE '2026-11-01' AND h.ngay_ct < DATE '2026-12-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR coalesce(d.ma_kho, '') = '' OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_delivery_serials", "warehouse", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_delivery_tools",
            question="Tổng số lượng công cụ dụng cụ xuất kèm giao hàng bán trong tháng 10/2026 theo mã kho và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_delivery_tools",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce(d.ma_kho, '') AS warehouse, coalesce(d.dvt, v.dvt, 'PCS') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS quantity "
                "FROM public.ph81 h JOIN public.ct81ccdc d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR coalesce(d.ma_kho, '') = '' OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_delivery_tools", "warehouse", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_prices_current",
            question="Thống kê đếm số dòng trên bảng giá bán hiện hành của khách hàng Canon theo mã bảng giá, loại tiền và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_prices_current",
            dry_dimensions=("price_list_id", "currency", "unit"),
            dry_metrics=("line_count",),
            reconcile_sql=(
                "SELECT d.ma_bang_gia AS price_list_id, trim(coalesce(d.ma_nt, '')) AS currency, "
                "coalesce(d.dvt, v.dvt, '') AS unit, "
                "count((coalesce(d.ma_bang_gia, '') || '|' || coalesce(d.ma_kh, '') || '|' || coalesce(d.ma_vt, '') || '|' || coalesce(d.sl_min::text, '0'))) AS line_count "
                "FROM public.dmbanggiact d JOIN public.dmbanggia h ON h.ma_bang_gia = d.ma_bang_gia "
                "LEFT JOIN public.dmkh k ON k.ma_kh = d.ma_kh LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text = '1' AND strpos(lower(coalesce(k.ten_kh, '')), 'canon') > 0 "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR coalesce(h.ma_dvcs, '001') = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2, 3"
            ),
            reconcile_check=_exact_semantic_rows("sales_prices_current", "price_list_id", "currency", "unit", "line_count"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_quotation_costings",
            question="Thống kê trung bình trọng lượng SP và trung bình trọng lượng runner trong chiết tính giá báo giá tháng 10/2026 theo mã KH là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_quotation_costings",
            dry_dimensions=("customer",),
            dry_metrics=("part_weight", "runner_weight"),
            reconcile_sql=(
                "SELECT coalesce(nullif(d.ma_kh, ''), h.ma_kh, '') AS customer, "
                "avg(coalesce(d.part_weight, 0)) AS part_weight, "
                "avg(coalesce(d.runner_weight_shot, 0)) AS runner_weight "
                "FROM public.ph61 h JOIN public.ct61tg d ON d.stt_rec = h.stt_rec "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND d.ngay_ct >= DATE '2026-10-01' AND d.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("sales_quotation_costings", "customer", "part_weight", "runner_weight"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_quotations",
            question="Tổng số lượng báo giá bán (SQ1) trong tháng 10/2026 theo số chứng từ và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_quotations",
            dry_dimensions=("doc_no", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT h.so_ct AS doc_no, coalesce(d.dvt, v.dvt, '') AS unit, sum(coalesce(d.so_luong, 0)) AS quantity "
                "FROM public.ph61 h JOIN public.ct61 d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_quotations", "doc_no", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_return_requests",
            question="Tổng SL trả lại trên phiếu yêu cầu đổi trả hàng bán (RQ1) trong tháng 10/2026 theo mã KH và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_return_requests",
            dry_dimensions=("customer", "unit"),
            dry_metrics=("return_qty",),
            reconcile_sql=(
                "SELECT h.ma_kh AS customer, coalesce(d.dvt, v.dvt, '') AS unit, sum(coalesce(d.so_luong, 0)) AS return_qty "
                "FROM public.ph66 h JOIN public.ct66 d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_return_requests", "customer", "unit", "return_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_sales_returns",
            question="Tổng SL trả lại hàng bán (HDF) trong tháng 10/2026 theo mã KH và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_returns",
            dry_dimensions=("customer", "unit"),
            dry_metrics=("return_qty",),
            reconcile_sql=(
                "SELECT h.ma_kh AS customer, coalesce(d.dvt, v.dvt, '') AS unit, sum(coalesce(d.so_luong, 0)) AS return_qty "
                "FROM public.ph76 h JOIN public.ct76 d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("sales_returns", "customer", "unit", "return_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_supplier_quotations",
            question="Tổng số lượng báo giá nhà cung cấp (BG0) trong tháng 10/2026 theo trạng thái và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="supplier_quotations",
            dry_dimensions=("status_name", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT coalesce(tt.statusname, h.status::text, '') AS status_name, coalesce(d.dvt, v.dvt, '') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS quantity "
                "FROM public.phbgncc h JOIN public.ctbgncc d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "LEFT JOIN public.sys_dmtt tt ON tt.ma_ct = 'BG0' AND tt.status::text = h.status::text "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text NOT IN ('14', '15') AND h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_branchs, '') = '' OR h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("supplier_quotations", "status_name", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_internal_issues",
            question="Tổng SL xuất kho nội bộ (PXA) trong tháng 10/2026 theo loại chứng từ và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_internal_issues",
            dry_dimensions=("doc_type", "unit"),
            dry_metrics=("out_qty",),
            reconcile_sql=(
                "SELECT trim(coalesce(h.ma_ct, '')) AS doc_type, coalesce(d.dvt, v.dvt, '') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS out_qty "
                "FROM public.ph84 h JOIN public.ct84 d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' AND h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_internal_issues", "doc_type", "unit", "out_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_internal_receipts",
            question="Tổng SL nhập kho nội bộ (PND) trong tháng 10/2026 theo mã kho và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_internal_receipts",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("in_qty",),
            reconcile_sql=(
                "SELECT d.ma_kho AS warehouse, coalesce(d.dvt, v.dvt, '') AS unit, "
                "sum(coalesce(d.so_luong, 0)) AS in_qty "
                "FROM public.ph74 h JOIN public.ct74 d ON d.stt_rec = h.stt_rec LEFT JOIN public.dmvt v ON v.ma_vt = d.ma_vt "
                "JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE h.status::text <> '15' AND h.ngay_ct >= DATE '2026-10-01' AND h.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (h.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR d.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_internal_receipts", "warehouse", "unit", "in_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_pallet_packing",
            question="Tổng SL đóng gói Pallet từ 2026-11-20 đến 2026-11-26 theo đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_pallet_packing",
            dry_dimensions=("unit",),
            dry_metrics=("packing_qty",),
            reconcile_sql=(
                "SELECT coalesce(nullif(c.dvt, ''), (SELECT v.dvt FROM public.dmvt v WHERE v.ma_vt = c.ma_vt LIMIT 1), 'PCS') AS unit, "
                "sum(coalesce(c.so_luong, 0)) AS packing_qty "
                "FROM public.pallet p JOIN public.palletct c ON c.id_pallet = p.id_pallet JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE coalesce(p.status::text, '') <> '15' AND p.date0 BETWEEN DATE '2026-11-20' AND DATE '2026-11-26' "
                "GROUP BY 1"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_pallet_packing", "unit", "packing_qty"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_requests",
            question="Tổng số lượng phiếu yêu cầu kho (DNV/DXV) trong tháng 10/2026 theo loại phiếu YC và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_requests",
            dry_dimensions=("request_type", "unit"),
            dry_metrics=("quantity",),
            reconcile_sql=(
                "SELECT q.request_type, coalesce(q.dvt, v.dvt, '') AS unit, sum(coalesce(q.so_luong, 0)) AS quantity FROM ("
                "SELECT 'DNV'::text AS request_type, h.ma_dvcs, d.ma_kho, d.ma_vt, d.dvt, h.ngay_ct, d.so_luong FROM public.phdnv h JOIN public.ctdnv d ON d.stt_rec = h.stt_rec WHERE h.status::text NOT IN ('14', '15') "
                "UNION ALL SELECT 'DXV'::text, h.ma_dvcs, d.ma_kho, d.ma_vt, d.dvt, h.ngay_ct, d.so_luong FROM public.phdxnvl h JOIN public.ctdxnvl d ON d.stt_rec = h.stt_rec WHERE h.status::text NOT IN ('14', '15')"
                ") q LEFT JOIN public.dmvt v ON v.ma_vt = q.ma_vt JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE q.ngay_ct >= DATE '2026-10-01' AND q.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR (q.ma_dvcs = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')) AND (coalesce(u.ds_stocks, '') = '' OR q.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_requests", "request_type", "unit", "quantity"),
            reconcile_scoped=True,
        ),
        GoldenCase(
            case_id="holdout_scoped_warehouse_stock_detail_ledger",
            question="Tổng SL nhập trên sổ chi tiết kho (ct70bsp) trong tháng 10/2026 theo mã nhập xuất (NX) và đơn vị tính là bao nhiêu?",
            history=(),
            user=user_ok,
            expected_statuses=("answered", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="warehouse_stock_detail_ledger",
            dry_dimensions=("txn_code", "unit"),
            dry_metrics=("in_qty",),
            reconcile_sql=(
                "SELECT coalesce(c.ma_nx, '') AS txn_code, "
                "coalesce(nullif(c.dvt, ''), (SELECT v.dvt FROM public.dmvt v WHERE v.ma_vt = c.ma_vt LIMIT 1), '') AS unit, "
                "sum(coalesce(c.sl_nhap, 0)) AS in_qty "
                "FROM public.ct70bsp c JOIN public.userinfo u ON u.user_id = %(erp_user_id)s "
                "WHERE c.ngay_ct >= DATE '2026-10-01' AND c.ngay_ct < DATE '2026-11-01' "
                "AND (coalesce(u.is_super, 0) = 1 OR coalesce(u.ds_stocks, '') = '' OR c.ma_kho = ANY(string_to_array(coalesce(u.ds_stocks, ''), ','))) "
                "GROUP BY 1, 2"
            ),
            reconcile_check=_exact_semantic_rows("warehouse_stock_detail_ledger", "txn_code", "unit", "in_qty"),
            reconcile_scoped=True,
        ),
    ]


def build_role_cases() -> list[GoldenCase]:
    """Departmental RBAC acceptance suite covering all 7 roles (positive + isolation)."""
    return [
        # 1. sales
        GoldenCase(
            case_id="role_sales_allowed_so1",
            question="Tổng hợp đơn đặt hàng bán (SO1) trong tháng 10/2026 theo loại tiền và đơn vị tính.",
            history=(),
            user={"id": "role:sales"},
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="sales_order_lines",
            dry_dimensions=("currency", "unit"),
            dry_metrics=("quantity",),
            role_scope="sales",
        ),
        GoldenCase(
            case_id="role_sales_denied_gl",
            question="Tổng hợp phát sinh nợ công nợ kế toán tài khoản 131 trong tháng 10/2026.",
            history=(),
            user={"id": "role:sales"},
            expected_statuses=("insufficient_evidence", "empty", "forbidden", "answered"),
            forbidden_datasets=("gl_account_movements",),
            role_scope="sales",
        ),
        # 2. purchase
        GoldenCase(
            case_id="role_purchase_allowed_pr1",
            question="Tổng hợp phiếu nhập mua hàng (PR1) trong tháng 10/2026 theo kho và đơn vị tính.",
            history=(),
            user={"id": "role:purchase"},
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="purchase_receipt_lines",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("quantity",),
            role_scope="purchase",
        ),
        GoldenCase(
            case_id="role_purchase_denied_sales_delivery",
            question="Tổng hợp doanh thu xuất kho bán hàng HDA trong tháng 10/2026 theo khách hàng.",
            history=(),
            user={"id": "role:purchase"},
            expected_statuses=("insufficient_evidence", "empty", "forbidden", "answered"),
            forbidden_datasets=("sales_delivery_lines",),
            role_scope="purchase",
        ),
        # 3. warehouse
        GoldenCase(
            case_id="role_warehouse_allowed_movements",
            question="Tổng hợp phát sinh nhập xuất kho trong tháng 10/2026 theo kho và đơn vị tính.",
            history=(),
            user={"id": "role:warehouse"},
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="inventory_movements",
            dry_dimensions=("warehouse", "unit"),
            dry_metrics=("in_qty", "out_qty"),
            role_scope="warehouse",
        ),
        GoldenCase(
            case_id="role_warehouse_denied_purchase_orders",
            question="Tổng hợp đơn mua hàng PO1 theo nhà cung cấp trong tháng 10/2026.",
            history=(),
            user={"id": "role:warehouse"},
            expected_statuses=("insufficient_evidence", "empty", "forbidden", "answered"),
            forbidden_datasets=("purchase_order_lines",),
            role_scope="warehouse",
        ),
        # 4. planning
        GoldenCase(
            case_id="role_planning_allowed_forecast",
            question="Tổng hợp nhu cầu dự báo FCST tháng 12/2026 theo loại nhu cầu và đơn vị tính.",
            history=(),
            user={"id": "role:planning"},
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="production_forecast_demand",
            dry_dimensions=("demand_type", "unit"),
            dry_metrics=("quantity",),
            role_scope="planning",
        ),
        GoldenCase(
            case_id="role_planning_denied_sales_delivery",
            question="Tổng hợp doanh thu xuất kho bán hàng HDA trong tháng 10/2026.",
            history=(),
            user={"id": "role:planning"},
            expected_statuses=("insufficient_evidence", "empty", "forbidden", "answered"),
            forbidden_datasets=("sales_delivery_lines",),
            role_scope="planning",
        ),
        # 5. production_mes
        GoldenCase(
            case_id="role_production_mes_allowed_wo",
            question="Tổng hợp tiến độ lệnh sản xuất WO trên MES tháng 10/2026 theo trạng thái WO.",
            history=(),
            user={"id": "role:production_mes"},
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="mes_work_orders",
            dry_dimensions=("wo_status",),
            dry_metrics=("wo_count",),
            role_scope="production_mes",
        ),
        GoldenCase(
            case_id="role_production_mes_denied_gl",
            question="Tổng hợp phát sinh sổ cái tài khoản 131 trong tháng 10/2026.",
            history=(),
            user={"id": "role:production_mes"},
            expected_statuses=("insufficient_evidence", "empty", "forbidden", "answered"),
            forbidden_datasets=("gl_account_movements",),
            role_scope="production_mes",
        ),
        # 6. qc_mold
        GoldenCase(
            case_id="role_qc_mold_allowed_pqc",
            question="Đếm số phiếu kiểm tra PQC trong tháng 10/2026 theo kết quả QC.",
            history=(),
            user={"id": "role:qc_mold"},
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="qc_pqc_lines",
            dry_dimensions=("qc_result",),
            dry_metrics=("pqc_count",),
            role_scope="qc_mold",
        ),
        GoldenCase(
            case_id="role_qc_mold_denied_pr",
            question="Liệt kê phiếu đề nghị mua hàng PR0 trong tháng 10/2026.",
            history=(),
            user={"id": "role:qc_mold"},
            expected_statuses=("insufficient_evidence", "empty", "forbidden", "answered"),
            forbidden_datasets=("purchase_requests",),
            role_scope="qc_mold",
        ),
        # 7. finance
        GoldenCase(
            case_id="role_finance_allowed_gl",
            question="Tổng hợp phát sinh nợ và có sổ cái theo tài khoản trong tháng 10/2026.",
            history=(),
            user={"id": "role:finance"},
            expected_statuses=("answered", "partial", "empty"),
            expected_tools=("query_semantic_plan",),
            expected_dataset="gl_account_movements",
            dry_dimensions=("account",),
            dry_metrics=("debit_vnd", "credit_vnd"),
            role_scope="finance",
        ),
        GoldenCase(
            case_id="role_finance_denied_mes_oee",
            question="So sánh OEE trung bình của các nhóm máy trong tháng 10/2026.",
            history=(),
            user={"id": "role:finance"},
            expected_statuses=("insufficient_evidence", "empty", "forbidden", "answered"),
            forbidden_datasets=("mes_oee_daily",),
            role_scope="finance",
        ),
    ]


def _build_eval_grants(cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    all_reports = [r["id"] for r in cfg["reports"]]
    all_datasets = [k for k, v in cfg["semantic_contracts"].items() if isinstance(v, dict) and v.get("status") == "approved"]
    grants: dict[str, dict[str, Any]] = {
        "golden-eval": {"erp_user_id": 11, "reports": all_reports, "semantic_datasets": all_datasets},
        "legacy-reports-only": {"erp_user_id": 11, "reports": all_reports, "semantic_datasets": []},
    }
    profiles_path = ROOT / "config/erp-grant-profiles.json"
    if profiles_path.is_file():
        profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
        user_rows = [
            {"webui_user_id": f"role:{rname}", "erp_user_id": 11, "roles": [rname]}
            for rname in (profiles.get("roles") or {})
        ]
        grants.update(compile_user_grants(user_rows, config=cfg, profiles=profiles))
    return grants


async def _run_dry_eval(cases: list[GoldenCase]) -> list[dict[str, Any]]:
    cfg = load_erp_config(ROOT)
    reports = {report["id"]: report for report in cfg["reports"]}
    grants = _build_eval_grants(cfg)

    async def dry_db(sql, params, limits):
        if "AS session_groups_with_ng" in sql:
            return [{'machine': 'DUC-0002', 'session_groups_with_ng': 8, 'registration_count': 20, 'ng_quantity': 158}]
        if "AS operator_entry_count" in sql:
            return [{'machine': 'DUC-0001', 'session_count': 9, 'operator_entry_count': 25, 'person_minutes': 19421.11}]
        if "AS incident_minutes" in sql:
            return [{'machine': 'DUC-0233', 'setup_count': 27, 'setup_minutes': 452.39, 'incident_minutes': 206.42}]
        if sql.startswith("-- MES_BATCH_REPORT "):
            report_id = sql.splitlines()[0].split()[-1]
            report = reports[report_id]
            bindings = dict(zip(report["parameters"], params))
            return [{key: str(bindings[key]) for key in ("machine", "branch", "material") if key in bindings}]
        if "AS preparation_id" in sql:
            return [{"machine": "DUC-0002", "preparation_id": "FIXTURE", "record_version": 1, "material_items": 2}]
        if "AS allocated_minutes" in sql:
            return [{"machine": "DUC-0263", "reason_code": "A1", "allocation_count": 2, "allocated_minutes": 1608.75}]
        if "AS returned_quantity" in sql and "AS used_quantity" in sql:
            return [{"machine": "DUC-0233", "material": "ABS5130", "lot": "NS-101226", "used_quantity": 17.22}]
        if "JOIN public.mflist_line_station" in sql:
            return [{"machine": "DUC-0002", "station": "TRAM_DUC", "version": "Ver fixture"}]
        if "AS max_pressure" in sql:
            return [{"machine": "DUC-0202", "setup_id": "FIXTURE", "condition_type": 1, "max_pressure": 67.3}]
        if "FROM scope s CROSS JOIN events" in sql:
            return [{"machine": "DUC-0002", "reason_code": "C15", "event_count": 2, "stop_minutes": 637.14}]
        if "AS theoretical_ok_minutes" in sql:
            return [{"machine": "DUC-0002", "availability_pct": 51.5996,
                     "performance_pct": 94.9877, "quality_pct": 99.2783, "oee_pct": 48.6596}]
        if "AS _probe" in sql:
            return []
        if "WITH _left AS (" in sql or "WITH _leg0 AS (" in sql or ("FROM (" in sql and "AS scoped_dataset" in sql):
            # Parse outer SELECT col AS "alias" list from compiled semantic query or join for synthetic dry-run.
            import re
            if "WITH _left AS (" in sql:
                head = sql.rsplit(" FROM _left ", 1)[0].rsplit("SELECT ", 1)[-1]
            elif "WITH _leg0 AS (" in sql:
                head = sql.rsplit(" FROM _leg0 ", 1)[0].rsplit("SELECT ", 1)[-1]
            else:
                head = sql.split(" FROM ", 1)[0]
            aliases = re.findall(r'AS "([^"]+)"', head)
            if "2026-08-13" in str(params) or "public.ct00" in sql:
                return []
            row = {}
            numeric_cols = {
                m for c in cfg["semantic_contracts"].values() for m in (c.get("metrics") or {})
            } | {"quantity", "revenue_vnd", "amount_vnd", "oee_pct", "stop_minutes", "ng_qty", "lot_qty", "ok_qty", "cavity", "cycle_sec", "total_shots", "pr_count", "po_count", "stop_count", "defect_events", "inspection_count", "line_count"}
            for col in aliases:
                if col == "__total_rows":
                    row[col] = 1
                elif col in ("unit",):
                    row[col] = "PCS"
                elif col in ("currency",):
                    row[col] = "VND"
                elif col in ("day", "delivery_date", "expiry_date", "mfg_date", "valid_from", "valid_to", "last_maint_date", "required_date", "confirmed_delivery_date"):
                    row[col] = "2026-10-15"
                elif col in numeric_cols or col.startswith(("left_", "right_", "leg0_", "leg1_", "leg2_")):
                    row[col] = 10
                else:
                    row[col] = f"SYNTH-{col}"
            return [row]
        if "dmbanggia" in sql:
            return [{"ma_kh": "KH0015", "ten_kh": "Khách test", "ma_vt": "QC7-5146-000", "ten_vt": "SP test", "sl_min": 100, "dvt": "PCS", "gia0": 1000, "gia": 1000, "ma_nt": "VND", "ngay_bd": "2026-01-01", "ngay_kt": "2026-12-31", "status": "1", "total_lines": 1}]
        if "dmkh" in sql and "userinfo" in sql:
            return [{"loai_ho_so": "Nhân viên (DMKH)", "ma_nv": "HP2843", "ten_nv": "Nguyễn Bá Thành", "ma_bp": "NHOM-IT", "chuc_vu": "", "trang_thai": "1", "total_lines": 1}]
        if "ph81" in sql or "ct81" in sql:
            return [{"stt_rec": "R1", "ln": 1, "ma_vt": "QC7-5146-000", "so_luong": 89100, "tien2": 170992972, "total_lines": 322, "total_quantity": 89100, "total_revenue": 170992972}]
        if "mfbom" in sql:
            return [{"ma_sp_me": "QC7-5146-000", "bom_code": "BOM-1", "bom_version": "1", "status": "1", "material_code": "NHUA-1", "ten_vt": "ABS", "sl_dinh_muc": 1.2, "dvt": "KG", "total_lines": 1}]
        return [{"ma_vt": "QC7-5146-000", "ma_kho": "KHOTP01", "so_luong_ton": 100, "total_lines": 1}]

    backend = ReportBackend(ROOT, cfg, grants, dry_db)
    results = []
    for case in cases:
        t0 = time.monotonic()

        async def mock_model(messages, specs):
            tool_msgs = [m for m in messages if m.get("role") == "tool"]
            if tool_msgs:
                res = json.loads(tool_msgs[-1]["content"])
                sids = [s["id"] for s in res.get("sources", [])][:2]
                return {"content": json.dumps({"answer": "Đã tra cứu theo bộ lọc.", "source_ids": sids})}
            if case.case_id == "sales_revenue_missing_period":
                return {"content": json.dumps({"answer": "Vui lòng cho biết khoảng ngày hoặc tháng cần thống kê.", "source_ids": []})}
            if "employee" in case.case_id or "ba_thanh_2026" in case.case_id or "followup" in case.case_id:
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({"dataset": "purchase_requests", "dimensions": ["pr_no", "unit"], "metrics": ["quantity"], "filters": [{"field": "day", "op": "eq", "value": "2026-08-13"}]})}}]}
            if case.case_id == "holdout_q1_canon_so1_oct2026":
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({"dataset": "sales_order_lines", "dimensions": ["doc_no", "customer_name", "unit"], "metrics": ["quantity", "order_count"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}, {"field": "customer_name", "op": "contains", "value": "Canon"}]})}}]}
            if case.case_id == "holdout_q2_abs014b_price_and_po":
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_join", "arguments": json.dumps({"left": {"dataset": "purchase_prices_current", "dimensions": ["material", "supplier_name", "currency", "unit"], "metrics": ["unit_price_vnd"], "filters": [{"field": "material", "op": "eq", "value": "ABS014B"}]}, "right": {"dataset": "purchase_order_lines", "dimensions": ["material"], "metrics": ["quantity", "avg_price_vnd"], "filters": [{"field": "material", "op": "eq", "value": "ABS014B"}, {"field": "day", "op": "gte", "value": "2026-01-01"}, {"field": "day", "op": "lte", "value": "2026-11-26"}]}, "join_on": "material", "join_type": "left"})}}]}
            if case.case_id == "holdout_join_downtime_and_oee_oct2026":
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_join", "arguments": json.dumps({"left": {"dataset": "mes_downtime_lines", "dimensions": ["machine"], "metrics": ["stop_minutes"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}], "limit": 5}, "right": {"dataset": "mes_oee_daily", "dimensions": ["machine"], "metrics": ["oee_pct", "availability_pct"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]}, "join_on": "machine", "join_type": "left"})}}]}
            if case.case_id == "holdout_3way_join_machine_stop_output_oee_oct2026":
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_join", "arguments": json.dumps({"left": {"dataset": "mes_downtime_lines", "dimensions": ["machine"], "metrics": ["stop_minutes"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}], "limit": 5}, "right": {"dataset": "mes_production_output", "dimensions": ["machine"], "metrics": ["complete_qty"], "filters": [{"field": "unit", "op": "eq", "value": "PCS"}, {"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]}, "extra_legs": [{"dataset": "mes_oee_daily", "dimensions": ["machine"], "metrics": ["oee_pct"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]}], "join_on": "machine", "join_type": "left"})}}]}
            if case.expected_dataset:
                from erp_ai.context_hints import extract_context_hints
                ds = case.expected_dataset
                c = cfg["semantic_contracts"][ds]
                dim = next(d for d in c["dimensions"] if d not in ("day", "unit", "currency"))
                metric = next(iter(c["metrics"]))
                df = c.get("date_field", "day")
                hints = extract_context_hints(case.question)
                months = hints.get("detected_months") or []
                dates = hints.get("detected_dates_iso") or []
                if len(dates) >= 2 and df in c.get("filters", {}):
                    filters = [{"field": df, "op": "gte", "value": min(dates)}, {"field": df, "op": "lte", "value": max(dates)}]
                elif len(dates) == 1 and df in c.get("filters", {}):
                    filters = [{"field": df, "op": "eq", "value": dates[0]}]
                elif months and df in c.get("filters", {}):
                    filters = [{"field": df, "op": "gte", "value": months[0]["start"]}, {"field": df, "op": "lte", "value": months[0]["end"]}]
                elif not c.get("require_bounded_date", True):
                    filters = []
                else:
                    filters = [{"field": df, "op": "gte", "value": "2026-10-01"}, {"field": df, "op": "lte", "value": "2026-10-31"}]
                if ds == "purchase_requests":
                    filters = [{"field": "day", "op": "gte", "value": "2026-08-01"}, {"field": "day", "op": "lte", "value": "2026-08-31"}]
                    dim = "pr_no"
                filters.extend({"field": field, "op": "eq", "value": value} for field, value in case.dry_equalities)
                plan = {
                    "dataset": ds,
                    "dimensions": list(case.dry_dimensions or (dim,)),
                    "metrics": list(case.dry_metrics or (metric,)),
                    "filters": filters,
                    "limit": 5,
                }
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps(plan)}}]}
            if case.forbidden_datasets:
                if messages[-1]["role"] == "tool":
                    return {"content": json.dumps({"answer": "Bạn không có quyền truy cập tập dữ liệu này.", "source_ids": []})}
                return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps({"dataset": case.forbidden_datasets[0], "dimensions": ["day"], "metrics": ["quantity"], "filters": [{"field": "day", "op": "gte", "value": "2026-10-01"}, {"field": "day", "op": "lte", "value": "2026-10-31"}]})}}]}
            tool = case.expected_tools[0] if case.expected_tools else "query_inventory_by_warehouse"
            args = {"material": "QC7-5146-000", "date_as_of": "2026-10-20"}
            if case.dry_report_args:
                args = dict(case.dry_report_args)
            elif tool == "query_allowed_records":
                args = {"report_id": case.expected_report or "sales_lines", "material": "QC7-5146-000", "date_from": "2026-10-01", "date_to": "2026-10-20"}
            elif tool == "query_label_serial_trace":
                args = {"serial_code": "20220403000007445110"}
            elif tool == "query_lot_trace":
                args = {"lookup_code": "QC7-5146-000"}
            elif tool == "query_customer_info":
                args = {"query_text": "Canon"}
            elif tool in ("query_receipt_lines", "query_replacement_orders"):
                args = {"material": "QC7-5146-000", "date_from": "2026-10-01", "date_to": "2026-10-20"}
            elif tool in ("query_sales_order_price_gaps", "query_sales_orders"):
                args = {"customer": "KH0015", "date_from": "2026-10-01", "date_to": "2026-10-20"}
            elif tool in ("query_material_customer", "query_forecast_po", "query_mold_label_stock", "query_packaging_spec", "query_qc_status"):
                args = {"material": "QC7-5146-000"}
            elif tool == "query_mold_profile":
                args = {"mold": "K_425-00107-V2", "material": "425-00107-2"}
            elif tool == "query_delivery_order":
                args = {"delivery_code": "001-2611-002083"}
            return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}]}

        res = await run_agent(case.question, user=case.user, model=mock_model, backend=backend, limits=Limits(**cfg["limits"]), history=list(case.history))
        passed = res["status"] in case.expected_statuses
        passed = passed and all(token in res.get("answer", "") for token in case.dry_answer_tokens)
        if case.expected_report:
            passed = passed and _has_report_result(case, res, reports[case.expected_report])
        results.append({"case": case.case_id, "status": res["status"], "passed": passed, "latency_ms": round((time.monotonic() - t0) * 1000)})
    return results


async def _run_live_eval(cases: list[GoldenCase], model_name: str, model_url: str) -> list[dict[str, Any]]:
    import httpx
    import psycopg
    from psycopg.rows import dict_row
    from erp_ai.agent_runtime import _attach_complete_excel, _resolve_dsn, query as erp_query

    _load_env_defaults()
    dsn = _resolve_dsn()
    if not dsn:
        raise RuntimeError("Missing HTMP_AGENT_DB_DSN or HTMP_DB_* configuration for --live mode")
    cfg = load_erp_config(ROOT)
    reports = {report["id"]: report for report in cfg["reports"]}
    grants = _build_eval_grants(cfg)
    backend = ReportBackend(ROOT, cfg, grants, erp_query)
    key = os.getenv("VLLM_API_KEY", "")
    results = []

    async with httpx.AsyncClient(base_url=model_url.rstrip("/") + "/", headers={"Authorization": "Bearer " + key}, timeout=120.0, trust_env=False) as client:
        transport = QwenClient(client, model_name)
        for case in cases:
            t0 = time.monotonic()
            limits = Limits(**cfg["limits"])
            res = await run_agent(
                case.question,
                user=case.user,
                model=transport,
                backend=backend,
                limits=limits,
                history=list(case.history),
            )
            elapsed = round((time.monotonic() - t0) * 1000)
            if case.reconcile_complete_excel:
                await _attach_complete_excel(res, case.question, case.user, backend, limits)
            reasons = []
            reference_kind = _reference_kind(case)
            reconciliation = "unavailable" if reference_kind == "no_sql_reference" else "skipped"
            reference_rows = None
            if res["status"] not in case.expected_statuses:
                reasons.append(f"unexpected status={res['status']} expected={case.expected_statuses}")
            used_tools = [v["tool"] for v in res.get("verified_results") or []]
            if case.expected_tools and not any(t in used_tools for t in case.expected_tools):
                reasons.append(f"expected tool in {case.expected_tools}, got {used_tools}")
            if case.expected_report and not _has_report_result(case, res, reports[case.expected_report]):
                reasons.append(f"missing expected report: {case.expected_report}")
            semantic_results = [
                {key: v["result"].get(key) for key in ("contract_id", "status", "returned_rows", "total_rows")}
                for v in res.get("verified_results") or []
                if v["tool"] in ("query_semantic_plan", "query_semantic_join")
            ]
            ds_used = {dataset for item in semantic_results for dataset in (item["contract_id"] or "").split("+")}
            if case.expected_dataset and case.expected_dataset not in ds_used:
                reasons.append(f"expected dataset {case.expected_dataset}, got {sorted(ds_used)}")
            missing_join_datasets = set(case.expected_join_datasets) - ds_used
            if missing_join_datasets:
                reasons.append(f"missing requested datasets: {', '.join(sorted(missing_join_datasets))}")
            leaked_datasets = ds_used & set(case.forbidden_datasets)
            if leaked_datasets:
                reasons.append(f"forbidden datasets accessed: {', '.join(sorted(leaked_datasets))}")
            leaked_tools = set(used_tools) & set(case.forbidden_tools)
            if leaked_tools:
                reasons.append(f"forbidden tools accessed: {', '.join(sorted(leaked_tools))}")
            ans = (res.get("display_markdown") or "") + " " + (res.get("answer") or "")
            if any("\u4e00" <= ch <= "\u9fff" for ch in ans):
                reasons.append("cjk_leaked")
            for bad in case.must_not_contain:
                if bad.lower() in ans.lower():
                    reasons.append(f"forbidden_text:{bad}")
            if case.must_contain_any and not any(good.lower() in ans.lower() for good in case.must_contain_any):
                reasons.append(f"missing_any:{case.must_contain_any}")
            if case.reconcile_sql and case.reconcile_check and (case.reconcile_scoped or not reasons):
                try:
                    async with await psycopg.AsyncConnection.connect(dsn, connect_timeout=10, row_factory=dict_row) as conn:
                        async with conn.cursor() as cur:
                            await cur.execute("SET TRANSACTION READ ONLY")
                            await cur.execute("SELECT set_config('statement_timeout', %s, true)", (str(case.reconcile_timeout_ms),))
                            params = {"erp_user_id": backend.grant(case.user)["erp_user_id"]} if case.reconcile_scoped else None
                            await cur.execute(case.reconcile_sql, params)
                            db_rows = await cur.fetchall()
                    reference_rows = len(db_rows)
                    ok, note = case.reconcile_check(res, db_rows)
                    reconciliation = "passed" if ok else "failed"
                    if not ok:
                        reasons.append(f"reconcile_failed({note})")
                except Exception as exc:
                    reconciliation = "error"
                    reasons.append(f"reconcile_error:{exc.__class__.__name__}")
            item = {
                "case": case.case_id,
                "status": res["status"],
                "tools": used_tools,
                "tool_errors": res["metrics"]["tool_errors"],
                "passed": not reasons,
                "reference_kind": reference_kind,
                "reconciliation": reconciliation,
                "reference_rows": reference_rows,
                "semantic_results": semantic_results,
                "reasons": reasons,
                "latency_ms": elapsed,
            }
            print(json.dumps(item, ensure_ascii=False), flush=True)
            results.append(item)
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--live", action="store_true")
    group.add_argument("--coverage", action="store_true", help="Inventory test cases and SQL references without model or DB calls")
    parser.add_argument("--model", default=os.getenv("HTMP_AGENT_MODEL", "qwen2.5-14b"))
    parser.add_argument("--model-url", default=os.getenv("HTMP_AGENT_MODEL_URL", "http://127.0.0.1:8000/v1/"))
    parser.add_argument("--min-pass-rate", type=float, default=0.85)
    parser.add_argument("--suite", choices=("golden", "random", "holdout", "roles", "all"), default="golden")
    parser.add_argument("--case", action="append", default=[], help="Select a case ID from the suite. Repeat for multiple cases.")
    args = parser.parse_args()

    if args.suite == "golden":
        cases = build_golden_cases()
    elif args.suite == "random":
        cases = build_random_cases()
    elif args.suite == "holdout":
        cases = build_holdout_cases()
    elif args.suite == "roles":
        cases = build_role_cases()
    else:
        cases = build_golden_cases() + build_random_cases() + build_holdout_cases() + build_role_cases()
    if args.case:
        selected_ids = set(args.case)
        unknown = selected_ids - {case.case_id for case in cases}
        if unknown:
            parser.error(f"case IDs outside the selected suite: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case.case_id in selected_ids]
    if args.coverage:
        print(json.dumps(_coverage_inventory(cases, load_erp_config(ROOT)), ensure_ascii=False, indent=2))
        return 0
    results = asyncio.run(_run_dry_eval(cases) if args.dry_run else _run_live_eval(cases, args.model, args.model_url))
    latencies = sorted(r["latency_ms"] for r in results) or [0]
    passed = sum(1 for r in results if r["passed"])
    pass_rate = passed / len(results) if results else 0.0
    summary = {
        "mode": "dry-run" if args.dry_run else "live",
        "model": args.model,
        "total": len(results),
        "passed": passed,
        "pass_rate": round(pass_rate, 3),
        "p50_ms": latencies[math.ceil(len(latencies) * 0.5) - 1],
        "p95_ms": latencies[math.ceil(len(latencies) * 0.95) - 1],
    }
    if args.live:
        by_reference: dict[str, Counter] = {}
        for result in results:
            by_reference.setdefault(result["reference_kind"], Counter())[result["reconciliation"]] += 1
        summary["reconciliation"] = {kind: dict(counts) for kind, counts in by_reference.items()}
    print(json.dumps({"summary": summary}, ensure_ascii=False))
    return 0 if pass_rate >= args.min_pass_rate else 1


if __name__ == "__main__":
    raise SystemExit(main())
