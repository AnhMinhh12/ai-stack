"""Skill #2: Internal Document RAG with fail-closed per-role/department ACL.

Supports Qdrant (`htmp_internal_docs`, BGE-M3 1024-dim) with server-side ACL
payload filtering AND a second defense-in-depth verification pass on every
returned chunk. Also supports an in-memory/injected retriever for offline tests.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import sqlite3
from typing import Any, Callable

from .presentation import format_date_vn
from .skill_registry import SkillSpec

DEFAULT_DOC_COLLECTION = "htmp_internal_docs"
_PUBLIC_ACCESS_TOKENS = frozenset({"public_internal", "all_employees", "*"})


def _norm_token(value: Any) -> str:
    return str(value or "").strip().casefold()


def _user_principals(user: dict | None, context: dict | None = None) -> dict[str, set[str]]:
    """Extract normalized user identifiers, roles, and departments from authenticated user."""
    if not isinstance(user, dict):
        return {"users": set(), "roles": set(), "departments": set(), "is_admin": set()}
    users = {
        tok for tok in (_norm_token(user.get("id")), _norm_token(user.get("email")))
        if tok
    }
    raw_roles = []
    if isinstance(user.get("role"), str):
        raw_roles.append(user["role"])
    for key in ("roles", "groups", "erp_roles"):
        vals = user.get(key)
        if isinstance(vals, (list, tuple, set)):
            raw_roles.extend(vals)
    if isinstance(context, dict):
        for key in ("roles", "groups"):
            vals = context.get(key)
            if isinstance(vals, (list, tuple, set)):
                raw_roles.extend(vals)
    roles = {_norm_token(r) for r in raw_roles if _norm_token(r)}

    raw_depts = []
    if isinstance(user.get("department"), str):
        raw_depts.append(user["department"])
    if isinstance(user.get("departments"), (list, tuple, set)):
        raw_depts.extend(user["departments"])
    if isinstance(context, dict) and isinstance(context.get("department"), str):
        raw_depts.append(context["department"])
    departments = {_norm_token(d) for d in raw_depts if _norm_token(d)}
    is_admin = {"1"} if "admin" in roles else set()
    return {"users": users, "roles": roles, "departments": departments, "is_admin": is_admin}


def chunk_allowed_for_user(chunk: dict, user: dict | None, context: dict | None = None) -> bool:
    """Fail-closed ACL check on a single document chunk."""
    if not isinstance(chunk, dict) or not isinstance(user, dict):
        return False
    principals = _user_principals(user, context)
    if not (principals["users"] or principals["roles"] or principals["departments"]):
        return False
    if principals["is_admin"]:
        return True
    access = _norm_token(chunk.get("access"))
    if access in _PUBLIC_ACCESS_TOKENS:
        return True

    allowed_users = {_norm_token(x) for x in (chunk.get("allowed_users") or ()) if _norm_token(x)}
    allowed_roles = {_norm_token(x) for x in (chunk.get("allowed_roles") or ()) if _norm_token(x)}
    allowed_depts = {_norm_token(x) for x in (chunk.get("allowed_departments") or ()) if _norm_token(x)}
    doc_dept = _norm_token(chunk.get("department"))
    if doc_dept and access == "department":
        allowed_depts.add(doc_dept)

    if principals["users"] & allowed_users:
        return True
    if principals["roles"] & allowed_roles:
        return True
    if principals["departments"] & allowed_depts:
        return True
    return False


def build_qdrant_acl_filter(user: dict | None, context: dict | None = None) -> dict | None:
    """Build a Qdrant filter restricting candidate chunks to user's authorized ACL scope."""
    principals = _user_principals(user, context)
    if not (principals["users"] or principals["roles"] or principals["departments"]):
        return None
    if principals["is_admin"]:
        return {}
    should: list[dict[str, Any]] = [
        {"key": "access", "match": {"any": sorted(_PUBLIC_ACCESS_TOKENS)}},
    ]
    if principals["users"]:
        should.append({"key": "allowed_users", "match": {"any": sorted(principals["users"])}})
    if principals["roles"]:
        should.append({"key": "allowed_roles", "match": {"any": sorted(principals["roles"])}})
    if principals["departments"]:
        should.append({"key": "allowed_departments", "match": {"any": sorted(principals["departments"])}})
    return {"should": should}


def build_doc_chunk_point(
    *,
    doc_id: str,
    chunk_index: int,
    title: str,
    excerpt: str,
    vector: list[float],
    access: str = "restricted",
    department: str = "",
    section: str = "",
    revision: str = "",
    updated: str = "",
    allowed_roles: tuple[str, ...] = (),
    allowed_departments: tuple[str, ...] = (),
    allowed_users: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Build a deterministic Qdrant point payload for internal document indexing."""
    clean_doc = str(doc_id or "").strip()
    if not clean_doc:
        raise ValueError("doc_id is required")
    digest = hashlib.sha256(f"{clean_doc}#{int(chunk_index)}".encode("utf-8")).hexdigest()
    point_id = int(digest[:15], 16)
    return {
        "id": point_id,
        "vector": list(vector),
        "payload": {
            "doc_id": clean_doc,
            "chunk_id": f"{clean_doc}#{int(chunk_index)}",
            "title": str(title or "").strip(),
            "section": str(section or "").strip(),
            "revision": str(revision or "").strip(),
            "updated": str(updated or "").strip(),
            "department": _norm_token(department),
            "access": _norm_token(access) or "restricted",
            "allowed_roles": sorted({_norm_token(x) for x in allowed_roles if _norm_token(x)}),
            "allowed_departments": sorted({_norm_token(x) for x in allowed_departments if _norm_token(x)}),
            "allowed_users": sorted({_norm_token(x) for x in allowed_users if _norm_token(x)}),
            "excerpt": str(excerpt or "").strip(),
        },
    }


@dataclass
class InternalDocRAGSkill:
    """ACL-enforced internal document retrieval skill backed by Qdrant or injected store."""

    collection: str = DEFAULT_DOC_COLLECTION
    search_fn: Callable[[str, dict | None, int], list[dict]] | None = None
    embed_fn: Callable[[str], list[float]] | None = None
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    top_k: int = 5
    min_score: float = 0.25

    @classmethod
    def from_env(cls, *, collection: str = DEFAULT_DOC_COLLECTION, embed_fn=None) -> "InternalDocRAGSkill":
        return cls(
            collection=os.getenv("HTMP_DOC_RAG_COLLECTION", collection).strip() or collection,
            embed_fn=embed_fn,
            qdrant_url=os.getenv("QDRANT_URI", "http://qdrant:6333").strip().rstrip("/"),
            qdrant_api_key=os.getenv("QDRANT_API_KEY", "").strip(),
        )

    def acl_check(self, user: dict | None, context: dict | None = None) -> bool:
        principals = _user_principals(user, context)
        return bool(principals["users"] or principals["roles"] or principals["departments"])

    def _search_qdrant(self, query: str, qdrant_filter: dict | None, limit: int) -> list[dict]:
        if not self.embed_fn or not self.qdrant_url:
            return []
        import httpx

        vec = self.embed_fn(query)
        headers = {"api-key": self.qdrant_api_key} if self.qdrant_api_key else {}
        body: dict[str, Any] = {
            "vector": vec,
            "limit": int(limit),
            "with_payload": True,
        }
        if qdrant_filter:
            body["filter"] = qdrant_filter
        resp = httpx.post(
            f"{self.qdrant_url}/collections/{self.collection}/points/search",
            headers=headers,
            json=body,
            timeout=10.0,
            follow_redirects=False,
            trust_env=False,
        )
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        out = []
        for item in (resp.json().get("result") or ()):
            payload = dict(item.get("payload") or {})
            payload["score"] = float(item.get("score") or 0.0)
            out.append(payload)
        return out

    def retrieve(self, query: str, user: dict | None, *, context: dict | None = None, top_k: int | None = None) -> dict:
        if not self.acl_check(user, context):
            return {"status": "forbidden", "chunks": [], "sources": []}
        q = str(query or "").strip()
        if not q:
            return {"status": "empty", "chunks": [], "sources": []}
        k = max(1, min(int(top_k or self.top_k), 20))
        qdrant_filter = build_qdrant_acl_filter(user, context)
        try:
            raw = self.search_fn(q, qdrant_filter, k) if self.search_fn is not None else self._search_qdrant(q, qdrant_filter, k)
        except Exception:
            return {"status": "backend_error", "chunks": [], "sources": []}
        return self.verify({"status": "answered", "chunks": raw or []}, user=user, context=context)

    def execute(self, query: str, user: dict | None, *, context: dict | None = None, top_k: int | None = None) -> dict:
        return self.retrieve(query, user, context=context, top_k=top_k)

    def verify(self, result: dict, *, user: dict | None = None, context: dict | None = None) -> dict:
        """Defense-in-depth ACL and score verification on every returned chunk."""
        if not isinstance(result, dict):
            return {"status": "backend_error", "chunks": [], "sources": []}
        if result.get("status") in ("forbidden", "backend_error"):
            return {"status": result["status"], "chunks": [], "sources": []}
        verified_chunks = []
        sources = []
        seen_ids: set[str] = set()
        for raw in result.get("chunks") or ():
            if not isinstance(raw, dict):
                continue
            if not chunk_allowed_for_user(raw, user, context):
                continue
            score = float(raw.get("score", 1.0))
            if score < self.min_score:
                continue
            excerpt = str(raw.get("excerpt") or "").strip()
            if not excerpt:
                continue
            chunk_id = str(raw.get("chunk_id") or raw.get("doc_id") or "").strip()
            if not chunk_id or chunk_id in seen_ids:
                continue
            seen_ids.add(chunk_id)
            clean = {
                "doc_id": str(raw.get("doc_id") or chunk_id),
                "chunk_id": chunk_id,
                "title": str(raw.get("title") or chunk_id),
                "section": str(raw.get("section") or ""),
                "revision": str(raw.get("revision") or ""),
                "updated": str(format_date_vn(raw.get("updated") or "")),
                "department": str(raw.get("department") or ""),
                "score": round(score, 4),
                "excerpt": excerpt[:1200],
            }
            verified_chunks.append(clean)
            sources.append({
                "id": f"doc:{chunk_id}",
                "title": clean["title"],
                "section": clean["section"],
                "revision": clean["revision"],
                "updated": clean["updated"],
                "domain": "internal_docs",
            })
        status = "answered" if verified_chunks else "empty"
        return {"status": status, "chunks": verified_chunks, "sources": sources}

    def present(self, result: dict) -> list[dict]:
        """Build deterministic display blocks for verified internal document excerpts."""
        status = (result or {}).get("status")
        chunks = (result or {}).get("chunks") or []
        source_ids = [s["id"] for s in (result or {}).get("sources") or () if isinstance(s, dict) and s.get("id")]
        if status == "forbidden":
            return [{"type": "summary", "text": "Bạn chưa được cấp quyền truy cập kho tài liệu nội bộ này.", "source_ids": []}]
        if status == "backend_error":
            return [{"type": "summary", "text": "Không thể kết nối kho tài liệu nội bộ lúc này.", "source_ids": []}]
        if not chunks:
            return [{"type": "summary", "text": "Không tìm thấy tài liệu nội bộ phù hợp trong phạm vi quyền hiện tại.", "source_ids": []}]
        lines = []
        for idx, ch in enumerate(chunks[:5], start=1):
            meta = " · ".join(p for p in (ch["section"], f"Rev {ch['revision']}" if ch["revision"] else "", ch["updated"]) if p)
            header = f"{idx}. **{ch['title']}**" + (f" ({meta})" if meta else "")
            lines.append(f"{header}\n{ch['excerpt']}")
        summary = f"Tìm thấy {len(chunks)} đoạn tài liệu nội bộ phù hợp:\n\n" + "\n\n".join(lines)
        return [{"type": "summary", "text": summary, "source_ids": source_ids}]

    def as_skill_spec(self) -> SkillSpec:
        return SkillSpec(
            name="internal_doc_rag",
            version="2026-12-15-v1",
            description="Tra cứu tài liệu nội bộ (ISO, SOP, quy định HTMP) qua Qdrant với phân quyền ACL fail-closed.",
            capabilities=("doc_search", "acl_filtered_rag", "source_citations"),
            read_only=True,
            acl_check=self.acl_check,
            retrieve=self.retrieve,
            execute=self.execute,
            verify=self.verify,
            present=self.present,
        )


DEFAULT_OPENWEBUI_KB_COLLECTION = "open-webui_knowledge"
DEFAULT_OPENWEBUI_DB_PATH = "/app/backend/data/webui.db"


def _pilot_open_skills_enabled() -> bool:
    return os.getenv("HTMP_PILOT_OPEN_SKILLS", "").strip().lower() in ("1", "true", "yes")


def resolve_openwebui_knowledge_ids(
    user: dict | None,
    *,
    db_path: str | Path = DEFAULT_OPENWEBUI_DB_PATH,
) -> list[str]:
    """Resolve Open WebUI knowledge IDs readable by `user` (fail-closed, read-only SQLite)."""
    if not isinstance(user, dict):
        return []
    user_id = str(user.get("id") or "").strip()
    user_email = str(user.get("email") or "").strip()
    role = _norm_token(user.get("role"))
    if not user_id and not user_email and role != "admin":
        return []
    path = Path(db_path)
    if not path.is_file():
        return []
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
        try:
            cur = conn.cursor()
            if role == "admin" or _pilot_open_skills_enabled():
                rows = cur.execute("SELECT id FROM knowledge ORDER BY id").fetchall()
                return [str(r[0]) for r in rows if r and r[0]]
            allowed: set[str] = set()
            for (kid,) in cur.execute("SELECT id FROM knowledge WHERE user_id = ?", (user_id,)):
                if kid:
                    allowed.add(str(kid))
            for (kid,) in cur.execute(
                """
                SELECT resource_id FROM access_grant
                WHERE resource_type = 'knowledge'
                  AND permission IN ('read', 'write')
                  AND (
                      (principal_type = 'user' AND (principal_id = ? OR principal_id = '*'))
                      OR principal_type = 'public'
                  )
                """,
                (user_id,),
            ):
                if kid:
                    allowed.add(str(kid))
            for (kid,) in cur.execute(
                """
                SELECT ag.resource_id
                FROM access_grant ag
                JOIN group_member gm ON gm.group_id = ag.principal_id
                WHERE ag.resource_type = 'knowledge'
                  AND ag.permission IN ('read', 'write')
                  AND ag.principal_type = 'group'
                  AND gm.user_id = ?
                """,
                (user_id,),
            ):
                if kid:
                    allowed.add(str(kid))
            return sorted(allowed)
        finally:
            conn.close()
    except Exception:
        return []


@dataclass
class OpenWebUIKnowledgeRAGSkill:
    """Internal Document RAG backed directly by Open WebUI's Qdrant `open-webui_knowledge` + ACL DB."""

    collection: str = DEFAULT_OPENWEBUI_KB_COLLECTION
    db_path: str = DEFAULT_OPENWEBUI_DB_PATH
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    embed_fn: Callable[[str], list[float]] | None = None
    search_fn: Callable[[str, list[str], int], list[dict]] | None = None
    top_k: int = 5
    min_score: float = 0.30

    @classmethod
    def from_env(cls) -> "OpenWebUIKnowledgeRAGSkill":
        from .semantic_retriever import encode_texts_bge_m3

        def _embed(text: str) -> list[float]:
            vecs = encode_texts_bge_m3([text])
            return vecs[0] if vecs else []

        return cls(
            collection=os.getenv("HTMP_OPENWEBUI_KB_COLLECTION", DEFAULT_OPENWEBUI_KB_COLLECTION).strip() or DEFAULT_OPENWEBUI_KB_COLLECTION,
            db_path=os.getenv("HTMP_OPENWEBUI_DB_PATH", DEFAULT_OPENWEBUI_DB_PATH).strip() or DEFAULT_OPENWEBUI_DB_PATH,
            qdrant_url=os.getenv("QDRANT_URI", "http://qdrant:6333").strip().rstrip("/"),
            qdrant_api_key=os.getenv("QDRANT_API_KEY", "").strip(),
            embed_fn=_embed,
        )

    def allowed_knowledge_ids(self, user: dict | None) -> list[str]:
        return resolve_openwebui_knowledge_ids(user, db_path=self.db_path)

    def acl_check(self, user: dict | None, _context: dict | None = None) -> bool:
        return bool(self.allowed_knowledge_ids(user))

    def _search_qdrant(self, query: str, allowed_ids: list[str], limit: int) -> list[dict]:
        if not allowed_ids or not self.embed_fn or not self.qdrant_url:
            return []
        vec = self.embed_fn(query)
        if not vec:
            return []
        import httpx

        headers = {"api-key": self.qdrant_api_key} if self.qdrant_api_key else {}
        body: dict[str, Any] = {
            "vector": vec,
            "limit": int(limit),
            "with_payload": True,
            "filter": {
                "must": [{"key": "tenant_id", "match": {"any": list(allowed_ids)}}],
            },
        }
        resp = httpx.post(
            f"{self.qdrant_url}/collections/{self.collection}/points/search",
            headers=headers,
            json=body,
            timeout=10.0,
            follow_redirects=False,
            trust_env=False,
        )
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        out = []
        for item in (resp.json().get("result") or ()):
            payload = dict(item.get("payload") or {})
            payload["score"] = float(item.get("score") or 0.0)
            out.append(payload)
        return out

    def retrieve(self, query: str, user: dict | None, *, top_k: int | None = None) -> dict:
        allowed_ids = self.allowed_knowledge_ids(user)
        if not allowed_ids:
            return {"status": "forbidden", "chunks": [], "sources": []}
        q = str(query or "").strip()
        if not q:
            return {"status": "empty", "chunks": [], "sources": []}
        k = max(1, min(int(top_k or self.top_k), 10))
        try:
            raw = self.search_fn(q, allowed_ids, k) if self.search_fn is not None else self._search_qdrant(q, allowed_ids, k)
        except Exception:
            return {"status": "backend_error", "chunks": [], "sources": []}
        return self.verify({"status": "answered", "chunks": raw or []}, allowed_ids=allowed_ids)

    def execute(self, query: str, user: dict | None, *, top_k: int | None = None) -> dict:
        return self.retrieve(query, user, top_k=top_k)

    def verify(self, result: dict, *, allowed_ids: list[str] | None = None) -> dict:
        if not isinstance(result, dict):
            return {"status": "backend_error", "chunks": [], "sources": []}
        if result.get("status") in ("forbidden", "backend_error"):
            return {"status": result["status"], "chunks": [], "sources": []}
        allowed_set = set(allowed_ids or ())
        chunks = []
        sources = []
        seen: set[str] = set()
        for idx, raw in enumerate(result.get("chunks") or ()):
            if not isinstance(raw, dict):
                continue
            tenant = str(raw.get("tenant_id") or "").strip()
            if allowed_set and tenant not in allowed_set:
                continue
            score = float(raw.get("score", 1.0))
            if score < self.min_score:
                continue
            text = str(raw.get("text") or raw.get("excerpt") or "").strip()
            if not text:
                continue
            meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
            title = str(meta.get("name") or meta.get("source") or raw.get("title") or "Tài liệu nội bộ").strip()
            file_id = str(meta.get("file_id") or title)[:36]
            page = str(meta.get("page_label") or meta.get("page") or "").strip()
            chunk_key = f"{file_id}#{page or idx}"
            if chunk_key in seen:
                continue
            seen.add(chunk_key)
            source_id = f"doc:{chunk_key}"
            chunks.append({
                "title": title,
                "page": page,
                "score": round(score, 4),
                "excerpt": text[:1000],
                "source_id": source_id,
            })
            sources.append({
                "id": source_id,
                "title": title,
                "section": f"Trang {page}" if page else "",
                "domain": "internal_docs",
            })
        return {
            "status": "answered" if chunks else "empty",
            "chunks": chunks,
            "sources": sources,
        }

    def present(self, result: dict) -> list[dict]:
        chunks = (result or {}).get("chunks") or []
        source_ids = [s["id"] for s in (result or {}).get("sources") or () if isinstance(s, dict) and s.get("id")]
        if not chunks:
            return [{"type": "summary", "text": "Không tìm thấy tài liệu nội bộ phù hợp trong phạm vi quyền hiện tại.", "source_ids": []}]
        lines = []
        for idx, ch in enumerate(chunks[:5], start=1):
            page_txt = f" (Trang {ch['page']})" if ch.get("page") else ""
            lines.append(f"{idx}. **{ch['title']}**{page_txt}\n{ch['excerpt']}")
        return [{"type": "summary", "text": "\n\n".join(lines), "source_ids": source_ids}]

    def as_skill_spec(self) -> SkillSpec:
        return SkillSpec(
            name="internal_doc_rag",
            version="2026-12-15-v2",
            description="Tra cứu kho tài liệu nội bộ HTMP trên Open WebUI (Qdrant BGE-M3) theo phân quyền Knowledge ACL.",
            capabilities=("doc_search", "openwebui_knowledge_acl", "source_citations"),
            read_only=True,
            acl_check=self.acl_check,
            retrieve=self.retrieve,
            execute=self.execute,
            verify=self.verify,
            present=self.present,
        )
