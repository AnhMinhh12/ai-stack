"""Synthetic GB10 latency probes. Run via docker exec -i open-webui python3 -Bu - < scripts/probe_qwen_vllm.py."""
import json
import os
import re
import time

import httpx


def metrics(client):
    response = client.get('/metrics')
    response.raise_for_status()
    return {k: float(v) for k, v in re.findall(
        r'^vllm:(request_(?:prefill|decode|queue)_time_seconds_sum|e2e_request_latency_seconds_count|prefix_cache_hits_total)\{[^}]*\} ([\d.e+\-]+)',
        response.text, re.M)}


def sample(client, case, copies, budget):
    prompt = ('Dữ liệu giả lập. Chỉ dùng bài đúng ngày. Ghi duy nhất hai số theo thứ tự mua, bán '
              'và mã nguồn dạng [số]. Hỏi báo giá mẫu ngày 17/12/2026.\n'
              + 'Bản tin lưu trữ về vận chuyển và bảo quản hàng hóa. ' * copies
              + '\n[1] 16/12/2026 mua 318 bán 325.\n[2] 17/12/2026 mua 412 bán 436.')
    payload = dict(model='qwen4-35b-a3b', messages=[dict(role='user', content=prompt)],
                   temperature=0, stream=True, stream_options={'include_usage': True}, max_tokens=512)
    if budget is not None:
        payload['thinking_token_budget'] = budget
    before = metrics(client)
    start = time.monotonic()
    first = visible = None
    answer = ''
    usage = {}
    with client.stream('POST', '/v1/chat/completions', json=payload) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith('data: ') or line.endswith('[DONE]'):
                continue
            data = json.loads(line[6:])
            usage = data.get('usage') or usage
            for choice in data.get('choices', []):
                delta = choice.get('delta') or {}
                text = delta.get('content') or ''
                if text or delta.get('reasoning') or delta.get('reasoning_content'):
                    first = first or time.monotonic() - start
                if text.strip():
                    visible = visible or time.monotonic() - start
                answer += text
    total = time.monotonic() - start
    after = metrics(client)
    diff = {k: round(v - before[k], 4) for k, v in after.items() if k in before}
    if diff.get('e2e_request_latency_seconds_count') != 1:
        diff = {}  # overlapping traffic or delayed metric publication
    tokens = usage['completion_tokens']
    print(json.dumps(dict(case=case, budget=budget, prompt=usage['prompt_tokens'], generated=tokens,
        reasoning=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
        first=round(first, 3) if first else None, visible=round(visible, 3) if visible else None,
        total=round(total, 3), decode_tps=round((tokens-1)/diff['request_decode_time_seconds_sum'], 1)
        if diff.get('request_decode_time_seconds_sum') else None,
        correct=re.findall(r'\d+', answer) == ['412', '436', '2'] and '[2]' in answer,
        metrics=diff)), flush=True)


if __name__ == '__main__':
    with httpx.Client(base_url='http://vllm:8000', headers={'Authorization': 'Bearer ' + os.environ['VLLM_API_KEY']},
                      timeout=90, trust_env=False) as client:
        for label, size, cap in [('short', 0, None), ('long', 500, None), ('long', 500, 32),
                                 ('long', 500, None), ('short', 0, 32)]:
            sample(client, label, size, cap)
