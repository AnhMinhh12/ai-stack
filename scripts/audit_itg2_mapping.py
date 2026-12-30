"""Build an offline screen index. No DB access, grants or automatic routing."""
import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMON = {"userinfo", "dmvt", "dmkh", "dmkho", "dmdvcs"}


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def index(itg):
    evidence = itg / "docs/evidence"
    state = read(evidence / "20261226/audit_state_200.json")
    pages = {}
    for line in (itg / "BUSINESS_MAPPING.md").read_text().splitlines():
        if line.startswith(("| ERP |", "| MES |")):
            app, _, route, original, kind, _, _, fn, tables = map(str.strip, line.strip("|").split("|"))
            key = app, route
            if key in pages:
                raise ValueError(key)
            pages[key] = original, kind, fn, set(tables.split(", "))
    captures = set()
    for part in ("PART1", "PART2", "REPORTS_MES", "REPORTS_ERP"):
        for page in read(evidence / f"20261225/1002_HTTP_{part}.json")["screens"]:
            if page.get("calls") and not page.get("error"):
                captures.add((page["app"], page["route"]))
    facts = read(ROOT / "config/erp-semantic-model.json")["facts"]
    sources = {k: set(re.findall(r"public\.(\w+)", str(v))) for k, v in facts.items()}
    refs = {}
    for report in read(ROOT / "config/erp-agent.json")["reports"]:
        name = report["id"]
        sources[name] = {t.split(".")[-1] for t in report["tables"]}
        ref = read(ROOT / report["manifest"]).get("reference_screen")
        if ref:
            refs[name] = ref.casefold()
    for item in state["screens"]:
        key = item["app"], item["route"]
        original, kind, fn, tables = pages.pop(key)
        if kind != item["kind"]:
            raise ValueError(key)
        ids = {r.split("/")[-1].casefold() for r in (key[1], original, item.get("source_route_1002") or "")}
        matches = [k for k, ref in refs.items() if ref in ids]
        shared = {k: sorted(tables & v - COMMON) for k, v in sources.items() if tables & v - COMMON}
        yield dict(app=key[0], route=key[1], name=item["name"], kind=kind,
                   audit_itg2=item["status_itg2"], http_capture=key in captures,
                   source_candidate=fn, tables=", ".join(sorted(tables)),
                   reference_screen=", ".join(matches),
                   table_candidates=" | ".join(f"{k} ({', '.join(v)})" for k, v in shared.items()),
                   match="reference" if matches else "table_only" if shared else "unmapped")
    if pages:
        raise ValueError(list(pages))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("itg2", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = list(index(args.itg2))
    with args.output.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(Counter(r["match"] for r in rows), Counter(r["http_capture"] for r in rows))
