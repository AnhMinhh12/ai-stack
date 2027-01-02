"""Text baseline only. JSON stdin, JSONL stdout. No tools or database."""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

cases = json.load(sys.stdin)
with httpx.Client(
    base_url="http://vllm:8000/v1/",
    headers={"Authorization": "Bearer " + os.environ["VLLM_API_KEY"]},
    timeout=120,
) as client:

    def session(args):
        repeat, key, turns = args
        history = []
        for idx, prompt in enumerate(turns):
            i = int(key) + idx if key == "71" else int(key)
            history.append(dict(role="user", content=prompt))
            start = time.monotonic()
            row = dict(prompt=prompt, id=i, run=repeat, turn=idx + 1)
            try:
                with client.stream(
                    "POST",
                    "chat/completions",
                    json=dict(
                        model="qwen4-35b-a3b",
                        messages=history,
                        temperature=0.2,
                        reasoning_effort="none",
                        max_tokens=2048,
                        stream=True,
                        stream_options=dict(include_usage=True),
                        chat_template_kwargs=dict(enable_thinking=False),
                    ),
                ) as r:
                    r.raise_for_status()
                    answer = ""
                    for line in r.iter_lines():
                        if not line.startswith("data: ") or "[DONE]" in line:
                            continue
                        data = json.loads(line[6:])
                        if data.get("usage"):
                            row["tokens"] = data["usage"]["completion_tokens"]
                        for c in data["choices"]:
                            token = c["delta"].get("content") or ""
                            if token:
                                row.setdefault(
                                    "ttft", round(time.monotonic() - start, 3)
                                )
                            answer += token
                            if c.get("finish_reason"):
                                row["finish"] = c["finish_reason"]
                    row["answer"] = answer
                    history.append(dict(role="assistant", content=answer))
            except Exception as e:
                row["error"] = type(e).__name__
            row["seconds"] = round(time.monotonic() - start, 3)
            print(json.dumps(row, ensure_ascii=False) + "\n", end="", flush=True)
            if "error" in row:
                sys.exit(1)

    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    repeats = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for repeat in range(1, repeats + 1):
            list(pool.map(session, [(repeat, k, v) for k, v in cases.items()]))
