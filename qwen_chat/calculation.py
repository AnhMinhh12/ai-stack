"""Decide whether an isolated calculation is required for a self-contained text question."""
import logging
import os

import httpx

log = logging.getLogger(__name__)

_INSTRUCTION = (
    "Is the user asking you to solve a math problem or calculate a numerical result from the supplied data? "
    "Answer yes for arithmetic, quantitative comparisons, word problems, rates and ratios. "
    "Answer no for all other tasks, including translating or quoting a math problem, writing, "
    "creating files, looking up facts, or a number that just specifies a date or an output length. "
    "Reply with exactly yes or no."
)


async def needs_calculation(query: str) -> bool:
    key = os.getenv("VLLM_API_KEY")
    if not key or not any(c.isdecimal() for c in query) or len(query) > 12000:
        return False
    body = {
        "model": "qwen4-35b-a3b",
        "messages": [{"role": "system", "content": _INSTRUCTION}, {"role": "user", "content": query}],
        "structured_outputs": {"choice": ["yes", "no"]},
        "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "none"},
        "temperature": 0,
        "max_tokens": 8,
    }
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            response = await client.post("http://vllm:8000/v1/chat/completions", json=body,
                                         headers={"Authorization": "Bearer " + key})
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"].strip() == "yes"
    except (httpx.HTTPError, ValueError, IndexError, AttributeError, TypeError, KeyError) as exc:
        log.warning("qwen_calculation_policy_failed type=%s", type(exc).__name__)
        return False


CALCULATION_INSTRUCTIONS = (
    "Giải bài toán bằng phép tính có đơn vị trong run_code. Đặt biến cho từng dữ kiện gốc. "
    "Với tốc độ hoặc năng suất, tính suất trên một đơn vị nguồn lực và thời gian, rồi mới nhân quy mô mới. "
    "Nếu đề không nêu ràng buộc theo lô, nêu rõ giả định tốc độ đều. "
    "In công thức, kết quả, và kiểm tra ngược bằng cách thế kết quả vào quan hệ ban đầu. "
    "Câu trả lời phải khớp đầu ra đã kiểm tra. Nếu mâu thuẫn, tính lại trước khi kết luận."
)
