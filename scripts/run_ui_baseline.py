#!/usr/bin/env python3
"""Run the 36-case UI Baseline Suite v1 against the live ERP backend runtime.

Executes single-turn and multi-turn conversations through `erp_ai.agent_runtime.answer`
(exercising vLLM, Qdrant BGE-M3, read-only PostgreSQL, and Redis session state),
and writes an anonymized JSON benchmark report for fair model A/B comparison.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
import uuid
from pathlib import Path
import sys

ROOT = Path(os.environ.get("HTMP_AGENT_ROOT", Path(__file__).resolve().parents[1]))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from erp_ai.agent_runtime import answer, _SESSION_STORE  # noqa: E402
from erp_ai.semantic_model import load_erp_config  # noqa: E402


def _extract_used_sources(res: dict) -> list[str]:
    found: list[str] = []
    for item in res.get("verified_results") or []:
        r = item.get("result") or {}
        for k in ("contract_id", "report_id", "dataset"):
            v = r.get(k)
            if v:
                for part in str(v).split("+"):
                    part = part.strip()
                    if part and part not in found:
                        found.append(part)
        tool = str(item.get("tool") or "")
        if tool.startswith("query_") and tool not in ("query_semantic_plan", "query_semantic_join", "query_allowed_records"):
            rep = tool[len("query_"):]
            if rep not in found:
                found.append(rep)
        args = item.get("arguments") or {}
        if isinstance(args, dict):
            for leg in (args.get("legs") or []):
                ds = leg.get("dataset") if isinstance(leg, dict) else None
                if ds and ds not in found:
                    found.append(str(ds))
            for k in ("dataset", "left_dataset", "right_dataset"):
                v = args.get(k)
                if v and v not in found:
                    found.append(str(v))
    for blk in res.get("blocks") or []:
        for sid in blk.get("source_ids") or []:
            if sid and sid not in found:
                pass
    return found


def _build_eval_grants(root: Path, erp_user_id: int) -> dict:
    cfg = load_erp_config(root)
    all_reports = [r["id"] for r in cfg.get("reports", [])]
    all_datasets = [
        k for k, v in cfg.get("semantic_contracts", {}).items()
        if isinstance(v, dict) and v.get("status") == "approved"
    ]
    profiles = json.loads((root / "config" / "erp-grant-profiles.json").read_text(encoding="utf-8"))
    sales_prof = (profiles.get("profiles") or {}).get("sales") or {}
    return {
        "baseline-admin": {
            "erp_user_id": erp_user_id,
            "reports": all_reports,
            "semantic_datasets": all_datasets,
        },
        "baseline-sales": {
            "erp_user_id": erp_user_id,
            "reports": list(sales_prof.get("reports") or []),
            "semantic_datasets": list(sales_prof.get("semantic_datasets") or []),
        },
    }


async def _run_suite(suite_path: Path, model_url: str, model_name: str, erp_user_id: int, case_filter: set[str] | None) -> dict:
    suite = json.loads(suite_path.read_text(encoding="utf-8"))
    grants = _build_eval_grants(ROOT, erp_user_id)
    os.environ["HTMP_AGENT_GRANTS"] = json.dumps(grants, ensure_ascii=False)
    os.environ["HTMP_AGENT_MODEL_URL"] = model_url
    os.environ["HTMP_AGENT_MODEL"] = model_name

    results = []
    latencies_ms = []
    single_turn_latencies_ms = []

    for case in suite["cases"]:
        cid = case["case_id"]
        if case_filter and cid not in case_filter:
            continue
        is_restricted = case.get("role_scope") == "sales_restricted"
        user = (
            {"id": "baseline-sales", "email": "baseline-sales@htmp.local", "role": "user"}
            if is_restricted
            else {"id": "baseline-admin", "email": "baseline-admin@htmp.local", "role": "admin"}
        )
        chat_id = f"ui-baseline-{cid}-{uuid.uuid4().hex[:8]}"
        history: list[dict] = []
        turn_records = []
        case_ok = True
        first_error = ""

        turns = case["turns"]
        expected_statuses = case["expected_status"]
        expected_sources = set(case.get("expected_sources") or [])
        all_used_sources: set[str] = set()

        for ti, q in enumerate(turns):
            t0 = time.monotonic()
            res = await answer(q, user=user, history=list(history), chat_id=chat_id)
            dt_ms = int((time.monotonic() - t0) * 1000)
            latencies_ms.append(dt_ms)
            if len(turns) == 1:
                single_turn_latencies_ms.append(dt_ms)

            status = str(res.get("status") or "")
            used = _extract_used_sources(res)
            all_used_sources.update(used)
            ans_text = str(res.get("answer") or "")
            blocks = res.get("blocks") or []
            tables = [b for b in blocks if b.get("type") == "table"]

            # Status check: for multi-turn, expected_status[ti]; for single-turn, any in expected_statuses
            if len(turns) > 1 and ti < len(expected_statuses):
                exp_ok = status == expected_statuses[ti]
            else:
                exp_ok = status in expected_statuses

            if not exp_ok and case_ok:
                case_ok = False
                first_error = f"turn{ti+1}_status={status}_expected={expected_statuses}"

            # Check no intermediate employee_master table leaked on PR cases
            if "no_intermediate_employee_table" in (case.get("ui_checks") or []):
                if any("nhân viên và tài khoản" in str(t.get("title") or "").lower() for t in tables):
                    case_ok = False
                    first_error = first_error or "employee_lookup_table_leaked"

            turn_records.append({
                "turn": ti + 1,
                "status": status,
                "latency_ms": dt_ms,
                "used_sources": used,
                "table_count": len(tables),
                "table_rows": [len(t.get("rows") or []) for t in tables],
                "rounds": (res.get("metrics") or {}).get("rounds"),
                "tool_errors": (res.get("metrics") or {}).get("tool_errors"),
                "answer_preview": ans_text[:220],
            })
            history.append({"role": "user", "content": q})
            history.append({"role": "assistant", "content": ans_text})

        # Source check (at least one expected source used when expected_sources non-empty and not forbidden/insufficient)
        if expected_sources and case_ok:
            if not (all_used_sources & expected_sources):
                case_ok = False
                first_error = f"sources_mismatch:used={sorted(all_used_sources)}_expected_any={sorted(expected_sources)}"

        rec = {
            "case_id": cid,
            "group": case["group"],
            "role_scope": case["role_scope"],
            "passed": case_ok,
            "first_error": first_error,
            "used_sources": sorted(all_used_sources),
            "turns": turn_records,
        }
        results.append(rec)
        print(
            f"[{'PASS' if case_ok else 'FAIL'}] {cid:10s} ({case['group']:12s}) "
            f"statuses={[t['status'] for t in turn_records]} "
            f"ms={[t['latency_ms'] for t in turn_records]} "
            f"sources={sorted(all_used_sources)}"
            + (f" ERR={first_error}" if first_error else ""),
            flush=True,
        )

    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    lat_sorted = sorted(latencies_ms)
    s_sorted = sorted(single_turn_latencies_ms)

    def pct(arr, p):
        if not arr:
            return 0
        idx = min(len(arr) - 1, max(0, int(round((p / 100.0) * (len(arr) - 1)))))
        return arr[idx]

    summary = {
        "suite_version": suite.get("suite_version"),
        "model": model_name,
        "session_store_backend": _SESSION_STORE.backend_name,
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "all_turns_p50_ms": pct(lat_sorted, 50),
        "all_turns_p95_ms": pct(lat_sorted, 95),
        "single_turn_p50_ms": pct(s_sorted, 50),
        "single_turn_p95_ms": pct(s_sorted, 95),
        "by_group": {},
    }
    for r in results:
        g = summary["by_group"].setdefault(r["group"], {"total": 0, "passed": 0})
        g["total"] += 1
        if r["passed"]:
            g["passed"] += 1

    return {"summary": summary, "results": results}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", default=str(ROOT / "docs/evidence/UI-BASELINE-V1/suite-v1-36.json"))
    parser.add_argument("--model-url", default="http://vllm:8000/v1/")
    parser.add_argument("--model", default="qwen4-35b-a3b")
    parser.add_argument("--erp-user-id", type=int, default=78)
    parser.add_argument("--out", default="")
    parser.add_argument("--case", action="append", default=[])
    args = parser.parse_args()

    cfilter = set(args.case) if args.case else None
    report = asyncio.run(_run_suite(Path(args.suite), args.model_url, args.model, args.erp_user_id, cfilter))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nSUMMARY:", json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
