"""Run one explicitly selected load level against an isolated test deployment only."""

import argparse
import concurrent.futures
import json
import math
import os
import threading
import time

import httpx

LEVELS = (1, 5, 10, 20, 50, 100)
PROMPTS = [
    "Giải thích trong hai câu vì sao cần kiểm kê kho.",
    "Dữ liệu giả lập. Tính tỷ lệ lỗi khi có 14 lỗi trong 700 sản phẩm.",
    "Nêu 3 lợi ích của việc ghi nhật ký bảo trì máy.",
    "Trong 40 từ, giải thích tại sao cần sao lưu dữ liệu.",
]


def sample(client, index, model):
    started = time.monotonic()
    result = dict(index=index, ok=False)
    try:
        payload = dict(
            model=model,
            messages=[dict(role="user", content=PROMPTS[index % len(PROMPTS)])],
            max_tokens=256,
            temperature=0.2,
            stream=True,
            stream_options=dict(include_usage=True),
        )
        with client.stream("POST", "chat/completions", json=payload) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line.startswith("data: ") or line.endswith("[DONE]"):
                    continue
                event = json.loads(line[6:])
                if event.get("usage"):
                    result["tokens"] = event["usage"]["completion_tokens"]
                for c in event["choices"]:
                    if c["delta"].get("content"):
                        result.setdefault("ttft", time.monotonic() - started)
                    if c.get("finish_reason"):
                        result["finish"] = c["finish_reason"]
        result["ok"] = result.get("finish") == "stop" and "ttft" in result
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        result["error"] = type(exc).__name__
    result["seconds"] = time.monotonic() - started
    return result


def summary(rows, elapsed):
    success = [r for r in rows if r["ok"]]

    def pct(a):
        return (
            [round(sorted(a)[math.ceil(len(a) * p / 100) - 1], 4) for p in (50, 95, 99)]
            if a
            else None
        )

    return dict(
        total=len(rows),
        success=len(success),
        error_pct=100 * (1 - len(success) / len(rows)),
        goodput=len(success) / elapsed,
        seconds=elapsed,
        latency=pct([r["seconds"] for r in success]),
        ttft=pct([r["ttft"] for r in success]),
        tokens_s=pct(
            [
                (r["tokens"] - 1) / (r["seconds"] - r["ttft"])
                for r in success
                if r.get("tokens", 0) > 1 and r["seconds"] > r["ttft"]
            ]
        ),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("users", type=int, choices=LEVELS)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds >= 1")
    with httpx.Client(
        base_url=os.environ["BENCH_LAB_URL"].rstrip("/") + "/",
        headers={"Authorization": "Bearer " + os.environ["BENCH_LAB_KEY"]},
        timeout=90,
        limits=httpx.Limits(max_connections=args.users),
    ) as client:
        if not sample(client, 0, args.model)["ok"]:
            raise SystemExit("Warmup failed")
        barrier = threading.Barrier(args.users, timeout=30)

        def worker(index):
            barrier.wait()
            return [
                sample(client, index + j * args.users, args.model)
                for j in range(args.rounds)
            ]

        with concurrent.futures.ThreadPoolExecutor(args.users) as pool:
            started = time.monotonic()
            rows = [r for batch in pool.map(worker, range(args.users)) for r in batch]
            elapsed = time.monotonic() - started
        print(
            json.dumps(
                dict(
                    users=args.users,
                    model=args.model,
                    summary=summary(rows, elapsed),
                    rows=rows,
                )
            )
        )


if __name__ == "__main__":
    main()
