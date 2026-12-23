"""Mixed Qwen + ERP concurrent load/soak test on GB10 vLLM (read-only metrics).

Evaluates KV cache utilization, queue waiting, TTFT, total latency, and throughput
under concurrent Qwen-style + ERP-style prompt workloads to inform 32K vs 64K sizing.
Never prints secrets or API keys.

Run inside open-webui container:
  docker cp scripts/soak_qwen_erp_gb10.py open-webui:/tmp/soak_qwen_erp_gb10.py
  docker exec open-webui python3 -B /tmp/soak_qwen_erp_gb10.py
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import statistics
import time
from typing import Any

import aiohttp

VLLM_BASE = "http://vllm:8000"
MODEL = "qwen4-35b-a3b"

# Synthetic padding ~6,500 tokens (realistic ERP metadata / Qwen long context)
_ERP_PAD = (
    "Dataset ERP/MES mẫu: purchase_requests(ngay_ct, so_ct, ma_vt, ten_vt, so_luong, don_vi, trang_thai). "
    "Quy tắc: trả lời JSON plan ngắn gọn không suy diễn. "
) * 140
_QWEN_PAD = (
    "Tài liệu kỹ thuật nội bộ tổng hợp về quy trình gia công khuôn ép nhựa, kiểm soát dung sai kích thước, "
    "bảo trì khuôn định kỳ và kiểm tra chất lượng đầu ra theo tiêu chuẩn ISO. "
) * 110


async def sample_vllm_metrics(session: aiohttp.ClientSession, stop_ev: asyncio.Event, samples: list[dict[str, Any]]) -> None:
    while not stop_ev.is_set():
        try:
            async with session.get(f"{VLLM_BASE}/metrics", timeout=aiohttp.ClientTimeout(total=3)) as resp:
                text = await resp.text()
            kv = None
            running = None
            waiting = None
            for line in text.splitlines():
                if line.startswith("#"):
                    continue
                if "kv_cache_usage_perc" in line or "gpu_cache_usage_perc" in line:
                    m = re.search(r"\s([0-9.eE+-]+)$", line)
                    if m:
                        kv = float(m.group(1)) * 100.0
                elif "num_requests_running" in line:
                    m = re.search(r"\s([0-9.eE+-]+)$", line)
                    if m:
                        running = int(float(m.group(1)))
                elif "num_requests_waiting" in line:
                    m = re.search(r"\s([0-9.eE+-]+)$", line)
                    if m:
                        waiting = int(float(m.group(1)))
            samples.append({"kv_pct": kv, "running": running, "waiting": waiting})
        except Exception:
            pass
        await asyncio.sleep(0.5)


async def run_one(session: aiohttp.ClientSession, headers: dict[str, str], idx: int, kind: str) -> dict[str, Any]:
    if kind == "erp":
        prompt = f"[CA-{idx}] {_ERP_PAD}\nTóm tắt 3 cột chính của dataset purchase_requests trong 2 câu."
        max_tokens = 180
        extra: dict[str, Any] = {"chat_template_kwargs": {"reasoning_effort": "low"}}
    else:
        prompt = f"[CA-{idx}] {_QWEN_PAD}\nNêu 3 điểm kiểm soát quan trọng khi bảo trì khuôn ép nhựa, mỗi điểm 1 câu ngắn."
        max_tokens = 220
        extra = {"thinking_token_budget": 256}

    payload = {
        "model": MODEL,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "messages": [{"role": "user", "content": prompt}],
        **extra,
    }
    t0 = time.monotonic()
    ttft = None
    prompt_tokens = 0
    comp_tokens = 0
    ok = False
    status = 0
    try:
        async with session.post(
            f"{VLLM_BASE}/v1/chat/completions",
            json=payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=120),
        ) as resp:
            status = resp.status
            resp.raise_for_status()
            async for raw in resp.content:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                try:
                    obj = json.loads(line[5:])
                except Exception:
                    continue
                if obj.get("usage"):
                    prompt_tokens = int(obj["usage"].get("prompt_tokens") or 0)
                    comp_tokens = int(obj["usage"].get("completion_tokens") or 0)
                for ch in obj.get("choices") or []:
                    d = ch.get("delta") or {}
                    if ttft is None and d.get("content"):
                        ttft = time.monotonic() - t0
            ok = True
    except Exception as exc:
        return {"kind": kind, "ok": False, "status": status, "error": type(exc).__name__, "total_s": round(time.monotonic() - t0, 2)}

    total = time.monotonic() - t0
    return {
        "kind": kind,
        "ok": ok,
        "status": status,
        "prompt_tokens": prompt_tokens,
        "comp_tokens": comp_tokens,
        "ttft_s": round(ttft or total, 2),
        "total_s": round(total, 2),
    }


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = min(len(s) - 1, max(0, int(round((len(s) - 1) * p))))
    return round(s[k], 2)


async def run_level(concurrency: int) -> dict[str, Any]:
    api_key = os.environ.get("VLLM_API_KEY", "")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    samples: list[dict[str, Any]] = []
    stop_ev = asyncio.Event()

    async with aiohttp.ClientSession() as session:
        sampler = asyncio.create_task(sample_vllm_metrics(session, stop_ev, samples))
        t0 = time.monotonic()
        tasks = [
            asyncio.create_task(run_one(session, headers, i, "erp" if i % 2 == 0 else "qwen"))
            for i in range(concurrency)
        ]
        results = await asyncio.gather(*tasks)
        wall_s = round(time.monotonic() - t0, 2)
        stop_ev.set()
        await sampler

    ok_res = [r for r in results if r.get("ok")]
    kv_vals = [s["kv_pct"] for s in samples if s.get("kv_pct") is not None]
    run_vals = [s["running"] for s in samples if s.get("running") is not None]
    wait_vals = [s["waiting"] for s in samples if s.get("waiting") is not None]

    return {
        "concurrency": concurrency,
        "ok": f"{len(ok_res)}/{len(results)}",
        "wall_s": wall_s,
        "avg_prompt_tokens": int(statistics.mean(r["prompt_tokens"] for r in ok_res)) if ok_res else 0,
        "ttft_p50_s": pct([r["ttft_s"] for r in ok_res], 0.5),
        "ttft_p95_s": pct([r["ttft_s"] for r in ok_res], 0.95),
        "total_p50_s": pct([r["total_s"] for r in ok_res], 0.5),
        "total_p95_s": pct([r["total_s"] for r in ok_res], 0.95),
        "peak_kv_pct": round(max(kv_vals), 2) if kv_vals else None,
        "peak_running": max(run_vals) if run_vals else None,
        "peak_waiting": max(wait_vals) if wait_vals else None,
    }


async def main() -> None:
    for c in (4, 8, 12):
        summary = await run_level(c)
        print("SOAK", json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
