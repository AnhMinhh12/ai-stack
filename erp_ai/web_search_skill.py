"""Skill #4: Free Self-Hosted Web Search via internal SearXNG JSON API.

Gives the local Qwen4 model up-to-date post-cutoff web knowledge (2025-2026+)
without paid search APIs or ChatGPT Plus subscriptions, while:
  1. Enforcing fail-closed ACL (respecting `HTMP_PILOT_OPEN_SKILLS=1` during pilot)
  2. Blocking obvious secret/credential strings from leaving the local network
  3. Returning verified URLs as `web:<idx>` sources so backend appends clickable links
     deterministically (the LLM can never invent fake URLs).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html import unescape
import ipaddress
import os
import re
import socket
from typing import Any, Callable
from urllib.parse import urlparse

from .skill_registry import SkillSpec

DEFAULT_SEARXNG_URL = "http://searxng:8080"
MAX_QUERY_CHARS = 300
_SENSITIVE_QUERY_RE = re.compile(
    r"(?:password\s*=|secret\s*=|api[_-]?key\s*=|bearer\s+[a-z0-9._-]{12,}|postgres(?:ql)?://|3serp_htmp_data)",
    re.I,
)


def _pilot_open_skills_enabled() -> bool:
    return os.getenv("HTMP_PILOT_OPEN_SKILLS", "").strip().lower() in ("1", "true", "yes")


def sanitize_web_query(query: str) -> str:
    """Validate and clean a web search query; raise ValueError if unsafe/empty."""
    cleaned = re.sub(r"\s+", " ", str(query or "")).strip()
    if not cleaned:
        raise ValueError("empty_query")
    if len(cleaned) > MAX_QUERY_CHARS:
        cleaned = cleaned[:MAX_QUERY_CHARS].rsplit(" ", 1)[0].strip() or cleaned[:MAX_QUERY_CHARS]
    if _SENSITIVE_QUERY_RE.search(cleaned):
        raise ValueError("sensitive_query_blocked")
    return cleaned


def _safe_http_url(raw: Any) -> str:
    url = str(raw or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return url


def _is_public_hostname(hostname: str) -> bool:
    """Reject localhost, internal domains, and private/loopback/link-local IPs (SSRF guard)."""
    host = str(hostname or "").strip().lower().rstrip(".")
    if not host or host in ("localhost", "searxng", "open-webui", "vllm", "qdrant", "redis", "tika"):
        return False
    if host.endswith((".local", ".internal", ".lan", ".home", ".corp")):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_global
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global:
                return False
        except ValueError:
            return False
    return True


def _extract_readable_html_text(html_text: str, max_chars: int = 1200) -> str:
    """Extract clean article text from HTML without external dependencies."""
    if not html_text:
        return ""
    cleaned = re.sub(r"<(?:script|style|noscript|svg|header|footer|nav|aside)[^>]*>[\s\S]*?</(?:script|style|noscript|svg|header|footer|nav|aside)>", " ", html_text, flags=re.I)
    paragraphs = re.findall(r"<p[^>]*>([\s\S]*?)</p>", cleaned, flags=re.I)
    chunks = []
    for p in paragraphs:
        txt = unescape(re.sub(r"<[^>]+>", " ", p))
        txt = re.sub(r"\s+", " ", txt).strip()
        if len(txt) >= 40:
            chunks.append(txt)
        if sum(len(c) for c in chunks) >= max_chars:
            break
    if chunks:
        return " ".join(chunks)[:max_chars]
    plain = unescape(re.sub(r"<[^>]+>", " ", cleaned))
    return re.sub(r"\s+", " ", plain).strip()[:max_chars]


def fetch_public_page_excerpt(url: str, *, timeout: float = 3.5, max_chars: int = 1200) -> str:
    """Safely fetch and extract readable text from a public http/https article."""
    safe_url = _safe_http_url(url)
    if not safe_url:
        return ""
    parsed = urlparse(safe_url)
    if not _is_public_hostname(parsed.hostname or ""):
        return ""
    try:
        import httpx

        with httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": "Mozilla/5.0 (compatible; HTMP-AI-Assistant/1.0)"},
        ) as client:
            resp = client.get(safe_url)
            if resp.status_code != 200:
                return ""
            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/html" not in ctype and "text/plain" not in ctype:
                return ""
            raw_html = resp.text[:200_000]
            return _extract_readable_html_text(raw_html, max_chars=max_chars)
    except Exception:
        return ""


@dataclass
class WebSearchSkill:
    """Self-hosted SearXNG web search skill with ACL and verified URL citations."""

    searxng_url: str = DEFAULT_SEARXNG_URL
    search_fn: Callable[[str, int, str], list[dict]] | None = None
    fetch_page_fn: Callable[[str], str] | None = None
    max_results: int = 6
    enrich_top_n: int = 3
    language: str = "vi"
    allowed_roles: tuple[str, ...] = ("admin", "analyst", "planner", "manager", "researcher")

    @classmethod
    def from_env(cls) -> "WebSearchSkill":
        return cls(
            searxng_url=os.getenv("HTMP_SEARXNG_URL", DEFAULT_SEARXNG_URL).strip().rstrip("/") or DEFAULT_SEARXNG_URL,
            max_results=int(os.getenv("WEB_SEARCH_RESULT_COUNT", "5") or "5"),
        )

    def acl_check(self, user: dict | None, context: dict | None = None) -> bool:
        if not isinstance(user, dict):
            return False
        if _pilot_open_skills_enabled() and (user.get("id") or user.get("email")):
            return True
        if isinstance(context, dict) and context.get("web_search") is True:
            return True
        if user.get("web_search") is True:
            return True
        roles = set()
        if isinstance(user.get("role"), str):
            roles.add(user["role"].strip().casefold())
        for key in ("roles", "groups"):
            vals = user.get(key)
            if isinstance(vals, (list, tuple, set)):
                roles.update(str(v).strip().casefold() for v in vals if str(v).strip())
        return bool(roles & {r.casefold() for r in self.allowed_roles})

    def _query_searxng(self, query: str, limit: int, language: str) -> list[dict]:
        if not self.searxng_url:
            return []
        import httpx

        params = {
            "q": query,
            "format": "json",
            "language": language or "all",
            "safesearch": "1",
        }
        resp = httpx.get(
            f"{self.searxng_url}/search",
            params=params,
            timeout=12.0,
            follow_redirects=False,
            trust_env=False,
        )
        resp.raise_for_status()
        payload = resp.json()
        return list(payload.get("results") or ())[:limit]

    def _enrich_results(self, items: list[dict]) -> list[dict]:
        """Enrich top search hits with readable article excerpts so the LLM can answer in depth."""
        if not items or self.enrich_top_n <= 0:
            return items
        fetcher = self.fetch_page_fn if self.fetch_page_fn is not None else (
            fetch_public_page_excerpt if self.search_fn is None else None
        )
        if fetcher is None:
            return items
        targets = items[: self.enrich_top_n]
        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            excerpts = list(pool.map(lambda it: fetcher(it["url"]), targets))
        for item, excerpt in zip(targets, excerpts):
            if isinstance(excerpt, str) and len(excerpt.strip()) > len(item.get("snippet") or ""):
                item["page_excerpt"] = excerpt.strip()[:1200]
        return items

    def retrieve(self, query: str, user: dict | None, *, context: dict | None = None, limit: int | None = None) -> dict:
        if not self.acl_check(user, context):
            return {"status": "forbidden", "results": [], "sources": []}
        try:
            clean_q = sanitize_web_query(query)
        except ValueError as exc:
            return {"status": "rejected", "error": str(exc), "results": [], "sources": []}
        k = max(1, min(int(limit or self.max_results), 8))
        try:
            raw = (
                self.search_fn(clean_q, k, self.language)
                if self.search_fn is not None
                else self._query_searxng(clean_q, k, self.language)
            )
        except Exception:
            return {"status": "backend_error", "error": "web_search_unavailable", "results": [], "sources": []}
        verified = self.verify({"status": "answered", "results": raw or []})
        if verified.get("status") == "answered" and verified.get("results"):
            verified["results"] = self._enrich_results(verified["results"])
        return verified

    def execute(self, query: str, user: dict | None, *, context: dict | None = None, limit: int | None = None) -> dict:
        return self.retrieve(query, user, context=context, limit=limit)

    def verify(self, result: dict) -> dict:
        if not isinstance(result, dict):
            return {"status": "backend_error", "results": [], "sources": []}
        if result.get("status") in ("forbidden", "rejected", "backend_error"):
            return result
        cleaned = []
        sources = []
        seen_urls: set[str] = set()
        for raw in result.get("results") or ():
            if not isinstance(raw, dict):
                continue
            url = _safe_http_url(raw.get("url"))
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            title = str(raw.get("title") or url).strip()[:200]
            snippet = re.sub(r"\s+", " ", str(raw.get("content") or raw.get("snippet") or "")).strip()[:800]
            if not snippet and not title:
                continue
            idx = len(cleaned)
            source_id = f"web:{idx}"
            item = {
                "title": title,
                "url": url,
                "snippet": snippet,
                "engine": str(raw.get("engine") or ""),
                "published_date": str(raw.get("publishedDate") or raw.get("published_date") or ""),
                "source_id": source_id,
            }
            cleaned.append(item)
            sources.append({
                "id": source_id,
                "title": title,
                "url": url,
                "domain": "web_search",
            })
            if len(cleaned) >= self.max_results:
                break
        return {
            "status": "answered" if cleaned else "empty",
            "results": cleaned,
            "sources": sources,
        }

    def present(self, result: dict) -> list[dict]:
        items = (result or {}).get("results") or []
        source_ids = [s["id"] for s in (result or {}).get("sources") or () if isinstance(s, dict) and s.get("id")]
        if not items:
            return [{"type": "summary", "text": "Không tìm thấy kết quả web phù hợp.", "source_ids": []}]
        lines = [f"{i}. [{it['title']}]({it['url']}): {it['snippet']}" for i, it in enumerate(items, start=1)]
        return [{"type": "summary", "text": "\n\n".join(lines), "source_ids": source_ids}]

    def as_skill_spec(self) -> SkillSpec:
        return SkillSpec(
            name="web_search",
            version="2026-12-15-v1",
            description="Tìm kiếm Internet miễn phí qua SearXNG tự host để tra cứu kiến thức mới (2025–2026+), kèm link nguồn xác minh.",
            capabilities=("web_search", "searxng_self_hosted", "verified_url_citations"),
            read_only=True,
            acl_check=self.acl_check,
            retrieve=self.retrieve,
            execute=self.execute,
            verify=self.verify,
            present=self.present,
        )
