"""Extensible Skill Registry (Track A -> Architecture D) with per-role ACL.

Standardizes the skill contract (`name`, `acl_check`, `retrieve`, `execute`,
`verify`, `present`) so ERP/MES read-only is registered as the first skill and
future skills (Internal Document RAG, isolated Python/Excel sandbox, controlled
MCP/Web Search) can plug in without modifying the ERP core.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .presentation import receipt_blocks
from .validator import validate_inventory_balance_result


@dataclass(frozen=True)
class SkillSpec:
    name: str
    version: str
    description: str
    capabilities: tuple[str, ...]
    read_only: bool
    acl_check: Callable[[dict | None, dict | None], bool]
    retrieve: Callable[..., Any]
    execute: Callable[..., Any]
    verify: Callable[..., Any]
    present: Callable[..., Any]


class SkillRegistry:
    """In-process registry enforcing explicit ACL checks before skill discovery."""

    def __init__(self) -> None:
        self._skills: dict[str, SkillSpec] = {}

    def register(self, spec: SkillSpec) -> None:
        name = str(spec.name or "").strip()
        if not name:
            raise ValueError("SkillSpec.name must be non-empty")
        self._skills[name] = spec

    def get(self, name: str) -> SkillSpec | None:
        return self._skills.get(name)

    def names(self) -> tuple[str, ...]:
        return tuple(self._skills.keys())

    def list_for_user(self, user: dict | None, context: dict | None = None) -> list[SkillSpec]:
        allowed: list[SkillSpec] = []
        for spec in self._skills.values():
            try:
                if bool(spec.acl_check(user, context or {})):
                    allowed.append(spec)
            except Exception:
                continue
        return allowed


def _erp_acl_check(backend: Any, user: dict | None, _context: dict | None) -> bool:
    if backend is None:
        return bool(user)
    try:
        grant = backend.grant(user)
    except Exception:
        return False
    if not isinstance(grant, dict):
        return False
    return bool(grant.get("datasets") or grant.get("reports"))


def build_default_skill_registry(
    backend: Any = None,
    *,
    doc_rag: Any = None,
    python_sandbox: Any = None,
    web_search: Any = None,
) -> SkillRegistry:
    """Register the read-only ERP/MES skill (#1) and optional platform skills (#2 RAG, #3 Sandbox, #4 Web)."""
    registry = SkillRegistry()
    registry.register(
        SkillSpec(
            name="erp_mes_readonly",
            version="2026-12-15-v1",
            description="Tra cứu chỉ đọc ERP/MES HTMP theo 69 hợp đồng semantic và 65 báo cáo được cấp quyền.",
            capabilities=("semantic_query", "semantic_join", "curated_reports", "rich_ui_export"),
            read_only=True,
            acl_check=lambda user, ctx: _erp_acl_check(backend, user, ctx),
            retrieve=(lambda *args, **kwargs: backend.retrieve(*args, **kwargs)) if backend is not None else (lambda *a, **k: {}),
            execute=(lambda *args, **kwargs: backend.execute(*args, **kwargs)) if backend is not None else (lambda *a, **k: {}),
            verify=validate_inventory_balance_result,
            present=receipt_blocks,
        )
    )
    if doc_rag is not None:
        registry.register(doc_rag.as_skill_spec() if hasattr(doc_rag, "as_skill_spec") else doc_rag)
    if python_sandbox is not None:
        registry.register(python_sandbox.as_skill_spec() if hasattr(python_sandbox, "as_skill_spec") else python_sandbox)
    if web_search is not None:
        registry.register(web_search.as_skill_spec() if hasattr(web_search, "as_skill_spec") else web_search)
    return registry


def build_platform_skill_registry(
    backend: Any = None,
    *,
    doc_rag: Any = None,
    python_sandbox: Any = None,
    web_search: Any = None,
) -> SkillRegistry:
    """Build the full SkillRegistry with ERP/MES (#1), Internal Doc RAG (#2), Python Sandbox (#3), and Web Search (#4)."""
    from .doc_rag_skill import OpenWebUIKnowledgeRAGSkill
    from .python_sandbox_skill import PythonAnalysisSandboxSkill
    from .web_search_skill import WebSearchSkill

    return build_default_skill_registry(
        backend=backend,
        doc_rag=doc_rag if doc_rag is not None else OpenWebUIKnowledgeRAGSkill.from_env(),
        python_sandbox=python_sandbox if python_sandbox is not None else PythonAnalysisSandboxSkill(),
        web_search=web_search if web_search is not None else WebSearchSkill.from_env(),
    )
