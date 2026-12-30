"""Print read-only SQL comparing both registration reports to Golden on an isolated snapshot."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.eval_erp_golden import build_holdout_cases


def checks():
    yield "BEGIN READ ONLY; SET LOCAL statement_timeout='30s';"
    for case in build_holdout_cases():
        if case.case_id not in {"holdout_mes_ng_session_detail_period", "holdout_mes_ng_by_session_period"}:
            continue
        params = dict(case.dry_report_args)
        raw = (ROOT / "sql/erp-reports" / ("agent-" + case.expected_report.replace("_", "-") + ".sql")).read_text()
        for branch in ("001", "NO_ACCESS"):
            # Anonymous fixture in the test query only. No user records or credentials are read.
            fixture = f"(SELECT -1 AS user_id, 0 AS is_super, '{branch}'::text AS ds_branchs)"
            actual = raw.replace("public.userinfo", fixture) % (
                "'"+params["date_from"]+"'", "'"+params["date_to"]+"'", -1, "'"+params["machine"]+"'", 1000)
            reference = case.reconcile_sql.replace("public.userinfo", fixture) % {"erp_user_id": -1}
            yield rf"""WITH actual AS ({actual}), expected AS ({reference}),
            delta AS ((TABLE actual EXCEPT ALL TABLE expected) UNION ALL
                      (TABLE expected EXCEPT ALL TABLE actual))
            SELECT '{case.case_id}' AS test, '{branch}' AS fixture,
                   count(*) AS rows, coalesce(sum(ng_quantity)::text, 'NULL') AS registered,
                   (SELECT count(*) FROM delta) AS differences,
                   (count(*) {'>' if branch == '001' else '='} 0 AND NOT EXISTS
                        (SELECT FROM delta)) AS passed FROM actual
            \gset
            \echo :test :fixture rows=:rows registered=:registered differences=:differences passed=:passed
            \if :passed
            \else
              DO $$ BEGIN RAISE EXCEPTION 'Registration report comparison failed'; END $$;
            \endif"""
    yield "ROLLBACK;"


if __name__ == "__main__":
    print(*checks(), sep="\n")
