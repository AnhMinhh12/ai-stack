"""Evidence-preserving context compaction for Qwen web tool outputs.

Avoids blindly truncating long web pages from the start (which drops key facts
located in the middle or end of an article). Selects query-relevant passages
while preserving document order and RSS publication timestamps.
"""

from __future__ import annotations

import json
import re
from typing import Iterable

_RSS_HEADER_PREFIX = "Published (RSS, UTC+7):"
_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ỹ]+(?:[._-][0-9A-Za-zÀ-ỹ]+)*")
_STOPWORDS = frozenset(
    {
        "và", "của", "các", "những", "cho", "với", "trong", "trên", "tại", "từ",
        "đến", "về", "như", "là", "có", "được", "không", "một", "này", "đó",
        "khi", "theo", "hay", "hoặc", "nào", "bao", "nhiêu", "gì", "sao", "thế",
        "hãy", "giúp", "tôi", "mình", "bạn", "hôm", "nay", "mới", "nhất",
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "what", "when", "where", "which", "who", "how", "why", "about", "into",
        "have", "has", "had", "not", "but", "can", "will", "just", "than", "then",
    }
)


def extract_latest_user_query(messages: Iterable[dict]) -> str:
    """Return the latest user message text from a chat message list."""
    latest = ""
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            latest = content
        elif isinstance(content, list):
            parts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            if parts:
                latest = " ".join(parts)
    return latest.strip()


def _tokenize(text: str) -> set[str]:
    tokens = set()
    for raw in _TOKEN_RE.findall((text or "").lower()):
        if len(raw) < 2 or raw in _STOPWORDS:
            continue
        tokens.add(raw)
    return tokens


def build_context_query(messages: Iterable[dict], latest: str | None = None, *, short_limit: int = 80) -> str:
    """Include the preceding user turn when the latest follow-up is very short."""
    user_texts: list[str] = []
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            text = content.strip()
        elif isinstance(content, list):
            text = " ".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ).strip()
        else:
            text = ""
        if text:
            user_texts.append(text)
    current = (latest if latest is not None else (user_texts[-1] if user_texts else "")).strip()
    if not current or len(current) > short_limit:
        return current
    prev = ""
    for text in reversed(user_texts):
        if text != current:
            prev = text
            break
    if not prev:
        return current
    return f"{prev[:300]} {current}".strip()


def _split_passages(body: str, chunk_size: int = 500) -> list[str]:
    """Split article body into clean paragraphs or sentence-aligned chunks."""
    raw_paragraphs = [
        re.sub(r"[ \t]+", " ", p).strip()
        for p in re.split(r"\n+", body)
        if p and p.strip()
    ]
    if not raw_paragraphs:
        return []

    # Merge consecutive table rows (" | ") or very short non-sentence lines
    # (e.g. cells/labels extracted one-per-line) so headers stay attached to rows.
    merged: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for para in raw_paragraphs:
        is_short_or_table = (" | " in para) or (len(para) <= 40 and not para.endswith((".", "!", "?")))
        if is_short_or_table:
            add_len = len(para) + (1 if buf else 0)
            if buf and buf_len + add_len > chunk_size:
                merged.append("\n".join(buf))
                buf = [para]
                buf_len = len(para)
            else:
                buf.append(para)
                buf_len += add_len
        else:
            if buf:
                merged.append("\n".join(buf))
                buf = []
                buf_len = 0
            merged.append(para)
    if buf:
        merged.append("\n".join(buf))

    passages: list[str] = []
    for para in merged:
        if len(para) <= chunk_size:
            passages.append(para)
            continue
        # Split oversized paragraphs by sentence boundaries when possible.
        sentences = re.split(r"(?<=[.!?])\s+", para)
        if len(sentences) == 1:
            # No sentence boundaries (e.g., dense blob): slice cleanly.
            for i in range(0, len(para), chunk_size):
                passages.append(para[i : i + chunk_size])
            continue
        current = ""
        for sent in sentences:
            if not current:
                current = sent
            elif len(current) + 1 + len(sent) <= chunk_size:
                current = f"{current} {sent}"
            else:
                passages.append(current)
                current = sent
        if current:
            passages.append(current)
    return passages


def select_relevant_excerpt(text: str, max_chars: int, query: str = "") -> str:
    """Compact a web page to fit max_chars while keeping query-relevant passages."""
    if not text or len(text) <= max_chars:
        return text

    suffix = " [trích đoạn]"
    if max_chars <= len(suffix) + 20:
        return text[:max_chars] + suffix

    header = ""
    body = text
    if text.startswith(_RSS_HEADER_PREFIX):
        first_nl = text.find("\n")
        if first_nl != -1:
            header = text[: first_nl + 1]
            body = text[first_nl + 1 :]

    available = max_chars - len(header)
    if available <= 0:
        return text[:max_chars] + suffix

    passages = _split_passages(body)
    if len(passages) <= 1:
        compact = re.sub(r"\s+", " ", body).strip()
        if len(compact) <= available:
            return header + compact
        return header + compact[:available] + suffix

    query_tokens = _tokenize(query)
    scored: list[tuple[float, int]] = []
    for idx, passage in enumerate(passages):
        p_tokens = _tokenize(passage)
        overlap = len(query_tokens & p_tokens) if query_tokens else 0
        # Slight boost for numeric/code tokens (dates, percentages, PEP numbers, prices).
        num_bonus = sum(0.5 for tok in (query_tokens & p_tokens) if any(ch.isdigit() for ch in tok))
        score = float(overlap) + num_bonus
        scored.append((score, idx))

    has_query_hits = any(score > 0 for score, _ in scored)

    chosen: set[int] = set()
    used = 0
    sep_len = 5  # "\n...\n"

    def try_add(idx: int) -> bool:
        nonlocal used
        if idx in chosen:
            return True
        cost = len(passages[idx]) + (sep_len if chosen else 0)
        if used + cost <= available:
            chosen.add(idx)
            used += cost
            return True
        return False

    if has_query_hits:
        # Reserve lead passage if it fits within 30% of available budget for context.
        if len(passages[0]) <= int(available * 0.3):
            try_add(0)
        # Pick highest-scoring passages first; when a selected passage introduces
        # a data table immediately following it, pull the table in alongside it.
        for score, idx in sorted(scored, key=lambda item: (-item[0], item[1])):
            if score <= 0:
                break
            if try_add(idx) and idx + 1 < len(passages) and " | " in passages[idx + 1]:
                try_add(idx + 1)
        # Keep neighbouring explanations ahead of unrelated lead paragraphs.
        # Preserve full allocations for markdown tables, RSS digests and weak matches.
        has_md_table = "\n| " in body or body.lstrip().startswith("| ")
        focused = (available >= 4000 and not header and not has_md_table
                   and max(score for score, _ in scored) >= 2)
        focus_cap = min(4000, available) if focused else available
        if focused:
            for idx in sorted(chosen):
                if used >= focus_cap:
                    break
                if idx + 1 < len(passages):
                    try_add(idx + 1)
                if idx and used < focus_cap:
                    try_add(idx - 1)
            if used < focus_cap:
                try_add(len(passages) - 1)
        for idx in range(len(passages)):
            if used >= focus_cap:
                break
            try_add(idx)
    else:
        # No query match: keep lead passages plus the final passage so conclusions aren't dropped.
        try_add(0)
        if len(passages) > 1 and len(passages[-1]) <= int(available * 0.35):
            try_add(len(passages) - 1)
        for idx in range(1, len(passages) - 1):
            if used >= available:
                break
            try_add(idx)

    if not chosen:
        compact = re.sub(r"\s+", " ", body).strip()
        return header + compact[:available] + suffix

    ordered = sorted(chosen)
    pieces: list[str] = []
    for pos, idx in enumerate(ordered):
        if pos > 0 and idx != ordered[pos - 1] + 1:
            pieces.append("...")
        pieces.append(passages[idx])

    result = header + "\n".join(pieces)
    if len(chosen) < len(passages):
        result = result + suffix
    return result


def count_successful_fetches(messages) -> int:
    """Count non-error fetch_url tool outputs present in a message list."""
    fetch_ids = {
        call.get("id")
        for message in messages
        for call in message.get("tool_calls") or []
        if call.get("id") and call.get("function", {}).get("name") == "fetch_url"
    }
    count = 0
    for msg in messages:
        if msg.get("role") != "tool" or msg.get("tool_call_id") not in fetch_ids:
            continue
        content = (msg.get("content") or "").strip() if isinstance(msg.get("content"), str) else ""
        if not content or content in ("Empty page. Use another source.", "No excerpt available."):
            continue
        if content.startswith("{"):
            try:
                payload = json.loads(content)
            except ValueError:
                payload = None
            if isinstance(payload, dict) and "error" in payload:
                continue
        count += 1
    return count


def compact_web_messages(messages, budget: int = 15500, source_ids=None, query: str | None = None):
    """Bound web excerpts on the model side only. Keep links and source IDs intact."""
    names = {
        call.get("id"): call.get("function", {}).get("name")
        for message in messages
        for call in message.get("tool_calls") or []
        if call.get("id")
    }
    web = [
        msg
        for msg in messages
        if msg.get("role") == "tool"
        and names.get(msg.get("tool_call_id")) in ("search_web", "fetch_url")
        and isinstance(msg.get("content"), str)
    ]
    if not web:
        return

    pages = []
    searches = [msg for msg in web if names[msg["tool_call_id"]] == "search_web"]
    max_search_chars = 2400 if len(searches) < len(web) else 3200
    search_limit = min(max_search_chars, (budget // 2 if len(searches) < len(web) else budget) // max(1, len(searches)))
    page_ids = {}
    for message in messages:
        for call in message.get("tool_calls") or []:
            if source_ids and names.get(call.get("id")) == "fetch_url":
                try:
                    url = json.loads(call["function"]["arguments"])["url"]
                    if url in source_ids:
                        page_ids[call["id"]] = source_ids[url]
                except (KeyError, ValueError, TypeError):
                    pass

    # RSS results are candidates. Only fetched articles can establish evidence.
    read_ids = {
        page_ids[msg["tool_call_id"]]
        for msg in web
        if msg["tool_call_id"] in page_ids and msg["content"].startswith(_RSS_HEADER_PREFIX)
    }
    # Remove only snippets already present verbatim in a fetched article.
    # Keep search IDs, links and distinct evidence even for the same URL.
    fetched_text = {
        page_ids[m["tool_call_id"]]: m["content"]
        for m in web if m["tool_call_id"] in page_ids and len(m["content"]) <= budget // (2 * len(web))
        and not m["content"].lstrip().startswith("{")
    }
    seen_candidates = set()
    for msg in web:
        if names[msg["tool_call_id"]] == "fetch_url":
            # A search hit can already own this URL's ID even if the read failed.
            content = msg["content"].strip()
            if content.startswith("{"):
                try:
                    payload = json.loads(content)
                except ValueError:
                    payload = None
                if isinstance(payload, dict) and "error" in payload:
                    budget -= len(msg["content"])
                    continue
            pages.append(msg)
            continue
        try:
            rows = json.loads(msg["content"])
        except ValueError:
            continue
        if isinstance(rows, list):
            kept = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = {**row, "snippet": (row.get("snippet") or "")[:160]}
                if row.get("evidence") == "rss":
                    link = row.get("link")
                    if link in seen_candidates:
                        continue
                    if read_ids and (source_ids or {}).get(link) in read_ids:
                        item = {"title": row.get("title"), "source_id": source_ids[link]}
                    elif len(read_ids) >= 3:
                        continue
                    else:
                        item.pop("source_id", None)
                        item.pop("snippet", None)
                elif source_ids and row.get("link") in source_ids:
                    item["source_id"] = source_ids[row["link"]]
                    if item["snippet"] and item["snippet"] in fetched_text.get(item["source_id"], ""):
                        item.pop("snippet")
                if len(json.dumps(kept + [item], ensure_ascii=False)) > search_limit:
                    continue
                kept.append(item)
                if row.get("evidence") == "rss":
                    seen_candidates.add(row.get("link"))
            msg["content"] = json.dumps(kept, ensure_ascii=False)
        budget -= len(msg["content"])

    user_query = query if query is not None else extract_latest_user_query(messages)
    for remaining, page in enumerate(sorted(pages, key=lambda p: len(p["content"])), 1):
        text = page["content"]
        if not text.strip():
            page["content"] = "Empty page. Use another source."
            continue
        size = max(0, budget // (len(pages) - remaining + 1))
        if not size:
            page["content"] = "No excerpt available."
            continue
        if len(text) > size:
            text = select_relevant_excerpt(text, size, query=user_query)
            page["content"] = text
        if page["tool_call_id"] in page_ids:
            page["content"] = f"source_id={page_ids[page['tool_call_id']]}\n{text}"
        budget -= len(text)


def apply_web_budget(body, messages):
    """Bound hidden reasoning only after a web read (allowing read-only clock tools)."""
    import os
    from qwen_chat.tool_selection import TOOL_GROUPS

    allowed = TOOL_GROUPS["web"] | TOOL_GROUPS["time"]
    names = {call.get("function", {}).get("name") for message in messages
             for call in message.get("tool_calls") or []}
    if "fetch_url" not in names or names - allowed:
        return
    raw = os.getenv("QWEN_WEB_THINKING_TOKENS", "64").strip()
    if raw.isdecimal() and len(raw) <= 4 and 0 < int(raw) <= 2048:
        body.setdefault("thinking_token_budget", int(raw))
