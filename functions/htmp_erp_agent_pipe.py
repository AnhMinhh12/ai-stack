"""
title: ERP nhiều lượt (Pipe trực tiếp)
author: HTMP Platform
version: 0.2.0
required_open_webui_version: 0.6.0
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from erp_ai.agent_runtime import answer
from erp_ai.export_files import build_downloads, build_downloads_with_report, requested_formats

_DEFAULT_BUILD_DOWNLOADS = build_downloads
from erp_ai.rich_ui import render_erp_embed


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return " ".join(parts).strip()
    return ""


def extract_question_and_history(messages: list[dict[str, Any]] | None) -> tuple[str, list[dict[str, str]]]:
    """Extract the latest user question and prior user/assistant turns without outer LLM rewriting."""
    clean: list[dict[str, str]] = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        text = _content_to_text(msg.get("content"))
        if text:
            clean.append({"role": role, "content": text})
    for idx in range(len(clean) - 1, -1, -1):
        if clean[idx]["role"] == "user":
            return clean[idx]["content"], clean[:idx]
    return "", clean


def sanitize_reply_text(text: str) -> str:
    """Strip leaked tool tags or CJK characters as defense-in-depth."""
    cleaned = str(text or "")
    if not cleaned:
        return ""
    cleaned = re.sub(r"<tool_call>[\s\S]*?</tool_call>", "", cleaned)
    cleaned = re.sub(r"<tool_call>[\s\S]*$", "", cleaned)
    cleaned = re.sub(r"<(?:think|thought)>[\s\S]*?</(?:think|thought)>", "", cleaned)
    if re.search(r"[\u4e00-\u9fff]", cleaned):
        cleaned = re.sub(r"[^.!?\n]*[\u4e00-\u9fff][^.!?\n]*(?:[.!?：:]+|\s*)", "", cleaned)
        cleaned = re.sub(r"^[：:,\s]+", "", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def format_pipe_reply(result: dict[str, Any], *, has_embed: bool) -> str:
    """Produce a deterministic Vietnamese reply directly from verified backend results."""
    status = result.get("status", "")
    summary = sanitize_reply_text(result.get("answer") or "")
    if has_embed:
        if status == "answered":
            return summary or "Dữ liệu tra cứu chi tiết đã được hiển thị trong bảng ở trên."
        if status == "partial":
            return summary or "Bảng kết quả đã hiển thị ở trên; dữ liệu chưa đầy đủ do vượt giới hạn hiển thị."
        return summary or "Kết quả tra cứu đã được hiển thị ở trên."
    text = sanitize_reply_text(result.get("display_markdown") or summary)
    return text or "Chưa đủ dữ liệu để trả lời."


def _build_local_title_json(body: dict[str, Any], metadata: dict[str, Any] | None = None) -> str:
    """Build a deterministic chat title JSON locally without calling vLLM on GPU."""
    task_body = (metadata or {}).get("task_body") if isinstance(metadata, dict) else None
    msgs = (task_body.get("messages") if isinstance(task_body, dict) else None) or body.get("messages")
    question, _ = extract_question_and_history(msgs)
    cleaned = re.sub(r"\s+", " ", sanitize_reply_text(question)).strip(" \"'`")
    if len(cleaned) > 72:
        cut = cleaned[:72].rsplit(" ", 1)[0].strip()
        cleaned = (cut or cleaned[:72]).rstrip(".,;:") + "..."
    title = cleaned or "Tra cứu ERP"
    return json.dumps({"title": title}, ensure_ascii=False)


class Pipe:
    async def _run_background_task(
        self,
        body: dict[str, Any],
        task: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Handle Open WebUI title/tag/follow-up tasks without wasting GPU on chat titles."""
        if str(task or "").strip().lower() == "title_generation":
            return _build_local_title_json(body, metadata)

        import httpx

        base = os.getenv("HTMP_AGENT_MODEL_URL", "http://vllm:8000/v1/").rstrip("/") + "/"
        key = os.getenv("VLLM_API_KEY", "")
        model = os.getenv("HTMP_AGENT_MODEL", "qwen2.5-14b")
        payload = {
            "model": model,
            "messages": body.get("messages") or [],
            "temperature": 0,
            "max_tokens": 256,
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(
                base_url=base,
                headers={"Authorization": "Bearer " + key},
                timeout=15.0,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                resp = await client.post("chat/completions", json=payload)
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"].get("content") or ""
                return sanitize_reply_text(content)
        except Exception:
            return ""

    async def pipe(
        self,
        body: dict[str, Any],
        __user__: dict[str, Any] | None = None,
        __event_emitter__=None,
        __task__=None,
        __metadata__: dict[str, Any] | None = None,
    ) -> str:
        if __task__:
            return await self._run_background_task(body, task=__task__, metadata=__metadata__)

        async def on_status(msg: str, done: bool = False):
            if __event_emitter__:
                await __event_emitter__({
                    "type": "status",
                    "data": {"description": msg, "done": done},
                })

        question, history = extract_question_and_history(body.get("messages"))
        if not question:
            return "Vui lòng nhập câu hỏi cần tra cứu ERP."

        await on_status("Đang phân tích câu hỏi và tra cứu ERP...")
        chat_id = str((__metadata__ or {}).get("chat_id") or "").strip() if isinstance(__metadata__, dict) else ""
        if chat_id:
            result = await answer(question, __user__, history, on_status=on_status, chat_id=chat_id)
        else:
            result = await answer(question, __user__, history, on_status=on_status)
        query_status = result.get("status", "answered")
        downloads = []
        failed_formats: list[str] = []
        if query_status in ("answered", "partial") and any(
            block.get("type") == "table" for block in result.get("blocks", [])
        ):
            req_formats = list(requested_formats(question))
            await on_status("Đang tạo file tải xuống...")
            try:
                if build_downloads is _DEFAULT_BUILD_DOWNLOADS:
                    downloads, failed_formats = build_downloads_with_report(result["blocks"], req_formats)
                else:
                    downloads = build_downloads(result["blocks"], req_formats)
            except Exception:
                failed_formats = req_formats
            result["export_delivery"] = {
                "requested": req_formats,
                "created": [item["name"] for item in downloads],
                "failed": list(failed_formats),
            }
            if failed_formats:
                failed_label = ", ".join(fmt.upper() for fmt in failed_formats)
                result.setdefault("blocks", []).append({
                    "type": "warning",
                    "text": f"Không thể tạo file tải xuống cho định dạng: {failed_label}.",
                    "source_ids": [],
                })

        html = render_erp_embed(result, downloads)
        emitted_embed = bool(html and __event_emitter__)
        if emitted_embed:
            await __event_emitter__({
                "type": "embeds",
                "data": {"embeds": [html]},
            })

        if failed_formats:
            failed_label = ", ".join(fmt.upper() for fmt in failed_formats)
            await on_status(f"Hoàn tất tra cứu ({query_status}); lỗi tạo file: {failed_label}", done=True)
        else:
            await on_status(f"Hoàn tất ({query_status})", done=True)

        return format_pipe_reply(result, has_embed=emitted_embed)
