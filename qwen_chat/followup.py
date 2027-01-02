"""Choose how Qwen continues after tool results. WebUI owns streaming and persistence."""
from qwen_chat.answer_constraints import has_format_constraint
from qwen_chat.budget import apply_output_tool_thinking_budget, prune_web_tools_keep_outputs
from qwen_chat.context import apply_web_budget, count_successful_fetches
from qwen_chat.office.artifacts import render_office_fast_summary, should_use_office_fast_summary


def prepare_followup(body, messages, *, history, query, files, artifacts, statuses, has_images,
                     has_attachments, has_citations, web_rounds, calls, data_ready):
    """Return direct text only when all requested output is ready. Otherwise prepare a model turn."""
    read_count = count_successful_fetches(messages)
    if has_citations and read_count and not has_attachments:
        apply_web_budget(body, messages)
    if web_rounds >= 2 and read_count >= 2 and all(
        call.get("name") in ("search_web", "fetch_url") for call in calls
    ):
        if files or not prune_web_tools_keep_outputs(body):
            body.pop("tools", None)
            body.pop("tool_choice", None)

    complete = bool(calls) and all(statuses.get(call.get("call_id")) == "completed" for call in calls)
    if files and complete:
        if files.keys() == artifacts.keys() and should_use_office_fast_summary(
            artifacts, has_web_citations=has_citations, has_images=has_images,
            has_format_constraint=has_format_constraint(query, messages=history),
        ):
            return render_office_fast_summary(artifacts)
        if artifacts:
            body.pop("tools", None)
            body.pop("tool_choice", None)
    elif not files and data_ready:
        apply_output_tool_thinking_budget(body, after_tool_round=True, last_round_ok=complete)

    hints = []
    if has_citations:
        for message in messages:
            if message.get("role") == "assistant":
                message.pop("reasoning_content", None)
                message.pop("thinking", None)
        hints.append("Dẫn nguồn ngay cạnh dữ kiện đã xác minh bằng số source_id trong ngoặc vuông.")
    if not body.get("tools"):
        hints.append("Trả lời trực tiếp, nêu rõ phần thiếu bằng chứng hoặc chưa kiểm chứng. Không gọi thêm công cụ.")
    elif has_citations and (read_count or web_rounds):
        hints.append("Nếu đã đủ bằng chứng, hãy trả lời. Chỉ xuất tệp khi người dùng yêu cầu.")
    elif complete and not files and not data_ready and any(call.get("name") == "run_code" for call in calls):
        hints.append("Đối chiếu kết quả cuối cùng với stdout của run_code trước khi kết luận; không mâu thuẫn với số liệu đã chạy kiểm chứng.")
    if hints:
        messages.append({"role": "user", "content": " ".join(hints)})
    return None
