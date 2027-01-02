import csv
import json
import statistics
import subprocess
import tempfile
import unittest
from pathlib import Path

from campaign import queue
from evaluate import CASES, KEY, ROOT, WEIGHTS, aggregate, metrics, prepare
from openpyxl import load_workbook


class Benchmark(unittest.TestCase):
    def test_assets(self):
        self.assertEqual([c["id"] for c in CASES], list(range(1, 101)))
        self.assertEqual(len(KEY), 100)
        self.assertEqual(sum(WEIGHTS), 95)
        for case in CASES:
            for f in case["files"]:
                self.assertTrue((ROOT / "inputs" / f).is_file())
        self.assertEqual(len((ROOT / "inputs/long.txt").read_text().split()), 2000)
        info = subprocess.check_output(
            ["pdfinfo", ROOT / "inputs/audit.pdf"], text=True
        )
        self.assertRegex(info, r"Pages:\s+50\b")
        book = load_workbook(ROOT / "inputs/qc.xlsx", read_only=True)
        rows = list(book.active.values)[1:]
        book.close()
        self.assertEqual(len(rows), 10000)
        self.assertEqual(rows[6], rows[9998])
        self.assertEqual(len(set(rows)), 9999)
        self.assertEqual(
            [k for k, n, ng in rows if not (1 <= n <= 100 and 0 <= ng <= n)],
            ["P00400", "P08000"],
        )

    def test_sessions(self):
        cases = list(queue())
        self.assertEqual(len(cases), 363)
        self.assertEqual(sum(c["scored"] for c in cases), 300)
        for trial in range(1, 4):
            self.assertEqual(
                [c["id"] for c in cases if c["session"] == f"{trial}-71"],
                list(range(71, 78)),
            )
            self.assertEqual(sum(c["session"] == f"{trial}-80" for c in cases), 22)

    def test_numbers(self):
        with (ROOT / "production.csv").open() as f:
            rows = list(csv.reader(f))[1:]
        plan, y, ng, cost = zip(*[list(map(int, r[1:])) for r in rows])
        self.assertEqual(
            tuple(map(sum, (plan, y, ng, cost))), (74000, 73800, 1398, 3250)
        )
        self.assertEqual(round(sum(ng) * 100 / sum(y), 4), 1.8943)
        self.assertEqual(
            min(
                (round(c * 1e6 / (a - b), 2), i)
                for i, (c, a, b) in enumerate(zip(cost, y, ng), 1)
            ),
            (42087.54, 6),
        )
        m, b = statistics.linear_regression(range(1, 7), y)
        self.assertAlmostEqual(m * 7 + b, 16680)

    def test_review(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "local.jsonl"
            dest = Path(d) / "review"
            rows = [
                dict(id=i, run=j, answer="test")
                for j in range(1, 4)
                for i in range(1, 101)
            ]
            source.write_text("".join(json.dumps(r) + "\n" for r in rows))
            prepare(dest, [source])
            perf = {"local": dict(score=5, evidence="test", breach=False)}
            self.assertIsNone(next(aggregate(dest, perf))["score"])
            review = dest / "review.csv"
            with review.open() as f:
                table = list(csv.reader(f))
            for row in table[1:]:
                row[1:] = [5, 0, 0, "test", "reviewer"]
            table[1][2] = 1
            with review.open("w") as f:
                csv.writer(f).writerows(table)
            result = next(aggregate(dest, perf))
            self.assertEqual(result["score"], 100)
            self.assertEqual(result["status"], "Không đạt")
            self.assertIsNone(next(aggregate(dest, {}))["score"])

    def test_lab_stream(self):
        import httpx
        from load import sample, summary

        def server(req):
            self.assertEqual(req.url.path, "/v1/chat/completions")
            events = [
                {"choices": [{"delta": {"content": "demo"}, "finish_reason": "stop"}]},
                {"choices": [], "usage": {"completion_tokens": 3}},
            ]
            return httpx.Response(
                200, text="".join("data: " + json.dumps(e) + "\n" for e in events)
            )

        with httpx.Client(
            base_url="https://lab.invalid/v1/", transport=httpx.MockTransport(server)
        ) as client:
            r = sample(client, 1, "dummy")
        self.assertTrue(r["ok"])
        self.assertEqual(summary([r, {"ok": False}], 2)["error_pct"], 50)

    def test_formats(self):
        from checks import check
        self.assertTrue(check(78, "Một. Hai. Ba.")["valid"])
        self.assertFalse(check(78, "Một. Hai. " + "Ba " * 16)["valid"])
        data = '{"name":"An","salary":12000000,"department":"QC"}'
        self.assertTrue(check(79, data, True)["valid"])
        self.assertFalse(check(79, data + " ghi chú")["valid"])
        self.assertFalse(check(79, data.replace("12000000", "NaN"))["valid"])
        self.assertFalse(check(79, data.replace('"An"', '"A","name":"An"'))["valid"])

    def test_failures(self):
        result = metrics(
            [
                dict(answer="x", finish="length"),
                dict(error="timeout"),
                dict(answer="ok", finish="stop", seconds=2, ttft=1, tokens=31),
            ]
        )
        self.assertEqual(result["success"], 1)
        self.assertEqual(result["tokens_s"][0], 30)


if __name__ == "__main__":
    unittest.main()
