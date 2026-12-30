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
import re
from datetime import date
import weakref

from qwen_chat.page_fetch import page_session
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
    prefetch_query: str = "",
    prefetch_timeout: float | None = None,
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

    def _timeout_result(call):
        params = json.loads(call["function"]["arguments"])
        return (params, json.dumps({"error": "Optional read timed out. Fetch explicitly if needed."}),
                tools.get(call["function"]["name"]), "builtin", False)

    async def _run_one(call):
        if prefetch_timeout and prefetch_timeout > 0:
            try:
                return await asyncio.wait_for(execute(call), timeout=prefetch_timeout)
            except asyncio.TimeoutError:
                log.info("Qwen skipped slow prefetch after %.1fs", prefetch_timeout)
                return _timeout_result(call)
        return await execute(call)

    if model_id == QWEN_MODEL_ID and len(calls) > 1 and all(map(is_web, calls)):
        batch_slots = asyncio.Semaphore(max(1, max_per_batch))
        global_slots = _get_global_semaphore(max_global)

        # Only speculative reads for one search can skip the lowest-ranked page.
        from qwen_chat.context import _tokenize
        terms = _tokenize(prefetch_query) if prefetch_query else set()
        speculative = (len(calls) == 3 and len(terms) >= 2
                       and all(c["function"]["name"] == "fetch_url" for c in calls)
                       and os.getenv("QWEN_EARLY_PREFETCH", "1") == "1")
        enough = asyncio.Event()
        useful = 0

        async def read(index, call):
            nonlocal useful
            async with batch_slots, global_slots:
                result = await _run_one(call)
                if speculative and index < 2:
                    text = result[1]
                    if (isinstance(text, str) and len(text.strip()) >= 800
                            and not text.lstrip().startswith(("{", "[", "Published (RSS"))
                            and len(terms & _tokenize(text[:6000])) >= 2):
                        useful += 1
                        if useful == 2:
                            enough.set()
                return result

        async def optional_read(call):
            task = asyncio.create_task(read(2, call))
            ready = asyncio.create_task(enough.wait())
            try:
                await asyncio.wait((task, ready), return_when=asyncio.FIRST_COMPLETED)
                if not task.done():
                    await asyncio.wait((task,), timeout=0.45)
                if task.done():
                    return task.result()
                log.info("Qwen skipped slow third prefetch after two relevant pages")
                params = json.loads(call["function"]["arguments"])
                return (params, json.dumps({"error": "Optional read skipped. Fetch explicitly if needed."}),
                        tools["fetch_url"], "builtin", False)
            finally:
                for child in (task, ready):
                    child.cancel()
                await asyncio.gather(task, ready, return_exceptions=True)

        return await asyncio.gather(*(optional_read(call) if speculative and i == 2 else read(i, call)
                                      for i, call in enumerate(calls)))
    if model_id == QWEN_MODEL_ID and prefetch_timeout and len(calls) == 1 and is_web(calls[0]):
        return [await _run_one(calls[0])]
    return [await execute(call) for call in calls]


_SEARXNG_SESSION = None
_SERPER_SESSION = None
_SERPER_PROVIDER = "__serper__"
_HOST_VALIDATE_TTL_SECONDS = 60.0
_HOST_VALIDATE_MAX_ENTRIES = 512
_HOST_VALIDATE_CACHE: dict[tuple[str, str, int | None], float] = {}
_PREFETCH_SKIP_HOSTS = frozenset(
    {
        "facebook.com",
        "fb.com",
        "instagram.com",
        "tiktok.com",
        "threads.net",
        "linkedin.com",
    }
)


def _host_cache_key(url: str) -> tuple[str, str, int | None] | None:
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if not parsed.scheme or not parsed.hostname:
        return None
    return (parsed.scheme.lower(), parsed.hostname.lower(), parsed.port)


def record_validated_host(url: str) -> None:
    """Record a freshly validated host so immediate prefetch reads skip a duplicate DNS check."""
    import time

    key = _host_cache_key(url)
    if key is None:
        return
    now = time.monotonic()
    if len(_HOST_VALIDATE_CACHE) >= _HOST_VALIDATE_MAX_ENTRIES:
        expired = [k for k, exp in _HOST_VALIDATE_CACHE.items() if exp <= now]
        for k in expired:
            _HOST_VALIDATE_CACHE.pop(k, None)
        if len(_HOST_VALIDATE_CACHE) >= _HOST_VALIDATE_MAX_ENTRIES:
            _HOST_VALIDATE_CACHE.clear()
    _HOST_VALIDATE_CACHE[key] = now + _HOST_VALIDATE_TTL_SECONDS


def validate_url_cached(url: str, validate_fn) -> None:
    """Validate URL via Open WebUI's SSRF check, reusing recent host validations from search."""
    import time

    key = _host_cache_key(url)
    now = time.monotonic()
    if key is not None:
        expires = _HOST_VALIDATE_CACHE.get(key)
        if expires is not None and now < expires:
            return
    validate_fn(url)
    record_validated_host(url)


def _is_google_redirect_url(url: str) -> bool:
    """Reject Google internal redirect URLs (e.g. /goto?url=...) returned by Serper."""
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(url)
    except ValueError:
        return True
    host = (parsed.hostname or "").lower()
    if host == "google.com" or host.endswith(".google.com"):
        path = (parsed.path or "").lower()
        if path in ("/goto", "/url") or path.startswith(("/goto/", "/url/")):
            return True
    return False


def _is_prefetch_skip_host(host: str) -> bool:
    """Skip login-walled social domains during automatic prefetch so slots go to readable pages."""
    h = (host or "").lower().rstrip(".")
    return any(h == domain or h.endswith("." + domain) for domain in _PREFETCH_SKIP_HOSTS)


def _serper_api_key() -> str:
    if os.environ.get("QWEN_SERPER_ENABLED", "1").strip().lower() in ("0", "false", "off", "no"):
        return ""
    return (os.environ.get("SERPER_API_KEY") or os.environ.get("QWEN_SERPER_API_KEY") or "").strip()


def _search_serper_sync(query: str, limit: int, domains: list[str] | None = None) -> list[dict]:
    """Query Serper.dev Google Search JSON API when SERPER_API_KEY is configured."""
    global _SERPER_SESSION
    api_key = _serper_api_key()
    if not api_key:
        return []
    import requests
    from open_webui.retrieval.web.main import get_filtered_results

    if _SERPER_SESSION is None:
        _SERPER_SESSION = requests.Session()
    gl = (os.environ.get("QWEN_SERPER_GL") or "vn").strip() or "vn"
    hl = (os.environ.get("QWEN_SERPER_HL") or "vi").strip() or "vi"
    resp = _SERPER_SESSION.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json={"q": query, "gl": gl, "hl": hl, "num": max(limit, 8)},
        timeout=(2.0, 5.0),
    )
    if resp.status_code != 200:
        log.warning("Qwen Serper search returned HTTP %s", resp.status_code)
        return []
    payload = resp.json()
    raw_rows = []
    answer_box = payload.get("answerBox")
    if isinstance(answer_box, dict):
        ab_url = (answer_box.get("link") or "").strip()
        ab_text = (answer_box.get("answer") or answer_box.get("snippet") or "").strip()
        if ab_url.startswith(("https://", "http://")) and ab_text:
            raw_rows.append(
                {
                    "title": (answer_box.get("title") or query).strip()[:200],
                    "link": ab_url,
                    "url": ab_url,
                    "snippet": ab_text[:240],
                }
            )
    for item in payload.get("organic") or []:
        if not isinstance(item, dict):
            continue
        url = (item.get("link") or "").strip()
        if not url.startswith(("https://", "http://")) or _is_google_redirect_url(url):
            continue
        snippet = (item.get("snippet") or "").strip()
        item_date = (item.get("date") or "").strip()
        if item_date and item_date not in snippet:
            snippet = f"({item_date}) {snippet}".strip()
        raw_rows.append(
            {
                "title": (item.get("title") or "").strip()[:200],
                "link": url,
                "url": url,
                "snippet": snippet[:240],
            }
        )
    if domains:
        raw_rows = get_filtered_results(raw_rows, domains)
    return raw_rows[: max(limit, 8)]


def _search_searxng_sync(query: str, limit: int, domains: list[str] | None = None) -> list[dict]:
    """Query the configured internal SearXNG JSON endpoint."""
    global _SEARXNG_SESSION
    if os.environ.get("QWEN_SEARXNG_FALLBACK_ENABLED", "1").strip().lower() in ("0", "false", "off", "no"):
        return []
    base = (os.environ.get("HTMP_SEARXNG_URL") or "").strip()
    if not base:
        return []
    import requests
    from open_webui.retrieval.web.main import get_filtered_results

    if _SEARXNG_SESSION is None:
        _SEARXNG_SESSION = requests.Session()
    resp = _SEARXNG_SESSION.get(
        f"{base.rstrip('/')}/search",
        params={"q": query, "format": "json", "safesearch": 1},
        timeout=(1.5, 4),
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


_FULL_DATE = re.compile(r"(?<!\d)(?:(\d{1,2})[./-](\d{1,2})[./-](20\d\d)|(20\d\d)-(\d{1,2})-(\d{1,2}))(?!\d)")


def _dates(text):
    for day, month, year, iso_year, iso_month, iso_day in _FULL_DATE.findall(text):
        try:
            yield date(int(year or iso_year), int(month or iso_month), int(day or iso_day))
        except ValueError:
            continue


def rank_dated_results(query, rows):
    """Prefer matching full dates, retain undated and older links for verification."""
    targets = set(_dates(query))
    if len(targets) != 1:
        return rows

    def priority(row):
        dates = set(_dates(row.get("title") or ""))
        if not dates:
            dates = set(_dates(row.get("link") or ""))
        return 0 if targets & dates else 2 if dates else 1

    return sorted(rows, key=priority)


async def validated_rows(rows, check, minimum, *, grace=0.6, timeout=6):
    """Keep provider order. Deduplicate checks per host and isolate slow URLs."""
    if not rows:
        return []
    from urllib.parse import urlsplit

    def host_key(url):
        try:
            p = urlsplit(url)
            if p.hostname:
                return (p.scheme.lower(), p.hostname.lower(), p.port)
        except Exception:
            pass
        return url

    host_tasks = {}
    row_tasks = []
    for row in rows:
        url = row["link"]
        key = host_key(url)
        task = host_tasks.get(key)
        if task is None:
            task = asyncio.create_task(check(url))
            host_tasks[key] = task
        row_tasks.append(task)
    unique_tasks = list(host_tasks.values())
    try:
        done, pending = await asyncio.wait(unique_tasks, timeout=grace)
        enough = len({r["link"].split("#")[0] for r, t in zip(rows, row_tasks)
                      if t in done and not t.cancelled() and t.exception() is None and t.result()}) >= minimum
        if pending and not enough:
            await asyncio.wait(pending, timeout=max(0, timeout - grace))
        return [
            row for row, task in zip(rows, row_tasks)
            if task.done() and not task.cancelled() and task.exception() is None and task.result()
        ]
    finally:
        for task in unique_tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*unique_tasks, return_exceptions=True)


async def qwen_web_search(query, count=None, *, news=None, user_id=None, validated_links=None):
    """Use the installed WebUI provider and domain policy for native Qwen chat."""
    import importlib
    from open_webui.retrieval.web.utils import validate_url

    retrieval_router = importlib.import_module("open_webui.routers.retrieval")
    search_duckduckgo = retrieval_router.search_duckduckgo

    verdict = inspect_web_query(query)
    if not verdict["allowed"]:
        log.warning("Qwen web search blocked by privacy guard (%s)", ",".join(verdict["reasons"]))
        return blocked_query_payload(verdict["reasons"])

    from open_webui.models.config import Config

    config = await Config.get_many(
        "web.search.engine",
        "web.search.ddgs_backend",
        "web.search.domain.filter_list",
        "web.search.concurrent_requests",
    )
    domains = config["web.search.domain.filter_list"] or []
    concurrency = config["web.search.concurrent_requests"] or 10
    if config["web.search.engine"] != "duckduckgo":
        return None
    limit = min(10, max(1, int(count if count is not None else 8)))
    backend = config["web.search.ddgs_backend"] or "auto"
    providers = [backend, DEFAULT_DDGS_FALLBACK] if backend == "auto" else [backend]
    found = {}
    if news is not None and backend == "auto":
        try:
            dated = await news.search(query, limit, domains)
            if dated:
                if validated_links is not None:
                    validated_links.update(row["link"] for row in dated)
                if len(dated) >= min(limit, 4):
                    return json.dumps(dated, ensure_ascii=False)
                for row in dated:
                    found.setdefault(row["link"].split("#")[0], row)
        except Exception as exc:
            log.warning("Qwen dated search unavailable (%s)", type(exc).__name__)

    async def usable_url(url):
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            return False
        try:
            await asyncio.to_thread(validate_url, url)
            record_validated_host(url)
            return True
        except Exception:
            return False

    from qwen_chat.cache import SEARCH_CACHE, SEARCH_TTL_SECONDS

    key = search_cache_key(user_id, query, limit, backend, domains)
    cached = SEARCH_CACHE.get(key) if key else None
    if cached:
        valid = await validated_rows(cached, usable_url, min(5, len(cached)))
        if len(valid) >= min(5, len(cached)):
            if validated_links is not None:
                validated_links.update(row["link"] for row in valid)
            log.info("qwen_search cache_hit=1")
            return json.dumps(valid, ensure_ascii=False)

    if key:
        log.info("qwen_search cache_hit=0")

    # In auto mode prefer Serper (Google JSON API) when configured, then the
    # local SearXNG aggregator, then DDGS. Explicit DDGS selections keep their
    # existing priority and use the aggregator only as fallback.
    prefer_local = (backend == "auto" and os.getenv("HTMP_SEARXNG_URL")
                    and os.getenv("QWEN_SEARXNG_FIRST", "1") == "1")
    if prefer_local:
        providers.insert(0, None)
    else:
        providers.append(None)
    if backend == "auto" and _serper_api_key():
        providers.insert(0, _SERPER_PROVIDER)
    for provider in providers:
        if provider is None and len(found) >= min(limit, 3):
            break
        try:
            if provider == _SERPER_PROVIDER:
                rows = await asyncio.wait_for(
                    asyncio.to_thread(_search_serper_sync, query, limit, domains),
                    timeout=6,
                )
            elif provider is None:
                rows = await asyncio.wait_for(
                    asyncio.to_thread(_search_searxng_sync, query, limit, domains),
                    timeout=6,
                )
            else:
                hits = await asyncio.wait_for(
                    asyncio.to_thread(
                        search_duckduckgo, query, max(limit, 8), domains,
                        concurrent_requests=concurrency, backend=provider,
                    ),
                    timeout=12,
                )
                rows = [{"title": r.title, "link": r.link, "snippet": r.snippet} for r in hits]
            valid = await validated_rows(rows, usable_url, min(limit, 5))
        except Exception as exc:
            pname = "serper" if provider == _SERPER_PROVIDER else (provider or "searxng")
            log.warning("Qwen search provider %s failed (%s)", pname, type(exc).__name__)
            continue
        if provider == _SERPER_PROVIDER and valid:
            log.info("qwen_search provider=serper count=%d", len(valid))
        for row in valid:
            found.setdefault(row["link"].split("#")[0], {
                "title": row["title"], "link": row["link"], "snippet": row["snippet"],
            })
        if len(found) >= min(limit, 5):
            break

    if not found:
        return json.dumps({"error": "No usable web links. Try a different public query or source."})
    ranked = rank_dated_results(query, list(found.values()))[:limit]
    if validated_links is not None:
        validated_links.update(row["link"] for row in ranked)
    if key:
        SEARCH_CACHE.set(key, ranked, SEARCH_TTL_SECONDS)
    return json.dumps(ranked, ensure_ascii=False)


def once_per_turn(search):
    """Share identical public search calls only inside this request."""
    calls = {}

    async def shared(**kwargs):
        key = json.dumps(kwargs, sort_keys=True, ensure_ascii=False)
        if key not in calls:
            calls[key] = asyncio.create_task(search(**kwargs))
        task = calls[key]
        try:
            return await task
        finally:
            if task.cancelled() or task.exception() is not None:
                if calls.get(key) is task:
                    calls.pop(key)

    return shared


def search_cache_key(user_id, query, limit, backend, domains):
    """Partition search metadata by identity, local calendar day and provider policy."""
    import hashlib
    from datetime import datetime
    from qwen_chat.news import VN

    if not user_id:
        return None
    values = [user_id, datetime.now(VN).date().isoformat(), query, limit, backend, domains]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def html_to_readable_text(data: bytes | str) -> str:
    """Convert HTML to clean text while preserving tables as pipe-separated rows."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "lxml" if isinstance(data, (bytes, bytearray)) else "html.parser")
    for node in soup.select("script,style,nav,footer,aside,noscript,svg"):
        node.decompose()
    for table in soup.find_all("table"):
        lines = []
        for tr in table.find_all("tr"):
            cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all(["th", "td"])]
            if any(cells):
                lines.append(" | ".join(cells))
        if lines:
            table.replace_with(soup.new_string("\n" + "\n".join(lines) + "\n"))
    candidates = [el for el in soup.find_all(["article", "main"]) if len(el.get_text(strip=True)) >= 300]
    if candidates:
        root = max(candidates, key=lambda el: len(el.get_text(strip=True)))
    else:
        root = soup.body or soup
        for hdr in root.select("header"):
            hdr.decompose()
    raw = root.get_text("\n", strip=True)
    return "\n".join(" ".join(line.split()) for line in raw.splitlines() if line.strip())


def page_timeout_error(exc: Exception) -> str | None:
    """Recognize timed-out reads even when requests wraps a streaming error."""
    from requests.exceptions import Timeout
    from urllib3.exceptions import TimeoutError as HTTPTimeout

    cause = exc
    seen = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, (TimeoutError, Timeout, HTTPTimeout)):
            log.info("Qwen page timed out without retry")
            return json.dumps({"error": "Page timed out. Use a different source."})
        cause = cause.__cause__ or cause.__context__
    return None


async def fetch_readable_page(url: str | None, *, maximum: int = 3_000_000) -> str | None:
    """Fetch an HTML page once with SSRF checks, preserving table/block separators.

    Timeouts and rejected responses return a tool error to avoid a second HTTP attempt.
    Returns None for non-HTML responses (e.g. PDF/JSON) or errors so callers can
    fall back to Open WebUI's default fetch_url without duplicating HTML downloads.
    """
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        return None
    from qwen_chat.cache import ARTICLE_CACHE, ARTICLE_TTL_SECONDS

    cache_key = f"readable:{url}"
    cached = ARTICLE_CACHE.get(cache_key)
    log.info("qwen_article cache_hit=%d", bool(cached))
    if cached:
        return cached
    try:
        from open_webui.models.config import Config
        from open_webui.retrieval.web.utils import validate_url

        max_chars = await Config.get("web.fetch.max_content_length")

        def _load() -> str | None:
            validate_url_cached(url, validate_url)
            with page_session() as session:
                with session.get(url, timeout=(2, 5), stream=True, allow_redirects=True) as resp:
                    if resp.status_code != 200:
                        log.info("Qwen page HTTP %s without retry", resp.status_code)
                        return json.dumps({"error": f"Page returned HTTP {resp.status_code}. Use a different source."})
                    ctype = (resp.headers.get("content-type") or "").lower()
                    if ctype and "html" not in ctype and "xml" not in ctype:
                        return None
                    data = bytearray()
                    for chunk in resp.iter_content(32768):
                        data.extend(chunk)
                        if len(data) > maximum:
                            break
                    text = html_to_readable_text(bytes(data))
                    if len(text) < 200:
                        log.info("Qwen page too short (%d chars) without retry", len(text))
                        return json.dumps({"error": "Page had no readable text. Use a different source."})
                    if max_chars and max_chars > 0 and len(text) > max_chars:
                        text = text[:max_chars] + "\n\n[Content truncated...]"
                    return text

        text = await asyncio.wait_for(asyncio.to_thread(_load), timeout=6)
        if text and not text.lstrip().startswith('{"error":'):
            ARTICLE_CACHE.set(cache_key, text, ARTICLE_TTL_SECONDS)
        return text
    except Exception as exc:
        timeout = page_timeout_error(exc)
        if timeout:
            return timeout
        from requests.exceptions import RequestException
        if isinstance(exc, (ValueError, RequestException)):
            # WebUI rejects malformed URLs/compressed bodies and requests flags
            # network/SSL/redirect failures here. Retrying via the default loader
            # would repeat the same doomed HTTP request.
            log.info("Qwen page rejected (%s)", type(exc).__name__)
            return json.dumps({"error": "Page could not be read safely. Use a different source."})
        log.warning("Readable page fetch skipped (%s)", type(exc).__name__)
        return None


def is_usable_prefetch_result(body, *, min_chars: int = 300) -> bool:
    """Return True when a prefetched page contains readable non-error content."""
    if not isinstance(body, str):
        return False
    stripped = body.strip()
    if len(stripped) < min_chars:
        return False
    if stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict) and parsed.get("error"):
                return False
        except ValueError:
            pass
    return True


def _is_early_skipped_prefetch(body) -> bool:
    return isinstance(body, str) and "Optional read skipped." in body


def plan_web_reads(
    calls,
    results,
    tools,
    *,
    approval_mode,
    make_id,
    query: str | None = None,
    max_reads: int = DEFAULT_BATCH_CONCURRENCY,
    exclude_urls: set[str] | None = None,
    exclude_hosts: set[str] | None = None,
):
    """Expand a search-only batch into at most one article per host, in rank order."""
    from itertools import zip_longest
    from urllib.parse import urlsplit

    if approval_mode != "full" or os.getenv("QWEN_WEB_PREFETCH", "1") != "1" or not calls or max_reads <= 0:
        return []
    for name in ("search_web", "fetch_url"):
        tool = tools.get(name) or {}
        if tool.get("type") != "builtin" or tool.get("tool_id") != f"builtin:{name}" or tool.get("direct"):
            return []
    if any(c.get("function", {}).get("name") != "search_web" for c in calls):
        return []
    eligible = tools["search_web"].get("validated_links") or set()
    groups = []
    for _, body, *_ in results:
        if not isinstance(body, str):
            continue
        try:
            rows = json.loads(body)
        except ValueError:
            continue
        if isinstance(rows, list):
            groups.append(rows)
    q_tokens = set()
    if query:
        from qwen_chat.context import _tokenize
        q_tokens = _tokenize(query)

    candidates = []
    for rank, group in enumerate(zip_longest(*groups)):
        for sub, row in enumerate(group):
            url = row.get("link") if isinstance(row, dict) else None
            if not isinstance(url, str) or url not in eligible:
                continue
            try:
                parsed = urlsplit(url)
                host = parsed.hostname
                if parsed.scheme != "https" or not host or parsed.username is not None or parsed.port not in (None, 443):
                    continue
            except ValueError:
                continue
            is_rss = row.get("evidence") == "rss"
            if not is_rss and (_is_prefetch_skip_host(host) or _is_google_redirect_url(url)):
                continue
            is_homepage = (not is_rss) and (not parsed.path.strip("/"))
            overlap = 0
            if q_tokens and not is_rss:
                from qwen_chat.context import _tokenize
                text = f"{row.get('title') or ''} {row.get('snippet') or ''} {parsed.path}"
                overlap = len(q_tokens & _tokenize(text))
                # Skip clearly off-topic results when the query has meaningful keywords.
                if overlap == 0 and len(q_tokens) >= 2:
                    continue
            candidates.append((1 if is_homepage else 0, 0 if is_rss else -overlap, rank, sub, url, host, is_rss))

    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))

    reads = []
    hosts = {h.lower() for h in (exclude_hosts or set())}
    seen = set(exclude_urls or set())
    for _, _, _, _, url, host, is_rss in candidates:
        host_l = host.lower()
        if url in seen or (not is_rss and host_l in hosts):
            continue
        hosts.add(host_l)
        seen.add(url)
        reads.append({"id": make_id("call"), "type": "function", "function": {
            "name": "fetch_url", "arguments": json.dumps({"url": url}, ensure_ascii=False),
        }})
        if len(reads) == max_reads:
            return reads
    return reads


def plan_prefetch_backfill(
    calls,
    results,
    tools,
    fetched_reads,
    fetched_results,
    *,
    approval_mode,
    make_id,
    query: str | None = None,
    target_reads: int = DEFAULT_BATCH_CONCURRENCY,
):
    """Backfill failed/empty prefetched pages from remaining ranked search candidates."""
    from urllib.parse import urlsplit

    if os.getenv("QWEN_PREFETCH_BACKFILL", "1").strip().lower() in ("0", "false", "off", "no"):
        return []
    if not fetched_reads or not fetched_results:
        return []
    usable = 0
    early_skipped = 0
    for item in fetched_results:
        body = item[1] if isinstance(item, (tuple, list)) and len(item) > 1 else None
        if is_usable_prefetch_result(body):
            usable += 1
        elif _is_early_skipped_prefetch(body):
            early_skipped += 1
    missing = min(target_reads, len(fetched_reads)) - usable - early_skipped
    if missing <= 0:
        return []
    exclude_urls: set[str] = set()
    exclude_hosts: set[str] = set()
    for read in fetched_reads:
        try:
            args = json.loads(read.get("function", {}).get("arguments") or "{}")
        except ValueError:
            continue
        url = args.get("url")
        if isinstance(url, str) and url:
            exclude_urls.add(url)
            try:
                host = urlsplit(url).hostname
                if host:
                    exclude_hosts.add(host.lower())
            except ValueError:
                pass
    return plan_web_reads(
        calls,
        results,
        tools,
        approval_mode=approval_mode,
        make_id=make_id,
        query=query,
        max_reads=missing,
        exclude_urls=exclude_urls,
        exclude_hosts=exclude_hosts,
    )


async def prefetch_pages(calls, results, tools, *, approval_mode, make_id, query, stage, execute):
    """Stage each batch before execution and preserve call order across one backfill."""
    options = dict(approval_mode=approval_mode, make_id=make_id, query=query)
    reads = plan_web_reads(calls, results, tools, **options)
    if not reads:
        return [], []

    try:
        seconds = float(os.getenv("QWEN_PREFETCH_TIMEOUT", "4"))
    except ValueError:
        seconds = 4.0
    timeout = max(1.0, min(15.0, seconds)) if seconds > 0 else None

    async def fetch(batch, early_query=""):
        await stage(batch)
        return await run_qwen_chat_tools(
            QWEN_MODEL_ID, batch, tools, execute,
            prefetch_timeout=timeout, prefetch_query=early_query,
        )

    fetched = await fetch(reads, query if len(calls) == 1 else "")
    extra = plan_prefetch_backfill(calls, results, tools, reads, fetched, **options)
    if extra:
        more = await fetch(extra)
        return reads + extra, fetched + more
    return reads, fetched
