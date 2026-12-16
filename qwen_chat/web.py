"""Web search orchestration and bounded parallel execution for Qwen chat.

Separates Qwen-specific web tool logic from Open WebUI's shared middleware.py:
- Enforces privacy/DLP query guard before any external search call.
- Uses dated RSS discovery (qwen_chat.news.News) for broad current news.
- Applies both per-batch (3) and process-wide (12) concurrency limits.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import weakref

from qwen_chat.privacy import blocked_query_payload, inspect_web_query

log = logging.getLogger(__name__)

QWEN_MODEL_ID = "qwen4-35b-a3b"
DEFAULT_BATCH_CONCURRENCY = 3
DEFAULT_GLOBAL_CONCURRENCY = 12
DEFAULT_DDGS_FALLBACK = "duckduckgo,google,yahoo,mojeek"

_GLOBAL_SEMAPHORES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)


def _get_global_semaphore(limit: int = DEFAULT_GLOBAL_CONCURRENCY) -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _GLOBAL_SEMAPHORES.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(max(1, limit))
        _GLOBAL_SEMAPHORES[loop] = sem
    return sem


async def run_qwen_chat_tools(
    model_id,
    calls,
    tools,
    execute,
    *,
    max_per_batch: int = DEFAULT_BATCH_CONCURRENCY,
    max_global: int = DEFAULT_GLOBAL_CONCURRENCY,
):
    """Parallelize only independent WebUI web reads within a Qwen batch."""

    def is_web(call):
        name = call.get("function", {}).get("name")
        tool = tools.get(name) or {}
        return (
            name in ("search_web", "fetch_url")
            and tool.get("type") == "builtin"
            and tool.get("tool_id") == f"builtin:{name}"
            and not tool.get("direct")
        )

    if model_id == QWEN_MODEL_ID and len(calls) > 1 and all(map(is_web, calls)):
        batch_slots = asyncio.Semaphore(max(1, max_per_batch))
        global_slots = _get_global_semaphore(max_global)

        async def read(call):
            async with batch_slots:
                async with global_slots:
                    return await execute(call)

        return await asyncio.gather(*(read(call) for call in calls))
    return [await execute(call) for call in calls]


def _search_searxng_sync(query: str, limit: int, domains: list[str] | None = None) -> list[dict]:
    """Query internal SearXNG JSON API as a fallback when DDGS yields too few links."""
    if os.environ.get("QWEN_SEARXNG_FALLBACK_ENABLED", "1").strip().lower() in ("0", "false", "off", "no"):
        return []
    base = (os.environ.get("HTMP_SEARXNG_URL") or "").strip()
    if not base:
        return []
    import requests
    from open_webui.retrieval.web.main import get_filtered_results

    resp = requests.get(
        f"{base.rstrip('/')}/search",
        params={"q": query, "format": "json"},
        timeout=(2, 5),
    )
    if resp.status_code != 200:
        return []
    payload = resp.json()
    raw_rows = []
    for item in payload.get("results") or []:
        if not isinstance(item, dict):
            continue
        url = (item.get("url") or "").strip()
        if not url.startswith(("https://", "http://")):
            continue
        raw_rows.append(
            {
                "title": (item.get("title") or "").strip()[:200],
                "link": url,
                "url": url,
                "snippet": (item.get("content") or "").strip()[:240],
            }
        )
    if domains:
        raw_rows = get_filtered_results(raw_rows, domains)
    return raw_rows[: max(limit, 8)]


async def qwen_web_search(query, count=None, *, news=None):
    """Use the installed WebUI provider and domain policy for native Qwen chat."""
    from open_webui.retrieval.web.utils import validate_url
    from open_webui.routers.retrieval import get_retrieval_config, search_duckduckgo

    verdict = inspect_web_query(query)
    if not verdict["allowed"]:
        log.warning("Qwen web search blocked by privacy guard (%s)", ",".join(verdict["reasons"]))
        return blocked_query_payload(verdict["reasons"])

    config = await get_retrieval_config()
    if config.WEB_SEARCH_ENGINE != "duckduckgo":
        return None
    limit = min(10, max(1, int(count if count is not None else 8)))
    backend = config.DDGS_BACKEND or "auto"
    if news is not None and backend == "auto":
        try:
            dated = await news.search(query, limit, config.WEB_SEARCH_DOMAIN_FILTER_LIST)
            if dated:
                return json.dumps(dated, ensure_ascii=False)
        except Exception as exc:
            log.warning("Qwen dated search unavailable (%s)", type(exc).__name__)
    providers = [backend, DEFAULT_DDGS_FALLBACK] if backend == "auto" else [backend]
    found = {}

    async def usable_url(url):
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            return False
        try:
            await asyncio.to_thread(validate_url, url)
            return True
        except Exception:
            return False

    for provider in providers:
        try:
            rows = await asyncio.wait_for(
                asyncio.to_thread(
                    search_duckduckgo,
                    query,
                    max(limit, 8),
                    config.WEB_SEARCH_DOMAIN_FILTER_LIST,
                    concurrent_requests=config.WEB_SEARCH_CONCURRENT_REQUESTS,
                    backend=provider,
                ),
                timeout=12,
            )
            valid = await asyncio.wait_for(asyncio.gather(*(usable_url(r.link) for r in rows)), timeout=6)
        except Exception as exc:
            log.warning("Qwen search provider %s failed (%s)", provider, type(exc).__name__)
            continue
        for row, ok in zip(rows, valid):
            if ok:
                found.setdefault(
                    row.link.split("#")[0],
                    {"title": row.title, "link": row.link, "snippet": row.snippet},
                )
        if len(found) >= min(limit, 5):
            break

    if len(found) < min(limit, 3):
        try:
            sx_rows = await asyncio.wait_for(
                asyncio.to_thread(_search_searxng_sync, query, limit, config.WEB_SEARCH_DOMAIN_FILTER_LIST),
                timeout=6,
            )
            sx_valid = await asyncio.wait_for(
                asyncio.gather(*(usable_url(r["link"]) for r in sx_rows)),
                timeout=5,
            )
            for row, ok in zip(sx_rows, sx_valid):
                if ok:
                    found.setdefault(
                        row["link"].split("#")[0],
                        {"title": row["title"], "link": row["link"], "snippet": row["snippet"]},
                    )
        except Exception as exc:
            log.warning("Qwen SearXNG fallback failed (%s)", type(exc).__name__)

    if not found:
        return json.dumps({"error": "No usable web links. Try a different public query or source."})
    return json.dumps(list(found.values())[:limit], ensure_ascii=False)
