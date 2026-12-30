"""Deterministic citation and claim-evidence verification for Qwen web answers.

Verifies that:
1. Every cited [n] maps to an actual evidence source from the current turn.
2. Concrete verifiable tokens (numbers, percentages, dates, PEP/model codes)
   in a cited sentence are actually supported by the cited source text.
3. Distinguishes full fetched articles from snippet-only search results.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable

_CODE_BLOCK_RE = re.compile(r"```.*?```|``[^`\n]+``|`[^`\n]+`", re.DOTALL)
_CITATION_GROUP_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\](?!\s*\()")
_SOURCE_ID_LINE_RE = re.compile(r"^source_id=(\d+)\n", re.MULTILINE)

# Verifiable tokens: PEP codes, dates (dd/mm/yyyy or dd/mm), percentages,
# currency/magnitude figures, years, version numbers, uppercase-digit codes.
_VERIFIABLE_TOKEN_RE = re.compile(
    r"(?:"
    r"\bPEP\s+\d{3,4}\b"
    r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
    r"|\b\d+(?:[.,]\d+)?\s*%"
    r"|\b\d+(?:[.,]\d+)?\s*(?:tỷ|triệu|nghìn|ngàn|billion|million|[BMK]\b|USD|VND|đồng)"
    r"|\b(?:19|20)\d{2}\b"
    r"|\b\d+\.\d+(?:\.\d+)?\b"
    r"|\b[A-Z]{2,}[A-Z0-9_-]*\d+[A-Z0-9_-]*\b"
    r")",
    re.IGNORECASE,
)


def _strip_code_blocks(text: str) -> str:
    return _CODE_BLOCK_RE.sub(" ", text or "")


def extract_citation_ids(text: str) -> list[int]:
    """Return ordered list of numeric citation IDs referenced as [n] or [1, 2]."""
    cleaned = _strip_code_blocks(text)
    ids: list[int] = []
    for match in _CITATION_GROUP_RE.finditer(cleaned):
        for part in match.group(1).split(","):
            part = part.strip()
            if part.isdigit():
                ids.append(int(part))
    return ids


def build_evidence_map(messages: Iterable[dict]) -> dict[int, dict[str, Any]]:
    """Build {source_id: {kind, text, link, title}} from compacted tool messages."""
    evidence: dict[int, dict[str, Any]] = {}
    for msg in messages:
        if msg.get("role") != "tool":
            continue
        content = msg.get("content")
        if not isinstance(content, str) or not content.strip():
            continue

        m = _SOURCE_ID_LINE_RE.match(content)
        if m:
            sid = int(m.group(1))
            body = content[m.end() :]
            existing = evidence.get(sid) or {}
            evidence[sid] = {
                "kind": "article",
                "text": (existing.get("text", "") + "\n" + body).strip(),
                "link": existing.get("link", ""),
                "title": existing.get("title", ""),
            }
            continue

        stripped = content.strip()
        if stripped.startswith("["):
            try:
                rows = json.loads(stripped)
            except ValueError:
                rows = None
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    sid = row.get("source_id")
                    if not isinstance(sid, int):
                        continue
                    snippet_text = " ".join(
                        str(row.get(k) or "") for k in ("title", "snippet", "published_at")
                    ).strip()
                    existing = evidence.get(sid)
                    if existing and existing.get("kind") == "article":
                        existing["link"] = existing.get("link") or str(row.get("link") or "")
                        existing["title"] = existing.get("title") or str(row.get("title") or "")
                        if snippet_text:
                            existing["text"] = f"{snippet_text}\n{existing['text']}"
                    else:
                        evidence[sid] = {
                            "kind": "snippet",
                            "text": snippet_text,
                            "link": str(row.get("link") or ""),
                            "title": str(row.get("title") or ""),
                        }
    return evidence


def _normalize_token(token: str) -> str:
    return re.sub(r"\s+", " ", token.strip().lower()).replace(",", ".")


def _token_in_evidence(token: str, evidence_norm: str) -> bool:
    norm = _normalize_token(token)
    if norm in evidence_norm:
        return True
    # Also check core numeric value for currency/percent tokens (e.g., "28 tỷ" vs "$28 billion").
    num_match = re.match(r"^(\d+(?:\.\d+)?)", norm)
    if num_match and len(num_match.group(1)) >= 2:
        core = num_match.group(1)
        if re.search(rf"(?<!\d){re.escape(core)}(?!\d)", evidence_norm):
            return True
    return False


def verify_citations(answer: str, evidence_map: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Verify every [n] citation in answer against evidence_map."""
    cleaned = _strip_code_blocks(answer)
    all_ids = extract_citation_ids(cleaned)
    unique_ids = sorted(set(all_ids))
    missing_ids = sorted(sid for sid in unique_ids if sid not in evidence_map)
    snippet_only_ids = sorted(
        sid for sid in unique_ids
        if sid in evidence_map and evidence_map[sid].get("kind") == "snippet"
    )

    unsupported_claims: list[dict[str, Any]] = []
    # Split into sentences or list lines for localized claim checking.
    segments = [
        seg.strip()
        for seg in re.split(r"(?:\n+|(?<=[.!?])\s+)", cleaned)
        if seg and seg.strip()
    ]
    for seg in segments:
        seg_ids = sorted(set(extract_citation_ids(seg)))
        valid_seg_ids = [sid for sid in seg_ids if sid in evidence_map]
        if not valid_seg_ids:
            continue
        # Remove citation brackets before extracting verifiable numeric tokens.
        prose = _CITATION_GROUP_RE.sub("", seg)
        tokens = list(dict.fromkeys(m.group(0).strip() for m in _VERIFIABLE_TOKEN_RE.finditer(prose)))
        if not tokens:
            continue
        combined_norm = _normalize_token(
            "\n".join(evidence_map[sid].get("text", "") for sid in valid_seg_ids)
        )
        matched = [tok for tok in tokens if _token_in_evidence(tok, combined_norm)]
        if not matched:
            unsupported_claims.append(
                {
                    "sentence": seg[:240],
                    "cited_ids": valid_seg_ids,
                    "unmatched_tokens": tokens,
                }
            )

    return {
        "valid": not missing_ids and not unsupported_claims,
        "cited_ids": unique_ids,
        "missing_ids": missing_ids,
        "snippet_only_ids": snippet_only_ids,
        "unsupported_claims": unsupported_claims,
        "citation_count": len(all_ids),
    }


def strip_missing_citations(answer: str, evidence_map: dict[int, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """Verify citations and strip any [n] that does not exist in evidence_map."""
    report = verify_citations(answer, evidence_map)
    if not report["missing_ids"]:
        return answer, report

    missing = set(report["missing_ids"])

    def _replace(match: re.Match) -> str:
        kept = [p.strip() for p in match.group(1).split(",") if p.strip().isdigit() and int(p.strip()) not in missing]
        if not kept:
            return ""
        return "[" + ", ".join(kept) + "]"

    # Preserve literal indices, lists and indentation in code spans.
    parts = []
    start = 0
    for code in _CODE_BLOCK_RE.finditer(answer):
        parts.append(_CITATION_GROUP_RE.sub(_replace, answer[start:code.start()]))
        parts.append(code.group())
        start = code.end()
    parts.append(_CITATION_GROUP_RE.sub(_replace, answer[start:]))
    return "".join(parts), report


def search_sources(content: str, validated_links) -> list[dict]:
    """Only validated snippets can supply evidence before a successful page read."""
    try:
        rows = json.loads(content)
    except (TypeError, ValueError):
        return []
    if not isinstance(rows, list):
        return []
    documents, metadata = [], []
    for row in rows:
        if not isinstance(row, dict) or row.get("evidence") == "rss":
            continue
        link = row.get("link")
        snippet = row.get("snippet")
        if not isinstance(link, str) or not link or link not in validated_links:
            continue
        if not isinstance(snippet, str) or not snippet.strip():
            continue
        title = str(row.get("title") or link)
        documents.append(f"{title}\n{snippet}")
        metadata.append({"source": link, "name": title, "url": link})
    if not documents:
        return []
    return [{"source": {"name": "search_web", "id": "search_web"},
             "document": documents, "metadata": metadata}]
