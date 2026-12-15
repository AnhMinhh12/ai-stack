"""Skill #4: Free Self-Hosted Web Search via internal SearXNG JSON API.

Gives the local Qwen4 model up-to-date post-cutoff web knowledge (2025-2026+)
without paid search APIs or ChatGPT Plus subscriptions, while:
  1. Enforcing fail-closed ACL (respecting `HTMP_PILOT_OPEN_SKILLS=1` during pilot)
  2. Blocking obvious secret/credential strings from leaving the local network
  3. Returning verified URLs as `web:<idx>` sources so backend appends clickable links
     deterministically (the LLM can never invent fake URLs).
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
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


@dataclass
class WebSearchSkill:
    """Self-hosted SearXNG web search skill with ACL and verified URL citations."""

    searxng_url: str = DEFAULT_SEARXNG_URL
    search_fn: Callable[[str, int, str], list[dict]] | None = None
    max_results: int = 5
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
        return self.verify({"status": "answered", "results": raw or []})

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
            snippet = re.sub(r"\s+", " ", str(raw.get("content") or raw.get("snippet") or "")).strip()[:500]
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
