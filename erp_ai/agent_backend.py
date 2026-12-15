"""Explicit allowlist retrieval and parameterized, scoped report execution."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any
from .doc_rag_skill import OpenWebUIKnowledgeRAGSkill
from .python_sandbox_skill import PythonAnalysisSandboxSkill
from .validator import validate_inventory_balance_result
from .web_search_skill import WebSearchSkill
from .context_hints import _norm as _norm_hint_text, extract_context_hints, resolve_turn_context, score_datasets
from .semantic_catalog import CANONICAL_JOIN_ENTITIES
from .semantic_executor import execute_joined_plan, execute_plan
from .semantic_model import load_erp_config
from .semantic_normalizer import _iter_leaf_filters, normalize_joined_plan, normalize_semantic_plan, parse_plan_arguments
from .semantic_query import MAX_OR_BRANCHES, MIN_OR_BRANCHES, PlanError, _VN_DST, _VN_SRC, compile_filter_clauses, identifier
from .semantic_request import _LATEST_CUE, explicit_code_filters, explicit_named_filter_group, requested_projection
from .semantic_retriever import _tokenize, has_word_cue, normalize_text, rank_datasets


def tokens(value):
    value = unicodedata.normalize("NFD", value.lower().replace("đ", "d"))
    return set(re.findall(r"[a-z0-9_]+", "".join(c for c in value if not unicodedata.combining(c))))


def spec(name, description, fields, optional=()):
    props = {k: {"type": "string"} for k in list(fields) + list(optional)}
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": list(fields),
                "additionalProperties": False,
            },
        },
    }


def _semantic_filters_schema() -> dict:
    leaf = {
        "type": "object",
        "properties": {
            "field": {"type": "string"},
            "op": {"type": "string", "enum": ["eq", "gte", "lte", "contains", "in"]},
            "value": {"description": "Giá trị lọc (với op='in', dùng chuỗi ngăn cách bởi dấu phẩy hoặc mảng)."},
        },
        "required": ["field", "op", "value"],
        "additionalProperties": False,
    }
    return {
        "type": "array",
        "description": (
            "Danh sách điều kiện lọc ghép AND; nếu cần điều kiện HOẶC giữa các trường/giá trị, "
            "dùng phần tử {\"any\": [{\"field\":\"...\",\"op\":\"eq\",\"value\":\"...\"}, ...]}."
        ),
        "items": {
            "type": "object",
            "properties": {
                "field": {"type": "string"},
                "op": {"type": "string", "enum": ["eq", "gte", "lte", "contains", "in"]},
                "value": {"description": "Giá trị lọc (với op='in', dùng chuỗi ngăn cách bởi dấu phẩy hoặc mảng)."},
                "any": {
                    "type": "array",
                    "items": leaf,
                    "minItems": MIN_OR_BRANCHES,
                    "maxItems": MAX_OR_BRANCHES,
                    "description": "Nhóm HOẶC chỉ chứa điều kiện đơn trên trường văn bản.",
                },
            },
        },
    }


STRUCTURED_SEMANTIC_SPEC = {
    "type": "function",
    "function": {
        "name": "query_semantic_plan",
        "description": (
            "Chạy truy vấn tổng hợp/thống kê/xếp hạng trên tập dữ liệu semantic đã duyệt. "
            "Truyền trực tiếp các trường dataset, dimensions, metrics, filters, order_by, limit."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "dataset": {"type": "string"},
                "dimensions": {"type": "array", "items": {"type": "string"}},
                "metrics": {"type": "array", "items": {"type": "string"}},
                "filters": _semantic_filters_schema(),
                "order_by": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "field": {"type": "string"},
                            "direction": {"type": "string", "enum": ["asc", "desc"]},
                        },
                        "required": ["field", "direction"],
                    },
                },
                "limit": {"type": "integer"},
            },
            "required": ["dataset", "metrics"],
            "additionalProperties": False,
        },
    },
}


def _semantic_leg_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "dataset": {"type": "string"},
            "dimensions": {"type": "array", "items": {"type": "string"}},
            "metrics": {"type": "array", "items": {"type": "string"}},
            "filters": _semantic_filters_schema(),
            "order_by": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "field": {"type": "string"},
                        "direction": {"type": "string", "enum": ["asc", "desc"]},
                    },
                    "required": ["field", "direction"],
                },
            },
            "limit": {"type": "integer"},
        },
        "required": ["dataset", "metrics"],
        "additionalProperties": False,
    }


STRUCTURED_SEMANTIC_JOIN_SPEC = {
    "type": "function",
    "function": {
        "name": "query_semantic_join",
        "description": (
            "Ghép nối an toàn 2 hoặc 3 tập dữ liệu semantic có chung khóa thực thể trong `available_joins` "
            "(tổng hợp từng vế trước rồi nối theo `join_on`, tránh nhân bản dòng). "
            "Dùng khi câu hỏi đòi hỏi kết hợp chỉ tiêu từ 2-3 dataset (truyền vế thứ 3 vào `extra_legs` nếu cần). "
            "Với Top N kèm chỉ tiêu bổ sung, dùng chỉ tiêu xếp hạng ở left, chọn LEFT JOIN, "
            "nhóm mỗi vế chỉ theo join_on và đặt thứ tự cùng giới hạn ở ngoài."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "left": _semantic_leg_schema(),
                "right": _semantic_leg_schema(),
                "extra_legs": {
                    "type": "array",
                    "maxItems": 1,
                    "items": _semantic_leg_schema(),
                    "description": "Tùy chọn tối đa 1 tập dữ liệu thứ 3 có chung khóa `join_on` để đối chiếu 3 chiều.",
                },
                "join_on": {"type": "string"},
                "join_type": {"type": "string", "enum": ["left", "inner"]},
                "order_by": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "field": {"type": "string"},
                            "direction": {"type": "string", "enum": ["asc", "desc"]},
                        },
                        "required": ["field", "direction"],
                    },
                },
                "limit": {"type": "integer"},
            },
            "required": ["left", "right", "join_on"],
            "additionalProperties": False,
        },
    },
}

BASE_SPECS = [
    spec("search_semantic_datasets", "Danh sách tập dữ liệu tổng hợp đã duyệt và được cấp quyền (truyền tùy chọn query để lọc và lấy đủ trường của dataset phù hợp)", [], optional=["query"]),
    STRUCTURED_SEMANTIC_SPEC,
    STRUCTURED_SEMANTIC_JOIN_SPEC,
    spec("search_knowledge", "Tìm tri thức nghiệp vụ có nguồn và trạng thái hiệu lực", ["query"]),
    spec("search_internal_docs", "Tra cứu tài liệu nội bộ HTMP (quy trình ISO, SOP, hướng dẫn công việc, quy định phòng ban) trong kho Kiến thức theo phân quyền người dùng", ["query"]),
    spec("run_python_analysis", "Chạy phép tính phân tích định lượng xác định (tỷ lệ %, Pareto, so sánh kỳ, thống kê) bằng Python cô lập trên dữ liệu bảng ERP/MES đã truy vấn trong lượt này. Biến `tables` chứa sẵn các bảng đã xác minh (khóa `t0`, `t1`, ... và tên dataset/report); gán kết quả vào `summary`, `result` và tùy chọn `rows` (list dict).", ["code"]),
    spec("web_search", "Tìm kiếm thông tin mới nhất trên Internet (kiến thức sau 2024, tỷ giá, quy định pháp luật, kỹ thuật bên ngoài) qua SearXNG tự host. Không truyền dữ liệu mật hay mã chứng từ nội bộ vào query.", ["query"]),
]

_DEFAULT_STATUS_MESSAGES = {
    "search_semantic_datasets": "Đang tìm tập dữ liệu phân tích ERP/MES...",
    "query_semantic_plan": "Đang tổng hợp dữ liệu ERP/MES...",
    "query_semantic_join": "Đang đối chiếu và ghép dữ liệu ERP/MES...",
    "search_knowledge": "Đang tra cứu tài liệu nghiệp vụ...",
    "search_internal_docs": "Đang tra cứu tài liệu nội bộ HTMP...",
    "run_python_analysis": "Đang chạy phân tích định lượng trong sandbox Python cô lập...",
    "web_search": "Đang tìm kiếm thông tin trên Internet qua SearXNG...",
}


def _spec_from_report(report: dict) -> dict | None:
    tool_name = report.get("tool_name")
    param_schema = report.get("param_schema")
    if not isinstance(tool_name, str) or not tool_name or not isinstance(param_schema, dict):
        return None
    required = [k for k, v in param_schema.items() if isinstance(v, dict) and v.get("required", True)]
    optional = [k for k, v in param_schema.items() if isinstance(v, dict) and not v.get("required", True)]
    description = report.get("tool_description") or report.get("title") or report.get("id") or tool_name
    return spec(tool_name, description, required, optional)


class ReportBackend:
    specs = list(BASE_SPECS)
    names = {s["function"]["name"] for s in BASE_SPECS}

    def __init__(self, root, config, grants, db, *, doc_rag=None, python_sandbox=None, web_search=None):
        self.root = Path(root).resolve()
        self.config, self.grants, self.db = config, grants, db
        self.doc_rag = doc_rag if doc_rag is not None else OpenWebUIKnowledgeRAGSkill.from_env()
        self.python_sandbox = python_sandbox if python_sandbox is not None else PythonAnalysisSandboxSkill()
        self.web_search = web_search if web_search is not None else WebSearchSkill.from_env()
        explicit_grant_datasets = {
            dataset for dataset, contract in config.get("semantic_contracts", {}).items()
            if isinstance(contract, dict) and contract.get("requires_explicit_grant") is True
        }
        wildcard = self.grants.get("*")
        if (isinstance(wildcard, dict) and explicit_grant_datasets
                and isinstance(wildcard.get("semantic_datasets"), (list, tuple))):
            self.grants = {
                **self.grants,
                "*": {
                    **wildcard,
                    "semantic_datasets": [
                        dataset for dataset in wildcard.get("semantic_datasets", [])
                        if dataset not in explicit_grant_datasets
                    ],
                },
            }
        self.reports = {r["id"]: r for r in config.get("reports", [])}
        self._report_by_tool: dict[str, str] = {}
        report_specs = []
        for report in config.get("reports", []):
            tool_name = report.get("tool_name")
            if isinstance(tool_name, str) and tool_name:
                self._report_by_tool[tool_name] = report["id"]
            tool_spec = _spec_from_report(report)
            if tool_spec:
                report_specs.append(tool_spec)
        self.specs = list(BASE_SPECS) + report_specs
        self.names = {s["function"]["name"] for s in self.specs}

    @classmethod
    def from_root(cls, root, grants, db):
        """Construct ReportBackend loading unified config + Entity-Fact semantic model."""
        return cls(root, load_erp_config(root), grants, db)

    def grant(self, user):
        # user is injected by the server, not accepted in tool arguments.
        if not isinstance(user, dict):
            return {}
        value = self.grants.get(str(user.get("id", "")))
        if not value and user.get("email"):
            value = self.grants.get(str(user.get("email", "")).lower())
        if not value and "*" in self.grants:
            value = self.grants["*"]
        value = value or {}
        if not isinstance(value, dict) or type(value.get("erp_user_id")) is not int or value["erp_user_id"] <= 0:
            return {}
        return value

    def authorized(self, user):
        return bool(self.grant(user).get("reports") or self.grant(user).get("semantic_datasets"))

    def allowed(self, user):
        grant = self.grant(user)
        shared = grant is self.grants.get("*")
        return {
            key: report for key, report in self.reports.items()
            if key in grant.get("reports", [])
            and not (shared and report.get("requires_explicit_grant"))
        }

    def report_for_tool(self, name, user):
        return self.allowed(user).get(self._report_by_tool.get(name))

    def read(self, relative):
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or path.stat().st_size > 200000:
            raise ValueError("invalid configured asset")
        return path.read_text()

    def status_message(self, name: str) -> str:
        report_id = self._report_by_tool.get(name)
        if report_id and report_id in self.reports:
            msg = self.reports[report_id].get("status_message")
            if isinstance(msg, str) and msg.strip():
                return msg
        return _DEFAULT_STATUS_MESSAGES.get(name, f"Đang tra cứu {name}...")

    def missing_args_hint(self, name: str) -> str:
        report_id = self._report_by_tool.get(name)
        if report_id and report_id in self.reports:
            custom_hint = self.reports[report_id].get("missing_args_hint")
            if isinstance(custom_hint, str) and custom_hint.strip():
                return custom_hint
        spec_def = next((s for s in self.specs if s["function"]["name"] == name), None)
        if spec_def:
            required = spec_def["function"]["parameters"].get("required") or []
            if required:
                return f"Tool {name} yêu cầu đủ các tham số hợp lệ: {', '.join(required)}."
        contracts = self.config.get("semantic_contracts") or {}
        ds_candidate = name.removeprefix("query_") if isinstance(name, str) else ""
        if ds_candidate in contracts or name in contracts:
            ds_id = ds_candidate if ds_candidate in contracts else name
            return (
                f"Tool '{name}' không tồn tại. '{ds_id}' là tên dataset semantic — "
                f"HÃY GỌI `query_semantic_plan` với `dataset='{ds_id}'`."
            )
        return ""

    def is_direct_render(self, name: str) -> bool:
        report_id = self._report_by_tool.get(name)
        return bool(report_id and report_id in self.reports and self.reports[report_id].get("direct_render"))

    def person_lookup_tool(self) -> str:
        for report in self.reports.values():
            if report.get("person_lookup") and isinstance(report.get("tool_name"), str):
                return report["tool_name"]
        return ""

    def schema(self, report):
        result = {k: report[k] for k in ("id", "title", "tables", "join", "fields", "validation")}
        # The manifest is metadata, not an authorization grant or executable SQL.
        # Include only fields already exposed by the independently granted report.
        try:
            manifest = json.loads(self.read(report["manifest"]))
            if not isinstance(manifest, dict):
                raise ValueError("invalid manifest")
            fields = set(report["fields"])
            columns = manifest.get("columns", [])
            inputs = manifest.get("inputs", {})
            output = manifest.get("output", {})
            filters = inputs.get("filters", []) if isinstance(inputs, dict) else []
            metrics = output.get("metrics", []) if isinstance(output, dict) else []
            if not all(isinstance(v, list) for v in (columns, filters, metrics, manifest.get("match_phrases", []))):
                raise ValueError("invalid semantic metadata")
            result["semantic_metadata"] = {
                "phrases": [v for v in manifest.get("match_phrases", []) if isinstance(v, str)][:30],
                "columns": [{k: col[k] for k in ("field", "label", "aliases") if k in col}
                            for col in columns if isinstance(col, dict) and col.get("field") in fields],
                "filters": [{k: f[k] for k in ("parameter", "column", "aliases", "value_type") if k in f}
                            for f in filters if isinstance(f, dict) and f.get("column") in fields],
                "metrics": [m for m in metrics if isinstance(m, str) and m in fields],
                "manifest_validation": manifest.get("validation", {}),
                "provenance": report["manifest"],
                "notice": "Metadata chưa xác minh không phải bằng chứng dữ liệu hoặc công thức đã duyệt.",
            }
        except (OSError, ValueError, TypeError, KeyError):
            # Missing or invalid metadata must not turn into an inferred definition.
            result["semantic_metadata"] = {"status": "unavailable"}
        return result

    def semantic_datasets_for(self, user, *, include_cues: bool = True, allowed_override: set[str] | None = None):
        contracts = self.config.get("semantic_contracts", {})
        allowed = allowed_override if allowed_override is not None else set(self.grant(user).get("semantic_datasets", []))
        datasets = []
        for key in sorted(allowed):
            contract = contracts.get(key, {})
            if not isinstance(contract, dict) or contract.get("status") != "approved" or contract.get("scope") not in ("erp_user_view", "sales_orders_scoped_v1", "curated_scoped_subquery"):
                continue
            unit_reqs = {
                m: md["unit_dimension"]
                for m, md in contract.get("metrics", {}).items()
                if isinstance(md, dict) and md.get("unit_dimension")
            }
            item = {
                "id": key,
                "version": contract.get("version"),
                "dimensions": sorted(contract.get("dimensions", {})),
                "metrics": sorted(contract.get("metrics", {})),
                "filters": sorted(contract.get("filters", {})),
                "require_bounded_date": contract.get("require_bounded_date", True),
            }
            if contract.get("title"):
                item["title"] = contract["title"]
            if contract.get("max_date_span_days") and int(contract["max_date_span_days"]) < 366:
                item["max_date_span_days"] = int(contract["max_date_span_days"])
            if contract.get("notes"):
                item["notes"] = contract["notes"]
            if contract.get("document_key_filters"):
                item["document_key_filters"] = contract["document_key_filters"]
            if contract.get("latest_lookup_filters"):
                item["latest_lookup_filters"] = contract["latest_lookup_filters"]
            if unit_reqs:
                item["unit_requirements"] = unit_reqs
            if include_cues:
                if contract.get("cues"):
                    item["cues"] = contract["cues"]
                if contract.get("secondary_cues"):
                    item["secondary_cues"] = contract["secondary_cues"]
                if contract.get("grain_cues"):
                    item["grain_cues"] = contract["grain_cues"]
                if contract.get("retrieval_role"):
                    item["retrieval_role"] = contract["retrieval_role"]
            datasets.append(item)
        return datasets

    @staticmethod
    def _cue_match_score(text: str, text_tokens: set[str], cue: str) -> tuple[int, int]:
        """Score a report cue against normalized text: (tier, specificity_tokens).

        Tier 2 = exact word/substring match; tier 1 = all >=2 content tokens of a
        multi-word cue appear in text_tokens (order- and filler-tolerant); 0 = no match.
        """
        if not cue:
            return (0, 0)
        exact = has_word_cue(text, cue) if len(cue) <= 4 else (has_word_cue(text, cue) or (" " in cue and cue in text))
        cue_tokens = {
            tok for tok in _tokenize(cue, include_bigrams=False, drop_stopwords=True)
            if tok != "bang"
        }
        if exact:
            return (2, max(len(cue_tokens), 1))
        if " " in cue and len(cue_tokens) >= 3 and cue_tokens <= text_tokens:
            return (1, len(cue_tokens))
        return (0, 0)

    def _scored_lookup_tools(
        self,
        question: str,
        history,
        reports_iter,
        *,
        include_retired_fallback: bool = False,
        prior_state: dict | None = None,
    ) -> tuple[set[str], set[str], dict[str, tuple[int, int]]]:
        core_names: set[str] = set()
        retired_when_semantic: set[str] = set()
        selected_scores: dict[str, tuple[int, int]] = {}
        turn_ctx = resolve_turn_context(question, history, prior_state=prior_state)
        text = _norm_hint_text(" ".join([*turn_ctx["topic_history"], question]))
        text_tokens = set(_tokenize(text, include_bigrams=False, drop_stopwords=True))
        detected_keys = set(turn_ctx["detected_entities"])
        q_tokens_all = _tokenize(question or "", include_bigrams=True, drop_stopwords=True)
        q_uni = {t for t in q_tokens_all if "_" not in t}
        q_bi = {t for t in q_tokens_all if "_" in t}

        for report in reports_iter:
            tool_name = report.get("tool_name")
            if not tool_name:
                continue
            if report.get("core_tool"):
                core_names.add(tool_name)
            if report.get("retired_when_semantic"):
                retired_when_semantic.add(tool_name)
            req_entities = report.get("require_detected_entities") or ()
            if req_entities and not all(ent in detected_keys for ent in req_entities):
                continue
            cues = report.get("cues") or ()
            exclude_cues = report.get("exclude_cues") or ()
            best_score = max(
                (self._cue_match_score(text, text_tokens, cue) for cue in cues),
                default=(0, 0),
            )
            excluded = any(
                has_word_cue(text, cue) if len(cue) <= 4 else (has_word_cue(text, cue) or (" " in cue and cue in text))
                for cue in exclude_cues
            )
            allow_metadata_match = (
                not report.get("require_cue_match")
                and (include_retired_fallback or not report.get("retired_when_semantic"))
            )
            if best_score[0] == 0 and not excluded and allow_metadata_match and q_uni:
                meta_text = f"{report.get('title', '')} {report.get('tool_description', '')}"
                r_tokens_all = _tokenize(meta_text, include_bigrams=True, drop_stopwords=True)
                r_uni = {t for t in r_tokens_all if "_" not in t}
                r_bi = {t for t in r_tokens_all if "_" in t}
                shared_uni = q_uni & r_uni
                shared_bi = q_bi & r_bi
                if len(shared_uni) >= 2 and (len(shared_bi) >= 1 or len(shared_uni) >= 3):
                    best_score = (1, len(shared_uni))
            if best_score[0] > 0 and not excluded:
                prev = selected_scores.get(tool_name)
                if prev is None or best_score > prev:
                    selected_scores[tool_name] = best_score
        return core_names, retired_when_semantic, selected_scores

    def _selected_lookup_tools(
        self,
        question: str,
        history,
        reports_iter,
        *,
        include_retired_fallback: bool = False,
        prior_state: dict | None = None,
    ) -> tuple[set[str], set[str], set[str]]:
        core_names, retired_when_semantic, selected_scores = self._scored_lookup_tools(
            question,
            history,
            reports_iter,
            include_retired_fallback=include_retired_fallback,
            prior_state=prior_state,
        )
        return core_names, retired_when_semantic, set(selected_scores)

    def _is_out_of_scope_semantic_query(
        self,
        query: str,
        history,
        user,
        scoring_datasets: list[dict],
        contracts: dict,
        allowed_reports: dict,
    ) -> bool:
        """Detect when a restricted role clearly asks for a semantic domain outside its grant."""
        if not query or not scoring_datasets:
            return False
        all_ids = {
            k for k, c in contracts.items()
            if isinstance(c, dict) and c.get("status") == "approved"
            and c.get("scope") in ("erp_user_view", "sales_orders_scoped_v1", "curated_scoped_subquery")
        }
        allowed_ids = {ds["id"] for ds in scoring_datasets}
        if not (all_ids - allowed_ids):
            return False
        domain_reports = [r for r in allowed_reports.values() if not r.get("core_tool")]
        _, _, matched_reports = self._selected_lookup_tools(
            query, history, domain_reports, include_retired_fallback=False,
        )
        if matched_reports:
            return False
        all_datasets = self.semantic_datasets_for(user, include_cues=True, allowed_override=all_ids)
        ranked_all = rank_datasets(
            query,
            datasets=all_datasets,
            contracts=contracts,
            field_catalog=self.config.get("field_catalog"),
            vector_hits=(),
        )
        if not ranked_all:
            return False
        best_all_score, best_all_ds = ranked_all[0]
        if best_all_ds["id"] in allowed_ids:
            return False
        best_allowed_score = next((score for score, ds in ranked_all if ds["id"] in allowed_ids), 0.0)
        return best_all_score >= max(10.0, best_allowed_score * 2.5)

    def retrieve(self, query, user, history=(), *, prior_state=None):
        terms, allowed = tokens(query), self.allowed(user)
        candidates = [self.schema(r) for r in allowed.values()]
        scored = [(len(terms & tokens(json.dumps(s, ensure_ascii=False))), s) for s in candidates]
        schemas = [s for score, s in sorted(scored, key=lambda x: -x[0]) if score][:3]
        matches = []
        for doc in self.config.get("knowledge", []):
            if doc["report_id"] not in allowed:
                continue
            body = self.read(doc["path"])
            revision = hashlib.sha256(body.encode()).hexdigest()[:16]
            for i, chunk in enumerate(re.split(r"(?m)(?=^## )", body)):
                score = len(terms & tokens(chunk))
                if score:
                    source = dict(doc, id=f"knowledge:{revision}:{i}", revision=revision,
                                  section=chunk.splitlines()[0], excerpt=chunk[:1800])
                    matches.append((score, source))
        matches.sort(key=lambda x: (x[1]["status"] == "current", x[0]), reverse=True)
        selected = [s for _, s in matches[:3]]
        # Metadata declares known conflicts. Never infer that newest means correct.
        conflicts = sorted({s["conflict_group"] for _, s in matches if s.get("conflict_group")})
        result = {"schemas": schemas, "sources": selected, "conflicts": conflicts}
        semantic_datasets = self.semantic_datasets_for(user, include_cues=False)
        scoring_datasets = self.semantic_datasets_for(user, include_cues=True)
        contracts = self.config.get("semantic_contracts", {})
        named_filters = {
            ds["id"]: filters
            for ds in semantic_datasets
            if (filters := explicit_named_filter_group(query, contracts[ds["id"]]))
        }
        hints = extract_context_hints(
            query,
            history=() if named_filters else history,
            datasets=scoring_datasets,
            person_cues=self.config.get("person_cues"),
            person_lookup_tool=self.person_lookup_tool(),
            contracts=contracts,
            prior_state=None if named_filters else prior_state,
        )
        if named_filters:
            hints["requested_filters_by_dataset"] = named_filters
        if hints:
            result["context_hints"] = hints
        out_of_scope = not named_filters and self._is_out_of_scope_semantic_query(
            query, history, user, scoring_datasets, contracts, allowed,
        )
        if out_of_scope:
            hints["recommended_datasets"] = []
            hints.pop("available_joins", None)
            hints["permission_scope_warning"] = (
                "Yêu cầu tra cứu thuộc phân hệ hoặc tập dữ liệu ngoài phạm vi phân quyền của tài khoản hiện tại. "
                "KHÔNG thay thế bằng tập dữ liệu khác; hãy từ chối rõ ràng với \"source_ids\": []."
            )
            result["semantic_datasets"] = []
        elif semantic_datasets:
            if len(semantic_datasets) <= 16:
                result["semantic_datasets"] = semantic_datasets
            else:
                rec_ids = list(named_filters)
                rec_ids.extend(d["id"] for d in hints.get("recommended_datasets", []) if d["id"] not in named_filters)
                rec_ids = rec_ids[:6]
                ds_by_id = {ds["id"]: ds for ds in semantic_datasets}
                if rec_ids:
                    result["semantic_datasets"] = [ds_by_id[i] for i in rec_ids if i in ds_by_id]
                result["other_datasets"] = [
                    f"{ds['id']}: {ds.get('title', ds['id'])}"
                    for ds in semantic_datasets
                    if ds["id"] not in rec_ids
                ]
        contract_projections = {}
        for dataset in result.get("semantic_datasets", []):
            key = dataset["id"]
            dimensions, metrics = requested_projection(query, [contracts[key]], self.config.get("field_catalog") or {})
            if dimensions or metrics:
                contract_projections[key] = {"dimensions": sorted(dimensions), "metrics": sorted(metrics)}
        if contract_projections:
            hints["requested_projection_by_dataset"] = contract_projections
        return result

    def _wants_cross_dataset_join(self, question: str, history=(), user=None, *, seed=None) -> bool:
        if not question:
            return False
        if isinstance(seed, dict) and isinstance(seed.get("context_hints"), dict):
            return bool(seed["context_hints"].get("available_joins"))
        scoring = self.semantic_datasets_for(user, include_cues=True) if user is not None else []
        if len(scoring) < 2:
            return False
        hints = extract_context_hints(
            question,
            history=history,
            datasets=scoring,
            contracts=self.config.get("semantic_contracts", {}),
        )
        return bool(hints.get("available_joins"))

    def model_specs(self, question="", history=(), user=None, *, prior_state=None, seed=None):
        """Return a pruned, typed tool subset tailored to grants and config cues."""
        grant = self.grant(user) if user is not None else {}
        has_semantic = bool(grant.get("semantic_datasets"))
        has_reports = bool(grant.get("reports"))
        allow_semantic = has_semantic if user is not None else True
        allow_internal_docs = bool(user is not None and self.doc_rag is not None and self.doc_rag.acl_check(user))
        allow_python = bool(user is not None and self.python_sandbox is not None and self.python_sandbox.acl_check(user))
        allow_web = bool(user is not None and self.web_search is not None and self.web_search.acl_check(user))
        include_join = has_semantic and self._wants_cross_dataset_join(question, history=history, user=user, seed=seed)
        if has_semantic and not has_reports:
            base = [s for s in self.specs if s["function"]["name"] == "search_semantic_datasets"] + [STRUCTURED_SEMANTIC_SPEC]
            if include_join:
                base.append(STRUCTURED_SEMANTIC_JOIN_SPEC)
            if allow_internal_docs:
                base.extend(s for s in self.specs if s["function"]["name"] == "search_internal_docs")
            if allow_python:
                base.extend(s for s in self.specs if s["function"]["name"] == "run_python_analysis")
            if allow_web:
                base.extend(s for s in self.specs if s["function"]["name"] == "web_search")
            return base

        active_reports = self.allowed(user).values() if user is not None else self.reports.values()
        report_cores, retired_reports, selected_lookups = self._selected_lookup_tools(
            question, history, active_reports, include_retired_fallback=not allow_semantic,
            prior_state=prior_state,
        )
        core_names = {"search_knowledge"} | report_cores
        if allow_semantic:
            core_names.add("search_semantic_datasets")
        if allow_internal_docs:
            core_names.add("search_internal_docs")
        if allow_python:
            core_names.add("run_python_analysis")
        if allow_web:
            core_names.add("web_search")
        retired_when_semantic = retired_reports

        out = []
        for s in self.specs:
            name = s["function"]["name"]
            if name == "query_semantic_plan":
                if allow_semantic:
                    out.append(STRUCTURED_SEMANTIC_SPEC)
            elif name == "query_semantic_join":
                if include_join:
                    out.append(STRUCTURED_SEMANTIC_JOIN_SPEC)
            elif name in core_names:
                out.append(s)
            elif allow_semantic and name in retired_when_semantic:
                continue
            elif name in selected_lookups:
                out.append(s)
        return out

    def validate(self, name, args):
        if name == "query_semantic_join":
            if not isinstance(args, dict):
                raise ValueError("arguments")
            allowed_keys = {"left", "right", "extra_legs", "join_on", "join_type", "order_by", "limit"}
            if not {"left", "right", "join_on"}.issubset(set(args)) or not set(args).issubset(allowed_keys):
                raise ValueError("arguments")
            if not isinstance(args.get("left"), dict) or not isinstance(args.get("right"), dict):
                raise ValueError("arguments")
            if "extra_legs" in args and args["extra_legs"] is not None:
                extra = args["extra_legs"]
                if not isinstance(extra, list) or len(extra) > 1 or any(not isinstance(x, dict) for x in extra):
                    raise ValueError("arguments")
            if not isinstance(args.get("join_on"), str) or not args["join_on"].strip():
                raise ValueError("arguments")
            return
        if name == "query_semantic_plan":
            if not isinstance(args, dict):
                raise ValueError("arguments")
            if "plan_json" in args:
                if len(args) != 1 or not isinstance(args["plan_json"], (str, dict)):
                    raise ValueError("arguments")
                if isinstance(args["plan_json"], str) and (not args["plan_json"].strip() or len(args["plan_json"]) > 2000):
                    raise ValueError("arguments")
                return
            allowed_keys = {"dataset", "dimensions", "metrics", "filters", "order_by", "limit"}
            if "dataset" not in args or not set(args).issubset(allowed_keys):
                raise ValueError("arguments")
            if not isinstance(args.get("dataset"), str) or not args["dataset"].strip():
                raise ValueError("arguments")
            return
        param_def = next(s["function"]["parameters"] for s in self.specs if s["function"]["name"] == name)
        fields, all_props = param_def["required"], set(param_def["properties"])
        if not isinstance(args, dict) or not set(fields).issubset(set(args)) or not set(args).issubset(all_props):
            raise ValueError("arguments")

        report_id = self._report_by_tool.get(name)
        report = self.reports.get(report_id, {}) if report_id else {}
        param_schema = report.get("param_schema") or {}
        for key, value in args.items():
            max_len = int((param_schema.get(key) or {}).get("max_len", 500))
            if not isinstance(value, str) or not value.strip() or len(value) > max_len:
                raise ValueError("arguments")

        for key, rule in param_schema.items():
            if key not in args or not isinstance(rule, dict):
                continue
            val = args[key]
            kind = rule.get("type")
            if kind == "date":
                date.fromisoformat(val)
            elif kind == "identifier":
                if not re.fullmatch(r"[\w./-]{1,64}", val):
                    raise ValueError("filters")
        if "date_from" in args and "date_to" in args:
            start, end = date.fromisoformat(args["date_from"]), date.fromisoformat(args["date_to"])
            max_span = int(report.get("max_date_span_days", 62))
            if not 0 <= (end - start).days <= max_span:
                raise ValueError("filters")
            if report.get("require_same_calendar_year") and (start.year != end.year or end > date.today()):
                raise ValueError("filters")

    async def _probe_distinct_filter_values(self, contract: dict, plan: dict, erp_user_id: int, limits, *, question: str = "") -> str:
        """Probe actual distinct values in DB under RLS and active business filters when a text filter returns 0 rows."""
        if not isinstance(contract, dict) or contract.get("scope") != "curated_scoped_subquery":
            return ""
        source_sql = contract.get("source_sql")
        user_param_count = contract.get("user_param_count", 1)
        if not isinstance(source_sql, str) or not source_sql.strip() or type(user_param_count) is not int or user_param_count < 0:
            return ""
        fdefs = contract.get("filters") or {}
        plan_filters = plan.get("filters") or []
        if not isinstance(plan_filters, list):
            return ""

        text_candidates: list[tuple[str, str, str]] = []
        used_fields: set[str] = {
            f.get("field")
            for f in _iter_leaf_filters(plan_filters)
            if isinstance(f.get("field"), str)
        }
        for item in plan_filters:
            if not isinstance(item, dict) or "field" not in item:
                continue
            fname, val = item.get("field"), item.get("value")
            fdef = fdefs.get(fname)
            if isinstance(fdef, dict) and fdef.get("type") == "text":
                if isinstance(val, str) and val.strip():
                    text_candidates.append((fname, fdef["column"], val.strip()))
                elif isinstance(val, (list, tuple)):
                    first_str = next((str(v).strip() for v in val if isinstance(v, str) and v.strip()), "")
                    if first_str:
                        text_candidates.append((fname, fdef["column"], first_str))

        ordered_candidates = [c for c in text_candidates if c[0] not in ("unit", "currency")]
        if not ordered_candidates and text_candidates:
            ordered_candidates = text_candidates[:1]
        if not ordered_candidates:
            return ""

        field_catalog = self.config.get("field_catalog") or {}
        explicit_roles = explicit_code_filters(question, contract, field_catalog) if question else {}
        fallback_hint = ""
        for fname, col_name, fval in ordered_candidates[:3]:
            other_filters = [
                item for item in plan_filters
                if isinstance(item, dict) and (
                    ("field" in item and item.get("field") != fname)
                    or (isinstance(item.get("any"), list) and all(
                        isinstance(b, dict) and b.get("field") != fname for b in item["any"]
                    ))
                )
            ]
            try:
                scope_where, scope_params, date_bounds = compile_filter_clauses(other_filters, fdefs)
            except PlanError:
                continue
            if contract.get("require_bounded_date", True) and not date_bounds:
                return ""

            col_ident = identifier(col_name)
            norm_val = normalize_text(fval)
            order_params: list = []
            if norm_val:
                order_expr = (
                    f"(CASE WHEN strpos(lower(translate(coalesce({col_ident}::text, ''), '{_VN_SRC}', '{_VN_DST}')), %s) > 0 "
                    f"THEN 0 ELSE 1 END), 1"
                )
                order_params.append(norm_val)
            else:
                order_expr = "1"

            # Never suggest switching away from an entity column whose role was explicitly stated in the question.
            cand_fields = [] if fname in explicit_roles else [
                (cand_name, fdefs[cand_name]["column"])
                for cand_name in CANONICAL_JOIN_ENTITIES
                if cand_name != fname
                and cand_name not in used_fields
                and isinstance(fdefs.get(cand_name), dict)
                and fdefs[cand_name].get("type") == "text"
                and "eq" in (fdefs[cand_name].get("ops") or ())
                and isinstance(fdefs[cand_name].get("column"), str)
                and fdefs[cand_name]["column"] != col_name
            ]
            scope_clause = f"WHERE {' AND '.join(scope_where)}" if scope_where else ""
            if cand_fields:
                cand_idents = [identifier(c_col) for _, c_col in cand_fields]
                scoped_cols = ", ".join(dict.fromkeys([col_ident, *cand_idents]))
                cross_branches = []
                cross_params: list = []
                for c_name, c_col in cand_fields:
                    c_ident = identifier(c_col)
                    cross_branches.append(
                        f"SELECT %s AS field_name, "
                        f"(SELECT trim({c_ident}::text) FROM _scoped WHERE lower(trim({c_ident}::text)) = lower(%s) LIMIT 1) AS matched_val"
                    )
                    cross_params.extend((c_name, fval))
                probe_sql = (
                    f"WITH _scoped AS ("
                    f"SELECT {scoped_cols} FROM ({source_sql}) AS _probe {scope_clause}"
                    f") "
                    f"SELECT NULL::text AS val, field_name AS matched_field, matched_val "
                    f"FROM ({' UNION ALL '.join(cross_branches)}) AS _cross "
                    f"WHERE matched_val IS NOT NULL "
                    f"UNION ALL "
                    f"(SELECT {col_ident}::text AS val, NULL::text AS matched_field, NULL::text AS matched_val FROM _scoped "
                    f"WHERE nullif(trim(coalesce({col_ident}::text, '')), '') IS NOT NULL "
                    f"GROUP BY {col_ident} ORDER BY {order_expr} LIMIT 12)"
                )
                params = [erp_user_id] * user_param_count + scope_params + cross_params + order_params
            else:
                where_parts = [*scope_where, f"nullif(trim(coalesce({col_ident}::text, '')), '') IS NOT NULL"]
                probe_sql = (
                    f"SELECT {col_ident} AS val FROM ({source_sql}) AS _probe "
                    f"WHERE {' AND '.join(where_parts)} GROUP BY {col_ident} ORDER BY {order_expr} LIMIT 12"
                )
                params = [erp_user_id] * user_param_count + scope_params + order_params
            try:
                rows = await self.db(probe_sql, tuple(params), limits)
            except Exception:
                continue
            if not isinstance(rows, list):
                continue
            cross_matches: list[tuple[str, str]] = []
            vals: list[str] = []
            seen = set()
            for r in rows:
                if not isinstance(r, dict):
                    continue
                m_field, m_val = r.get("matched_field"), r.get("matched_val")
                if isinstance(m_field, str) and m_field and isinstance(m_val, str) and m_val:
                    cross_matches.append((m_field, m_val))
                    continue
                if r.get("val") in (None, ""):
                    continue
                v = str(r["val"]).strip()
                if v and v not in seen:
                    seen.add(v)
                    vals.append(v)
            if len(cross_matches) >= 2:
                matched_desc = ", ".join(f"{mf}={mv}" for mf, mv in cross_matches)
                return (
                    f"Không có dữ liệu khớp '{fname}={fval}' trong phạm vi bộ lọc hiện tại, "
                    f"nhưng mã này xuất hiện ở nhiều trường khác ({matched_desc}). "
                    f"KHÔNG tự đoán hoặc đổi bộ lọc; giữ trạng thái rỗng/mơ hồ và hỏi lại người dùng muốn tra theo trường nào."
                )
            if len(cross_matches) == 1:
                best_field, best_val = cross_matches[0]
                return (
                    f"Không có dữ liệu khớp '{fname}={fval}', nhưng tìm thấy dữ liệu khớp '{best_field}={best_val}' trong phạm vi này! "
                    f"HÃY GỌI LẠI NGAY query_semantic_plan, thay bộ lọc '{fname}' bằng '{best_field}' với op='eq' và value='{best_val}' (giữ nguyên các bộ lọc còn lại)."
                )
            if vals and not fallback_hint and fval.lower() not in {v.lower() for v in vals}:
                fallback_hint = (
                    f"Không có dữ liệu khớp '{fname}={fval}'. Giá trị thực tế hiện có cho '{fname}' trong phạm vi này: "
                    f"{', '.join(vals[:12])}. Hãy gọi lại query_semantic_plan với giá trị khớp chính xác hoặc bỏ bộ lọc '{fname}' nếu muốn xem toàn bộ."
                )
        return fallback_hint

    @staticmethod
    def _dataset_summary(ds: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": ds["id"],
            "title": ds.get("title", ds["id"]),
            "dimensions": ds.get("dimensions", ())[:12],
            "metrics": ds.get("metrics", ()),
            "filters": ds.get("filters", ())[:12],
            "require_bounded_date": ds.get("require_bounded_date", True),
        }

    def _suggest_datasets_with_fields(
        self,
        user,
        *,
        exclude_ds: str | None,
        required_fields: list[str],
        section: str,
        question: str = "",
    ) -> list[dict]:
        """Find allowed semantic datasets containing the requested fields when a wrong dataset is chosen."""
        if not required_fields:
            return []
        scoring = self.semantic_datasets_for(user, include_cues=True)
        req_set = set(required_fields)
        exact = [ds for ds in scoring if ds["id"] != exclude_ds and req_set.issubset(set(ds.get(section) or ()))]
        candidates = exact or [ds for ds in scoring if ds["id"] != exclude_ds and (req_set & set(ds.get(section) or ()))]
        if not candidates:
            return []
        if question.strip():
            ranked = rank_datasets(
                question,
                datasets=candidates,
                contracts=self.config.get("semantic_contracts", {}),
                field_catalog=self.config.get("field_catalog"),
                vector_hits=(),
            )
            candidates = [ds for _, ds in ranked]
        return [self._dataset_summary(ds) for ds in candidates[:4]]

    @staticmethod
    def _raw_field_aliases(contract: dict[str, Any] | None, section: str) -> dict[str, str]:
        if not isinstance(contract, dict):
            return {}
        valid = set((contract.get(section) or {}).keys())
        sql = contract.get("source_sql") or ""
        if not valid or not sql:
            return {}
        skip = {"end", "null", "then", "else", "as", "from", "select", "and", "or", "case", "when", "cast"}
        aliases: dict[str, str] = {}
        for match in re.finditer(r"\b([a-z_][a-z0-9_]*)\s+AS\s+([a-z_][a-z0-9_]*)\b", sql, re.I):
            raw_col, alias = match.group(1).lower(), match.group(2)
            if raw_col not in skip and alias in valid and raw_col != alias.lower():
                aliases.setdefault(raw_col, alias)
        return aliases

    def _attach_field_alternatives(
        self,
        err: dict[str, Any],
        user,
        *,
        exclude_ds: str | None,
        bad_fields: list[str],
        section: str,
        label: str,
        question: str = "",
    ) -> None:
        c_meta = (self.config.get("semantic_contracts") or {}).get(exclude_ds or "")
        raw_aliases = self._raw_field_aliases(c_meta, section)
        renames = [(bf, raw_aliases[bf.lower()]) for bf in bad_fields if isinstance(bf, str) and bf.lower() in raw_aliases]
        if renames:
            rename_text = ", ".join(f"'{bf}' -> '{target}'" for bf, target in renames)
            err["hint"] = (
                f"Trường {', '.join(bf for bf, _ in renames)} là tên cột SQL thô; HÃY ĐỔI SANG tên trường chuẩn "
                f"({rename_text}), KHÔNG bỏ điều kiện/cột này và GỌI LẠI NGAY query_semantic_plan."
            )
        remaining_bad = [bf for bf in bad_fields if not (isinstance(bf, str) and bf.lower() in raw_aliases)]
        if not remaining_bad:
            return
        q_norm = normalize_text(question) if question.strip() else ""
        if (
            q_norm
            and isinstance(c_meta, dict)
            and c_meta.get("retrieval_role") == "specialized"
            and any(has_word_cue(q_norm, normalize_text(str(cue))) for cue in (c_meta.get("cues") or ()) if cue)
        ):
            return
        alt_ds = self._suggest_datasets_with_fields(
            user, exclude_ds=exclude_ds, required_fields=remaining_bad, section=section, question=question,
        )
        if alt_ds:
            err["suggested_datasets"] = alt_ds
            err["hint"] += f" Nếu câu hỏi thuộc phân hệ khác, tập dữ liệu được phép CÓ {label} {', '.join(remaining_bad)}: {', '.join(d['id'] for d in alt_ds)}."

    def _suggest_datasets_for_error(
        self,
        user,
        *,
        ds_id: str | None = None,
        parsed_plan: dict | None = None,
    ) -> tuple[list[dict], str]:
        scoring = self.semantic_datasets_for(user, include_cues=True)
        contracts = self.config.get("semantic_contracts", {})
        parts = [str(ds_id or "").replace("_", " ")]
        if isinstance(parsed_plan, dict):
            for k in ("dimensions", "metrics"):
                vals = parsed_plan.get(k)
                if isinstance(vals, list):
                    parts.extend(str(v).replace("_", " ") for v in vals)
            for f in _iter_leaf_filters(parsed_plan.get("filters") or ()):
                if f.get("field"):
                    parts.append(str(f["field"]).replace("_", " "))
        query_text = " ".join(p for p in parts if p).strip() or "tong hop erp mes"
        ranked = rank_datasets(
            query_text,
            datasets=scoring,
            contracts=contracts,
            field_catalog=self.config.get("field_catalog"),
        )
        suggestions = []
        for score, ds in ranked[:6]:
            if score <= 0 and suggestions:
                break
            suggestions.append(self._dataset_summary(ds))
        if not suggestions and scoring:
            suggestions = [self._dataset_summary(ds) for ds in scoring[:6]]
        allowed_reports = self.allowed(user)
        clean_id = (ds_id or "").strip().removeprefix("query_")
        matched_report = allowed_reports.get(clean_id)
        if not matched_report:
            matched_report = next(
                (r for r in allowed_reports.values() if r.get("tool_name") in (ds_id, f"query_{clean_id}")),
                None,
            )
        extra_note = ""
        if matched_report and not matched_report.get("retired_when_semantic") and not matched_report.get("require_detected_entities"):
            extra_note = f" ('{ds_id}' là tên báo cáo `{matched_report.get('tool_name')}`, không phải dataset semantic)"
        elif matched_report:
            extra_note = f" ('{ds_id}' là báo cáo tra cứu đơn lẻ theo mã cụ thể, KHÔNG phải dataset tổng hợp semantic)"
        hint = (
            f"Dataset '{ds_id}' không hợp lệ hoặc không được phép{extra_note}. "
            "KHÔNG tự bịa tên dataset; hãy chọn ĐÚNG một `id` trong `suggested_datasets` "
            "(hoặc gọi `search_semantic_datasets`) và GỌI LẠI NGAY `query_semantic_plan`."
        )
        return suggestions, hint

    def _required_report_for_datasets(self, question, datasets, user):
        candidates = [
            report for report in self.reports.values()
            if datasets.intersection(report.get("supersedes_semantic_datasets", ()))
        ]
        if not candidates:
            return None
        _, _, scored = self._scored_lookup_tools(question, (), candidates)
        detected = set(resolve_turn_context(question, ()).get("detected_entities") or ())
        eligible = [
            r for r in candidates
            if r.get("tool_name") in scored and (
                scored[r["tool_name"]][0] >= 2
                or not r.get("entity_parameters")
                or all(ent in detected for ent in r["entity_parameters"])
            )
        ]
        ranked = sorted(eligible, key=lambda r: scored[r["tool_name"]], reverse=True)
        for report in ranked:
            tool = report.get("tool_name")
            if report["id"] not in self.allowed(user):
                return {"error": "forbidden", "hint": "Cần quyền đích danh cho báo cáo được yêu cầu."}
            return {
                "error": "report_required",
                "hint": f"Dùng {tool} cho định nghĩa chỉ tiêu của báo cáo được yêu cầu.",
            }
        return None

    async def execute(self, name, args, user, limits, *, question: str = "", verified_tables: dict | None = None):
        if not self.authorized(user):
            return {"error": "forbidden"}
        self.validate(name, args)
        if name == "run_python_analysis":
            if self.python_sandbox is None or not self.python_sandbox.acl_check(user):
                return {"error": "forbidden"}
            if not verified_tables:
                return {
                    "error": "no_verified_tables",
                    "hint": "Chưa có dữ liệu bảng ERP/MES nào được truy vấn trong lượt này. Hãy gọi tool ERP/MES trước rồi mới gọi run_python_analysis.",
                }
            res = await asyncio.to_thread(
                self.python_sandbox.execute,
                str(args.get("code") or ""),
                tables=verified_tables,
                user=user,
            )
            if res.get("status") != "answered":
                return {
                    "error": res.get("error") or res.get("status") or "sandbox_error",
                    "hint": "Kiểm tra lại mã Python (chỉ dùng biến `tables` và các module toán/thống kê chuẩn) rồi gọi lại run_python_analysis.",
                }
            return res
        if name == "web_search":
            if self.web_search is None or not self.web_search.acl_check(user):
                return {"error": "forbidden"}
            res = await asyncio.to_thread(self.web_search.execute, str(args.get("query") or ""), user)
            if res.get("status") in ("forbidden", "rejected", "backend_error"):
                return {"error": res.get("error") or res.get("status")}
            return res
        if name == "search_internal_docs":
            if self.doc_rag is None or not self.doc_rag.acl_check(user):
                return {"error": "forbidden"}
            res = await asyncio.to_thread(self.doc_rag.execute, str(args.get("query") or ""), user)
            if res.get("status") == "forbidden":
                return {"error": "forbidden"}
            return res
        if name == "search_semantic_datasets":
            query_text = str(args.get("query") or "").strip() if isinstance(args, dict) else ""
            full_list = self.semantic_datasets_for(user, include_cues=False)
            contracts = self.config.get("semantic_contracts", {})
            if query_text:
                scored = score_datasets(query_text, (), self.semantic_datasets_for(user, include_cues=True), contracts=contracts)
                matched = [
                    {k: v for k, v in ds.items() if k not in ("cues", "secondary_cues")}
                    for score, ds in scored
                    if score > 0
                ][:8]
                return {"datasets": matched or [ds for _, ds in scored[:8]], "sources": []}
            if len(full_list) <= 16:
                return {"datasets": full_list, "sources": []}
            return {
                "datasets": [
                    {
                        "id": ds["id"],
                        "title": ds.get("title", ds["id"]),
                        "require_bounded_date": ds.get("require_bounded_date", True),
                    }
                    for ds in full_list
                ],
                "hint": "Hãy gọi lại search_semantic_datasets với tham số query mô tả nghiệp vụ (hoặc mã dataset) để xem đủ dimensions/metrics/filters.",
                "sources": [],
            }
        if name == "query_semantic_plan":
            try:
                raw_plan = parse_plan_arguments(args)
                contracts = self.config.get("semantic_contracts", {})
                plan = normalize_semantic_plan(raw_plan, contracts, max_rows=limits.rows)
                required_report = self._required_report_for_datasets(question, {plan["dataset"]}, user)
                if required_report:
                    return required_report
                res = await execute_plan(
                    plan,
                    contracts=contracts,
                    allowed_contracts=set(self.grant(user).get("semantic_datasets", [])),
                    erp_user_id=self.grant(user)["erp_user_id"],
                    db=self.db,
                    limits=limits,
                )
                if res.get("status") == "empty":
                    contract_meta = contracts.get(res.get("contract_id") or "", {})
                    fdefs = contract_meta.get("filters", {}) if isinstance(contract_meta, dict) else {}
                    alt_date = contract_meta.get("alternate_date_field") if isinstance(contract_meta, dict) else None
                    alt_label = contract_meta.get("alternate_date_label") or alt_date
                    plan_filters = plan.get("filters") or []
                    used_fields = {f.get("field") for f in plan_filters if isinstance(f, dict)}
                    contract_cues = {
                        str(c).strip().lower()
                        for key in ("cues", "secondary_cues")
                        for c in (contract_meta.get(key) or ())
                        if isinstance(c, str) and c.strip()
                    }
                    for f in plan_filters:
                        if not isinstance(f, dict) or f.get("op") != "eq":
                            continue
                        f_name = f.get("field")
                        f_val = str(f.get("value") or "").strip()
                        if isinstance(fdefs.get(f_name), dict) and fdefs[f_name].get("parent_prefix_fallback") and "-" in f_val:
                            base_prefix = f_val.rsplit("-", 1)[0]
                            if len(base_prefix) >= 5:
                                res["hint"] = (
                                    f"Không có dữ liệu khớp chính xác '{f_val}'; hãy thử gọi lại query_semantic_plan "
                                    f"với trường '{f_name}' op='contains' và value='{base_prefix}' (và ghi chú rõ nếu tìm thấy theo mã gốc)."
                                )
                                break
                    if "hint" not in res and contract_cues:
                        for f in plan_filters:
                            if not isinstance(f, dict):
                                continue
                            f_name = str(f.get("field") or "")
                            f_val = str(f.get("value") or "").strip()
                            f_def = fdefs.get(f_name) if isinstance(fdefs.get(f_name), dict) else {}
                            if f_def.get("type") == "text" and f_val.lower() in contract_cues:
                                res["hint"] = (
                                    f"Không có dữ liệu khớp '{f_name}={f_val}' vì '{f_val}' là tên loại chứng từ của dataset này chứ không phải giá trị cột '{f_name}'; "
                                    f"HÃY GỌI LẠI NGAY query_semantic_plan và BỎ bộ lọc '{f_name}'."
                                )
                                break
                    if (
                        "hint" not in res
                        and contract_meta.get("latest_lookup_filters")
                        and not contract_meta.get("max_date_span_days")
                        and question
                        and _LATEST_CUE.search(normalize_text(question))
                    ):
                        q_ctx = extract_context_hints(question)
                        if not q_ctx.get("detected_dates_iso") and not q_ctx.get("detected_months"):
                            date_fields = set(contract_meta.get("bounded_date_fields") or [contract_meta.get("date_field", "day")])
                            latest_keys = set(contract_meta.get("latest_lookup_filters") or ())
                            used_date_fields = [f.get("field") for f in plan_filters if isinstance(f, dict) and f.get("field") in date_fields]
                            eq_fields = {f.get("field") for f in plan_filters if isinstance(f, dict) and f.get("op") == "eq"}
                            if used_date_fields and (eq_fields & latest_keys):
                                dim_keys = set(contract_meta.get("dimensions") or ())
                                pref_date = contract_meta.get("date_field", "day")
                                primary_date = pref_date if pref_date in dim_keys else next((d for d in sorted(date_fields) if d in dim_keys), "")
                                order_note = (
                                    f"thêm '{primary_date}' vào dimensions, order_by=[{{\"field\": \"{primary_date}\", \"direction\": \"desc\"}}], limit=5"
                                    if primary_date
                                    else "order_by theo trường ngày desc, limit=5"
                                )
                                res["hint"] = (
                                    f"Câu hỏi tra giao dịch gần nhất không nêu mốc ngày cụ thể, nhưng truy vấn đang lọc khoảng ngày "
                                    f"({', '.join(dict.fromkeys(used_date_fields))}) nên trả 0 dòng; "
                                    f"HÃY GỌI LẠI NGAY query_semantic_plan, BỎ toàn bộ bộ lọc ngày "
                                    f"(giữ bộ lọc {', '.join(sorted(eq_fields & latest_keys))}), {order_note}."
                                )
                    if "hint" not in res and alt_date and alt_date not in used_fields and contract_meta.get("date_field", "day") in used_fields:
                        res["hint"] = (
                            f"Không có dòng theo trường ngày mặc định ({contract_meta.get('date_field', 'day')}); "
                            f"HÃY GỌI TIẾP query_semantic_plan lọc theo '{alt_date}' ({alt_label}) với cùng điều kiện đối tượng và mốc ngày."
                        )
                    alt_filters = contract_meta.get("alternate_filter_fields") if isinstance(contract_meta, dict) else None
                    if "hint" not in res and isinstance(alt_filters, dict):
                        for f in plan_filters:
                            if not isinstance(f, dict) or f.get("op") not in ("eq", "contains"):
                                continue
                            f_name = f.get("field")
                            alt_field = alt_filters.get(f_name)
                            if isinstance(alt_field, str) and alt_field in fdefs and alt_field not in used_fields:
                                res["hint"] = (
                                    f"Không có dòng khớp '{f_name}={f.get('value')}'; hãy gọi tiếp query_semantic_plan "
                                    f"thay bộ lọc '{f_name}' bằng '{alt_field}' với giá trị '{f.get('value')}' (giữ nguyên khoảng ngày)."
                                )
                                break
                    if "hint" not in res:
                        for f in plan_filters:
                            if not isinstance(f, dict) or f.get("op") != "eq":
                                continue
                            f_name = str(f.get("field") or "")
                            f_val = str(f.get("value") or "").strip()
                            name_candidate = f"{f_name}_name" if f_name != "employee_code" else "employee_name"
                            looks_like_name = any(ch.isalpha() for ch in f_val) and (
                                " " in f_val or not any(ch.isdigit() for ch in f_val)
                            )
                            if f_val and looks_like_name and name_candidate in fdefs and name_candidate not in used_fields:
                                res["hint"] = (
                                    f"Không có dòng khớp mã chính xác '{f_name}={f_val}'; nếu '{f_val}' là tên gọi, "
                                    f"HÃY GỌI TIẾP query_semantic_plan thay bộ lọc '{f_name}' bằng '{name_candidate}' với op='contains' và value='{f_val}'."
                                )
                                break
                    if "hint" not in res:
                        probe_hint = await self._probe_distinct_filter_values(
                            contract_meta, plan, self.grant(user)["erp_user_id"], limits, question=question
                        )
                        if probe_hint:
                            res["hint"] = probe_hint
                elif res.get("has_more") and not res.get("hint"):
                    non_unit_dims = [
                        d for d in (plan.get("dimensions") or ())
                        if d not in ("unit", "currency")
                    ]
                    plan_limit = int(plan.get("limit", 50) or 50)
                    if len(non_unit_dims) >= 2 and plan_limit <= 3:
                        total_info = res.get("total_rows") or "nhiều"
                        res["hint"] = (
                            f"CẢNH BÁO TỔ HỢP CHIỀU: đang nhóm đồng thời {non_unit_dims} với limit={plan_limit} "
                            f"(chỉ thấy {len(res.get('rows') or [])}/{total_info} tổ hợp). "
                            f"Nếu cần xác định đối tượng dẫn đầu ('nào nhiều nhất / cao nhất') kèm chi tiết hoặc nguyên nhân, "
                            f"dòng đầu của cặp KHÔNG đảm bảo là tổng cao nhất của '{non_unit_dims[0]}'. "
                            f"HÃY GỌI TIẾP query_semantic_plan chỉ với dimensions=['{non_unit_dims[0]}'] "
                            f"(order_by giảm dần, limit=5) để tìm đúng đối tượng dẫn đầu trước, rồi lọc riêng đối tượng đó nếu cần xem {non_unit_dims[1]}."
                        )
                return res
            except PlanError as exc:
                hints = {
                    "unit_dimension_required": "Metric yêu cầu đơn vị ('unit' cho quantity/in_qty/out_qty hoặc 'currency' cho nguyên tệ). ĐỪNG trả lời người dùng — HÃY GỌI LẠI NGAY query_semantic_plan sau khi thêm 'unit' vào dimensions (và thêm 'order_by' nếu chưa có).",
                    "order_required": "Khi có dimensions, bắt buộc truyền order_by (ví dụ [{\"field\":\"<metric>\",\"direction\":\"desc\"}]). HÃY GỌI LẠI NGAY query_semantic_plan với order_by đầy đủ.",
                    "bounded_date_range_required": "Bắt buộc lọc trường ngày (day) bằng 'eq' hoặc cặp 'gte' và 'lte' trong tối đa 366 ngày. HÃY GỌI LẠI NGAY query_semantic_plan.",
                    "ranking_requires_single_unit": "Xếp hạng theo tiền nguyên tệ yêu cầu lọc một loại currency (hoặc dùng metric *_vnd). HÃY GỌI LẠI NGAY query_semantic_plan.",
                    "invalid_fields": "Không đặt tên metric vào dimensions hoặc lặp trường giữa dimensions và metrics. HÃY SỬA VÀ GỌI LẠI NGAY query_semantic_plan.",
                    "dimension_forbidden": "Có trường không hợp lệ trong dimensions (chỉ dùng đúng tên trong valid_dimensions). HÃY SỬA VÀ GỌI LẠI NGAY query_semantic_plan.",
                    "metric_forbidden": "Có chỉ tiêu không hợp lệ trong metrics (chỉ dùng đúng tên trong valid_metrics). HÃY SỬA VÀ GỌI LẠI NGAY query_semantic_plan.",
                    "filter_forbidden": "Trường lọc hoặc toán tử lọc không được hỗ trợ (chỉ dùng đúng tên trong valid_filters). HÃY SỬA VÀ GỌI LẠI NGAY query_semantic_plan.",
                    "invalid_plan": "Cấu trúc plan chưa hợp lệ (tối đa 10 dimensions, 1-10 metrics). Kiểm tra valid_dimensions/valid_metrics/valid_filters và GỌI LẠI NGAY query_semantic_plan.",
                }
                err: dict[str, Any] = {"error": "invalid_semantic_plan", "error_code": str(exc)}
                if str(exc) in hints:
                    err["hint"] = hints[str(exc)]
                try:
                    parsed_plan = parse_plan_arguments(args)
                    ds_id = parsed_plan.get("dataset")
                except (PlanError, ValueError, TypeError):
                    parsed_plan = {}
                    ds_id = None
                c_meta = (self.config.get("semantic_contracts") or {}).get(ds_id or "")
                if isinstance(c_meta, dict) and c_meta.get("status") == "approved":
                    valid_dims = sorted(c_meta.get("dimensions") or {})
                    valid_metrics = sorted(c_meta.get("metrics") or {})
                    valid_filters = sorted(c_meta.get("filters") or {})
                    err["valid_dimensions"] = valid_dims
                    err["valid_metrics"] = valid_metrics
                    err["valid_filters"] = valid_filters
                    if str(exc) == "filter_forbidden" and isinstance(parsed_plan, dict):
                        f_meta = c_meta.get("filters") or {}
                        bad_fields = []
                        bad_ops = []
                        for f in _iter_leaf_filters(parsed_plan.get("filters") or ()):
                            fname, fop = f.get("field"), f.get("op")
                            if fname not in f_meta:
                                bad_fields.append(str(fname))
                            else:
                                fdef = f_meta.get(fname) or {}
                                allowed_ops = list(fdef.get("ops") or [])
                                if fdef.get("type") == "text" and "eq" in allowed_ops and "in" not in allowed_ops:
                                    allowed_ops.append("in")
                                if fop not in allowed_ops:
                                    bad_ops.append(f"{fname} (op={fop!r}, hỗ trợ {allowed_ops})")
                        if bad_ops and not bad_fields:
                            err["hint"] = f"Toán tử lọc không hợp lệ cho: {', '.join(bad_ops)}. Hãy sửa op và GỌI LẠI NGAY query_semantic_plan."
                        elif bad_fields or bad_ops:
                            bad_all = bad_fields + bad_ops
                            err["hint"] = f"Trường lọc hoặc toán tử không hợp lệ: {', '.join(bad_all)}. CHỈ dùng tên có trong valid_filters ({', '.join(valid_filters)}); hãy BỎ hoặc SỬA trường sai và GỌI LẠI NGAY query_semantic_plan."
                            self._attach_field_alternatives(
                                err, user, exclude_ds=ds_id, bad_fields=bad_fields, section="filters", label="trường", question=question,
                            )
                    elif str(exc) == "dimension_forbidden" and isinstance(parsed_plan, dict):
                        d_meta = c_meta.get("dimensions") or {}
                        bad = [str(d) for d in (parsed_plan.get("dimensions") or ()) if d not in d_meta]
                        if bad:
                            err["hint"] = f"Chiều phân tích không hợp lệ: {', '.join(bad)}. CHỈ dùng tên có trong valid_dimensions ({', '.join(valid_dims)}); hãy SỬA và GỌI LẠI NGAY query_semantic_plan."
                            self._attach_field_alternatives(
                                err, user, exclude_ds=ds_id, bad_fields=bad, section="dimensions", label="chiều", question=question,
                            )
                    elif str(exc) == "metric_forbidden" and isinstance(parsed_plan, dict):
                        m_meta = c_meta.get("metrics") or {}
                        bad = [str(m) for m in (parsed_plan.get("metrics") or ()) if m not in m_meta]
                        if bad:
                            err["hint"] = f"Chỉ tiêu không hợp lệ: {', '.join(bad)}. CHỈ dùng tên có trong valid_metrics ({', '.join(valid_metrics)}); hãy SỬA và GỌI LẠI NGAY query_semantic_plan."
                            self._attach_field_alternatives(
                                err, user, exclude_ds=ds_id, bad_fields=bad, section="metrics", label="chỉ tiêu", question=question,
                            )
                    elif str(exc) == "bounded_date_range_required":
                        d_fields = c_meta.get("bounded_date_fields") or [c_meta.get("date_field", "day")]
                        max_span = int(c_meta.get("max_date_span_days", 366))
                        extra = ""
                        if c_meta.get("document_key_filters") or c_meta.get("latest_lookup_filters"):
                            extra = " (hoặc dùng `eq` theo số chứng từ/mã đối tượng kết hợp thêm trường ngày vào `dimensions`, `order_by` ngày `desc`, `limit<=10` nếu hỏi giao dịch gần nhất)"
                        err["hint"] = (
                            f"Bắt buộc lọc trường ngày ({', '.join(d_fields)}) bằng 'eq' hoặc cặp 'gte' và 'lte' "
                            f"trong tối đa {max_span} ngày{extra}. HÃY GỌI LẠI NGAY query_semantic_plan."
                        )
                        if question.strip() and isinstance(parsed_plan, dict):
                            q_ctx = extract_context_hints(question)
                            if not q_ctx.get("detected_dates_iso") and not q_ctx.get("detected_months"):
                                scoring_all = self.semantic_datasets_for(user, include_cues=True)
                                plan_metrics = {m for m in (parsed_plan.get("metrics") or ()) if isinstance(m, str)}
                                plan_dims = {d for d in (parsed_plan.get("dimensions") or ()) if isinstance(d, str)}
                                unbounded = [
                                    ds for ds in scoring_all
                                    if ds["id"] != ds_id
                                    and not ds.get("require_bounded_date", True)
                                    and plan_metrics.issubset(set(ds.get("metrics") or ()))
                                    and plan_dims.issubset(set(ds.get("dimensions") or ()))
                                ]
                                current_ds = next((ds for ds in scoring_all if ds["id"] == ds_id), None)
                                if unbounded and current_ds is not None:
                                    ranked = rank_datasets(
                                        question,
                                        datasets=[current_ds, *unbounded],
                                        contracts=self.config.get("semantic_contracts", {}),
                                        field_catalog=self.config.get("field_catalog"),
                                        vector_hits=(),
                                    )
                                    base_score = next((score for score, ds in ranked if ds["id"] == ds_id), 0.0)
                                    unbounded_top = [
                                        self._dataset_summary(ds)
                                        for score, ds in ranked
                                        if ds["id"] != ds_id and score > base_score and score > 0
                                    ][:3]
                                    if unbounded_top:
                                        err["suggested_datasets"] = unbounded_top
                                        err["hint"] += (
                                            " Nếu câu hỏi không nêu khoảng ngày và thuộc phân hệ tương ứng, cân nhắc dataset không bắt buộc ngày trong `suggested_datasets`: "
                                            f"{', '.join(d['id'] for d in unbounded_top)}."
                                        )
                    if c_meta.get("notes"):
                        err["notes"] = c_meta["notes"]
                elif str(exc) == "dataset_forbidden" or not isinstance(c_meta, dict):
                    suggestions, disambig_hint = self._suggest_datasets_for_error(
                        user, ds_id=ds_id, parsed_plan=parsed_plan
                    )
                    err["hint"] = disambig_hint
                    if suggestions:
                        err["suggested_datasets"] = suggestions
                return err
            except (ValueError, TypeError):
                return {"error": "invalid_semantic_plan", "error_code": "invalid_json"}
        if name == "query_semantic_join":
            try:
                contracts = self.config.get("semantic_contracts", {})
                join_plan = normalize_joined_plan(args, contracts, max_rows=limits.rows)
                legs = [join_plan["left"], join_plan["right"], *join_plan.get("extra_legs", ())]
                required_report = self._required_report_for_datasets(question, {leg["dataset"] for leg in legs}, user)
                if required_report:
                    return required_report
                return await execute_joined_plan(
                    join_plan,
                    contracts=contracts,
                    allowed_contracts=set(self.grant(user).get("semantic_datasets", [])),
                    erp_user_id=self.grant(user)["erp_user_id"],
                    db=self.db,
                    limits=limits,
                )
            except PlanError as exc:
                err_join: dict[str, Any] = {
                    "error": "invalid_semantic_plan",
                    "error_code": str(exc),
                    "hint": f"Lỗi kế hoạch ghép nối ({exc}). Kiểm tra left/right/extra_legs dataset, join_on nằm trong dimensions mọi vế và khoảng ngày bắt buộc; hoặc gọi tuần tự query_semantic_plan.",
                }
                if str(exc) == "dataset_forbidden" and isinstance(args, dict):
                    contracts = self.config.get("semantic_contracts", {})
                    for leg_candidate in (args.get("left"), args.get("right"), *(args.get("extra_legs") or ())):
                        if isinstance(leg_candidate, dict):
                            leg_ds = leg_candidate.get("dataset")
                            if not isinstance(contracts.get(leg_ds or ""), dict):
                                suggestions, disambig_hint = self._suggest_datasets_for_error(
                                    user, ds_id=leg_ds, parsed_plan=leg_candidate
                                )
                                err_join["hint"] = disambig_hint
                                if suggestions:
                                    err_join["suggested_datasets"] = suggestions
                                break
                return err_join
            except (ValueError, TypeError):
                return {"error": "invalid_semantic_plan", "error_code": "invalid_json"}
        if name == "search_knowledge":
            return self.retrieve(args["query"], user)

        report_id = args.get("report_id") or self._report_by_tool.get(name)
        report = self.allowed(user).get(report_id)
        if not report:
            return {"error": "forbidden_report"}
        return await self._run_report(report, args, user, limits)

    async def export_report(self, name, args, user, limits):
        report = self.report_for_tool(name, user)
        cap = (report or {}).get("max_excel_rows")
        if (not isinstance(cap, int) or not 1 <= limits.rows <= min(cap, 10000)
                or self.grant(user) is self.grants.get("*")):
            return None
        self.validate(name, args)
        return await self._run_report(report, args, user, limits, for_excel=True)

    async def _run_report(self, report, args, user, limits, *, for_excel=False):
        report_id = report["id"]
        source = self.report_source(report)
        # SQL/identifiers never come from the model. Each report declares its binding order.
        bindings = dict(args, user_id=self.grant(user)["erp_user_id"], row_limit=limits.rows + 1)
        sql = self.read(report["query_file"])
        rows = await self.db(sql, tuple(bindings.get(k, "") if k not in ("user_id", "row_limit") else bindings[k] for k in report["parameters"]), limits)
        has_more = len(rows) > limits.rows
        rows = rows[:limits.rows]

        summary = {}
        if rows:
            first = rows[0]
            if "total_lines" in first and first["total_lines"] is not None:
                summary["total_records"] = int(first["total_lines"])
            if "total_quantity" in first and first["total_quantity"] is not None:
                summary["total_quantity"] = float(first["total_quantity"])
            if "total_revenue" in first and first["total_revenue"] is not None:
                summary["total_revenue"] = float(first["total_revenue"])
        elif not has_more:
            summary["total_records"] = 0
            if report.get("summary_zero_on_empty", True):
                summary["total_quantity"] = 0.0

        # Only reviewed fields leave the adapter. No URL generation in this slice.
        rows = [{k: v for k, v in row.items() if k in report["fields"]} for row in rows]
        if report.get("validator") == "inventory_balance" and rows:
            error = (
                "INVENTORY_RESULT_TRUNCATED" if has_more
                else validate_inventory_balance_result(args["material"], rows)
            )
            if error:
                return {"error": "invalid_result", "error_code": error}
        max_ret = report.get("max_returned_rows")
        if isinstance(max_ret, int) and len(rows) > max_ret:
            rows = rows[:max_ret]
            has_more = True
        source_key = [report_id, self.grant(user)["erp_user_id"], args]
        source = dict(source, id="records:" + hashlib.sha256(json.dumps(source_key, sort_keys=True).encode()).hexdigest()[:16])
        result = {
            "rows": rows,
            "returned_rows": len(rows),
            "has_more": has_more,
            "sources": [source],
            "validation": report["validation"],
            "summary": summary,
        }
        if report.get("next_step_note"):
            result["next_step_note"] = report["next_step_note"]
        while not for_excel and rows and len(json.dumps(result, default=str, ensure_ascii=False)) > limits.result_chars:
            rows.pop()
            result.update(returned_rows=len(rows), has_more=True)
        return result

    @staticmethod
    def report_source(report):
        return {
            "id": "schema:" + report["id"],
            "path": report["manifest"],
            "title": report["title"],
            "tables": report["tables"],
            "validation": report["validation"],
        }
