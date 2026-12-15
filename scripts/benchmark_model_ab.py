#!/usr/bin/env python3
"""Compare two UI Baseline Suite v1 benchmark JSON reports (e.g. Qwen2.5-14B vs Qwen4-35B-A3B).

Usage:
  python3 scripts/benchmark_model_ab.py \
      --baseline docs/evidence/UI-BASELINE-V1/baseline-qwen25-14b-20261215.json \
      --candidate docs/evidence/UI-BASELINE-V1/baseline-qwen4-35b-YYYYMMDD.json \
      --out docs/evidence/UI-BASELINE-V1/ab-comparison.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def _render_markdown(base: dict, cand: dict) -> str:
    bs = base["summary"]
    cs = cand["summary"]
    bmap = {r["case_id"]: r for r in base["results"]}
    cmap = {r["case_id"]: r for r in cand["results"]}
    shared_ids = [cid for cid in bmap if cid in cmap]

    improved = [cid for cid in shared_ids if not bmap[cid]["passed"] and cmap[cid]["passed"]]
    regressed = [cid for cid in shared_ids if bmap[cid]["passed"] and not cmap[cid]["passed"]]

    lines = [
        f"# So sánh A/B Baseline UI ({bs.get('suite_version')})",
        "",
        f"- **Baseline:** `{bs.get('model')}` (session store: `{bs.get('session_store_backend')}`)",
        f"- **Candidate:** `{cs.get('model')}` (session store: `{cs.get('session_store_backend')}`)",
        "",
        "## 1. Tổng hợp chỉ số",
        "",
        "| Chỉ số | Baseline | Candidate | Chênh lệch |",
        "| --- | ---: | ---: | ---: |",
        f"| Tỷ lệ đạt | {bs['passed']}/{bs['total']} ({bs['pass_rate']*100:.1f}%) | {cs['passed']}/{cs['total']} ({cs['pass_rate']*100:.1f}%) | {(cs['pass_rate']-bs['pass_rate'])*100:+.1f}% |",
        f"| Độ trễ p50 (tất cả lượt) | {bs['all_turns_p50_ms']/1000:.2f} s | {cs['all_turns_p50_ms']/1000:.2f} s | {(cs['all_turns_p50_ms']-bs['all_turns_p50_ms'])/1000:+.2f} s |",
        f"| Độ trễ p95 (tất cả lượt) | {bs['all_turns_p95_ms']/1000:.2f} s | {cs['all_turns_p95_ms']/1000:.2f} s | {(cs['all_turns_p95_ms']-bs['all_turns_p95_ms'])/1000:+.2f} s |",
        f"| Độ trễ p50 (câu đơn) | {bs['single_turn_p50_ms']/1000:.2f} s | {cs['single_turn_p50_ms']/1000:.2f} s | {(cs['single_turn_p50_ms']-bs['single_turn_p50_ms'])/1000:+.2f} s |",
        f"| Độ trễ p95 (câu đơn) | {bs['single_turn_p95_ms']/1000:.2f} s | {cs['single_turn_p95_ms']/1000:.2f} s | {(cs['single_turn_p95_ms']-bs['single_turn_p95_ms'])/1000:+.2f} s |",
        "",
        "## 2. Theo nhóm nghiệp vụ",
        "",
        "| Nhóm | Baseline | Candidate |",
        "| --- | ---: | ---: |",
    ]
    groups = sorted(set(bs.get("by_group", {}).keys()) | set(cs.get("by_group", {}).keys()))
    for g in groups:
        bg = bs.get("by_group", {}).get(g, {"passed": 0, "total": 0})
        cg = cs.get("by_group", {}).get(g, {"passed": 0, "total": 0})
        lines.append(f"| `{g}` | {bg['passed']}/{bg['total']} | {cg['passed']}/{cg['total']} |")

    lines.extend([
        "",
        "## 3. Biến động từng ca",
        f"- **Cải thiện ({len(improved)}):** {', '.join(improved) if improved else 'không có'}",
        f"- **Thoái lui ({len(regressed)}):** {', '.join(regressed) if regressed else 'không có'}",
    ])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    cand = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    md = _render_markdown(base, cand)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
