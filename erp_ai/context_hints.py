"""Deterministic date, entity, and hybrid metadata routing hints without DB I/O."""
from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any

from .entities import extract_entities, merge_filters
from .semantic_catalog import recommended_joins_for
from .semantic_retriever import _tokenize, has_word_cue, normalize_text, rank_datasets

_DMY_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTH = re.compile(r"\b(?:tháng|thang)\s*(\d{1,2})\s*(?:/|[-.]|\s+(?:năm|nam)\s+|\s+)(\d{4})\b", re.I)

_DEFAULT_PERSON_CUES = (
    "nhan vien", "nguoi tao", "nguoi lap", "nguoi de nghi", "phu trach",
    "viet phieu", "dat mua", "ai", "cua ai", "user", "username",
)
_ENTITY_LABEL_PREFIX_RE = (
    r"(?:\b(?:ma(?:\s*(?:vat\s*tu|san\s*pham|hang|sp|vt|khach|kh|khuon|kho|may)(?=\s))?"
    r"|khach\s*hang|khach|khuon|kho|may(?:\s+(?:ep|duc|in|han|tron|dan)(?=\s))?"
    r"|day\s*chuyen|chuyen|line|so\s*chung\s*tu|so\s*phieu|chung\s*tu)\s*[:#-]?\s*)?"
)
_ELLIPTICAL_CONTINUATION_TOKENS = frozenset({"con", "thi", "nhu", "tren", "vay", "the", "nua"})
_CONTINUATION_CUE_RE = re.compile(
    r"\b(?:con|the con|vay|thi sao|nhu vay|nhu the|nhu tren|nua|tiep|nay|do|ay|kia|no|ho|vua roi|truoc do|ben tren|o tren|khong phai|y toi la|y la|chi tinh|chi xem|loc them|bo qua|cong them)\b",
    re.I,
)
_ACCENTED_CORRECTION_MA_RE = re.compile(r"\bmà\b", re.I)
_STANDALONE_QUERY_RE = re.compile(
    r"\b(?:liet ke|danh sach|cho xem|thong ke|tong hop|bao cao|dem|so sanh|tim|tra|top\s+\d+|bao nhieu|la gi|nhung\s+\S+\s+nao|co nhung)\b",
    re.I,
)
_CROSS_MODULE_RISK_RE = re.compile(
    r"\b(?:nguy co tre|tre hen|tre don|tre giao|cham giao|thieu nguyen lieu|du nguyen lieu|dap ung don)\b",
    re.I,
)
_ALL_SCOPE_RESET_RE = re.compile(r"\b(?:tat ca|toan bo|moi)\b", re.I)
_UPPER_CODE_RE = re.compile(r"\b[A-Z0-9]+(?:[-_/][A-Z0-9]+)+\b")
_ANAPHORA_RANK_RE = re.compile(
    r"\b(?:(?:dung dau|top\s*1|cao nhat|thap nhat|nhieu nhat|it nhat)\s+(?:do|nay|vua neu|o tren)|khach hang do|nha cung cap do|ma hang do|san pham do|vat tu do|may do|khuon do|don hang do|lenh do)\b",
    re.I,
)
_ANAPHORA_NOUNS = (
    r"(?:phieu|chung tu|don hang|don mua|don ban|don|lenh|ma hang|ma vat tu|ma sp|ma vt|ma|"
    r"san pham|vat tu|khach hang|khach|nha cung cap|ncc|kho|may|chuyen|line|khuon|lo|dong|ket qua)"
)
_ANAPHORA_QUANTIFIER = r"(?:ca\s+(?:\d+|hai|ba|bon|nam|sau|bay|tam|chin|muoi)|cac|nhung|\d+|hai|ba|bon|nam)"
_ANAPHORA_PRIOR_RESULT_RE = re.compile(
    rf"\b(?:(?:{_ANAPHORA_QUANTIFIER}\s+)?{_ANAPHORA_NOUNS}\s+"
    r"(?:o tren|ben tren|vua roi|vua neu|vua tra|vua tim|ke tren|neu tren|truoc do|do|nay|ay|kia)"
    rf"|(?:{_ANAPHORA_QUANTIFIER}\s+)?{_ANAPHORA_NOUNS}\s+tren"
    r"(?=\s*(?:$|[?.!,;:]|(?:gom|co|la|thi|dang|da|con|khong|nhu|cua|trong|theo|va|hoac|ra|thanh|duoc|bi)\b)))\b",
    re.I,
)
_PRIOR_ROW_ENTITY_MAP = (
    ("customer", "ma_kh", ("khach",)),
    ("supplier", "ma_ncc", ("nha cung cap", "ncc")),
    ("material", "ma_vt", ("vat tu", "san pham", "ma hang")),
    ("product", "ma_vt", ("san pham", "ma hang")),
    ("warehouse", "ma_kho", ("kho",)),
    ("machine", "ma_may", ("may", "chuyen", "line")),
    ("mold", "ma_khuon", ("khuon",)),
    ("doc_no", "so_ct", ("chung tu", "phieu", "don", "lenh")),
    ("pr_no", "so_ct", ("phieu", "yeu cau mua", "pr")),
    ("so_no", "so_ct", ("don hang", "so1")),
    ("po_no", "so_ct", ("don mua", "po")),
)


def extract_prior_result_entities(
    rows: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None,
    *,
    document_key_filters: list[str] | tuple[str, ...] = (),
    max_values: int = 20,
) -> dict[str, list[str]]:
    """Collect distinct non-empty key/entity codes from a complete prior result set."""
    if not isinstance(rows, (list, tuple)) or not rows:
        return {}
    candidate_cols: list[str] = []
    for col in (*(document_key_filters or ()), *(c for c, _, _ in _PRIOR_ROW_ENTITY_MAP)):
        if isinstance(col, str) and col and col not in candidate_cols:
            candidate_cols.append(col)
    collected: dict[str, list[str]] = {}
    for col in candidate_cols:
        seen: list[str] = []
        seen_set: set[str] = set()
        overflow = False
        for row in rows:
            if not isinstance(row, dict):
                continue
            val = row.get(col)
            if isinstance(val, str):
                cleaned = val.strip()
                if cleaned and cleaned not in seen_set:
                    if len(seen) >= max_values:
                        overflow = True
                        break
                    seen_set.add(cleaned)
                    seen.append(cleaned)
        if seen and not overflow:
            collected[col] = seen
    return collected


def _select_prior_result_entities(prior_state: dict[str, Any] | None, question_norm: str) -> dict[str, list[str]]:
    if not isinstance(prior_state, dict) or prior_state.get("result_truncated"):
        return {}
    raw = prior_state.get("result_entities")
    if not isinstance(raw, dict) or not raw:
        return {}
    cleaned: dict[str, list[str]] = {}
    for col, vals in raw.items():
        if isinstance(col, str) and isinstance(vals, (list, tuple)):
            items = [str(v).strip() for v in vals if isinstance(v, str) and v.strip()]
            if items:
                cleaned[col] = items
    if not cleaned:
        return {}
    matched: dict[str, list[str]] = {}
    for col, _, hints in _PRIOR_ROW_ENTITY_MAP:
        if col in cleaned and any(has_word_cue(question_norm, h) for h in hints):
            matched[col] = cleaned[col]
    if not matched:
        doc_keys = prior_state.get("document_key_filters") or ()
        if any(has_word_cue(question_norm, h) for h in ("phieu", "chung tu", "don", "lenh")):
            for col in doc_keys:
                if col in cleaned:
                    matched[col] = cleaned[col]
    return matched or cleaned


def _extract_prior_top_entities(prior_state: dict[str, Any] | None, question_norm: str) -> dict[str, str]:
    if not isinstance(prior_state, dict):
        return {}
    top_rows = prior_state.get("top_rows") or ()
    if not isinstance(top_rows, (list, tuple)) or not top_rows or not isinstance(top_rows[0], dict):
        return {}
    first = top_rows[0]
    found: dict[str, str] = {}
    for col, ent_key, _ in _PRIOR_ROW_ENTITY_MAP:
        val = first.get(col)
        if isinstance(val, str) and val.strip() and ent_key not in found:
            found[ent_key] = val.strip()
    if not found:
        return {}
    # If the follow-up refers to a specific noun ("khach hang dung dau do"), prefer only matching role(s).
    matched_specific: dict[str, str] = {}
    for col, ent_key, hints in _PRIOR_ROW_ENTITY_MAP:
        val = first.get(col)
        if isinstance(val, str) and val.strip() and any(h in question_norm for h in hints):
            matched_specific[ent_key] = val.strip()
    return matched_specific or found


def _has_cue(text: str, cue: str) -> bool:
    return has_word_cue(text, cue)


def _norm(text: str) -> str:
    return normalize_text(text)


def _extract_dates_from_text(text: str) -> tuple[list[str], list[dict[str, str]]]:
    iso_dates: list[str] = []
    for y, m, d in _ISO_DATE.findall(text or ""):
        try:
            iso = date(int(y), int(m), int(d)).isoformat()
            if iso not in iso_dates:
                iso_dates.append(iso)
        except ValueError:
            pass
    for d, m, y in _DMY_DATE.findall(text or ""):
        try:
            iso = date(int(y), int(m), int(d)).isoformat()
            if iso not in iso_dates:
                iso_dates.append(iso)
        except ValueError:
            pass
    months: list[dict[str, str]] = []
    seen_months = set()
    for m_str, y_str in _MONTH.findall(text or ""):
        month, year = int(m_str), int(y_str)
        if 1 <= month <= 12 and 1 <= year <= 9999:
            key = f"{month:02d}/{year:04d}"
            if key not in seen_months:
                seen_months.add(key)
                last_day = calendar.monthrange(year, month)[1]
                months.append({
                    "label": key,
                    "start": f"{year:04d}-{month:02d}-01",
                    "end": f"{year:04d}-{month:02d}-{last_day:02d}",
                })
    return iso_dates, months


def score_datasets(
    question: str,
    history: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    datasets: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    *,
    contracts: dict[str, Any] | None = None,
) -> list[tuple[float, dict[str, Any]]]:
    """Score and rank datasets using BM25 + 3SERP UI metadata + multi-clause boosting."""
    return rank_datasets(question, history=history, datasets=datasets, contracts=contracts)


def _analyze_turn_signal(text: str, prev_user_text: str = "") -> tuple[dict[str, str], dict[str, str], bool]:
    """Return (entities_all, non_date_entities, starts_fresh_topic)."""
    q_str = text or ""
    entities_all = extract_entities(q_str)
    non_date = {k: v for k, v in entities_all.items() if v and k != "ngay_ct"}
    q_norm = normalize_text(q_str)
    stripped_norm = q_norm
    for ent_val in sorted({str(v) for v in entities_all.values() if v}, key=len, reverse=True):
        val_norm = normalize_text(ent_val)
        if val_norm:
            stripped_norm = re.sub(_ENTITY_LABEL_PREFIX_RE + re.escape(val_norm), " ", stripped_norm)
    for pat in (_DMY_DATE, _ISO_DATE, _MONTH):
        stripped_norm = pat.sub(" ", stripped_norm)
    predicate_tokens = [
        tok
        for tok in _tokenize(stripped_norm, include_bigrams=False, drop_stopwords=True)
        if tok not in _ELLIPTICAL_CONTINUATION_TOKENS
    ]
    has_followup_cue = bool(_CONTINUATION_CUE_RE.search(q_norm) or _ACCENTED_CORRECTION_MA_RE.search(q_str))
    has_standalone_query = bool(_STANDALONE_QUERY_RE.search(q_norm))
    q_dates, q_months = _extract_dates_from_text(q_str)

    # Check if the immediately prior user message was only a bare entity fragment (e.g. "mã TEST-A")
    # and the current turn expands on that exact same unextracted code without starting an unrelated topic.
    completes_bare_entity = False
    if prev_user_text and not non_date and not q_dates and not q_months and not has_standalone_query:
        prev_codes = set(_UPPER_CODE_RE.findall(prev_user_text))
        cur_codes = set(_UPPER_CODE_RE.findall(q_str))
        if prev_codes and (prev_codes & cur_codes):
            prev_ents = extract_entities(prev_user_text)
            prev_stripped = normalize_text(prev_user_text)
            for v in prev_ents.values():
                if v:
                    prev_stripped = re.sub(_ENTITY_LABEL_PREFIX_RE + re.escape(normalize_text(v)), " ", prev_stripped)
            if not _tokenize(prev_stripped, include_bigrams=False, drop_stopwords=True):
                completes_bare_entity = True

    if non_date and len(predicate_tokens) > 0 and not has_followup_cue:
        starts_fresh = True
    elif not non_date and not has_followup_cue and not completes_bare_entity and (
        has_standalone_query or bool(q_dates) or bool(q_months) or len(predicate_tokens) >= 3
    ):
        starts_fresh = True
    else:
        starts_fresh = False
    return entities_all, non_date, starts_fresh


def resolve_turn_context(
    question: str,
    history: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    *,
    prior_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Single canonical resolver for multi-turn entity/date carryover vs new-topic boundary."""
    user_history = [
        str(m.get("content") or "")
        for m in (history or ())
        if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)
    ][-3:]
    q_str = question or ""
    q_norm = normalize_text(q_str)
    prev_user = user_history[-1] if user_history else ""
    cur_entities_all, cur_non_date, starts_fresh = _analyze_turn_signal(q_str, prev_user_text=prev_user)
    has_prior_anaphora = bool(_ANAPHORA_RANK_RE.search(q_norm) or _ANAPHORA_PRIOR_RESULT_RE.search(q_norm))
    if starts_fresh and (prior_state or user_history) and not cur_non_date and has_prior_anaphora:
        starts_fresh = False
    q_dates, q_months = _extract_dates_from_text(q_str)

    # Inherit prior turn context only when current turn signals continuation (not a fresh standalone topic),
    # and walk backwards only up to the root turn of the active topic.
    inherits_prior = (bool(user_history) or bool(prior_state)) and not starts_fresh
    topic_history: list[str] = []
    if inherits_prior:
        for i in range(len(user_history) - 1, -1, -1):
            prev = user_history[i]
            topic_history.append(prev)
            earlier = user_history[i - 1] if i > 0 else ""
            _, _, prev_starts_fresh = _analyze_turn_signal(prev, prev_user_text=earlier)
            if prev_starts_fresh:
                break
        topic_history.reverse()

    merged_entities = dict(cur_entities_all)
    reset_all_scope = bool(_ALL_SCOPE_RESET_RE.search(q_norm))
    for prev in reversed(topic_history):
        prev_ents = extract_entities(prev)
        if reset_all_scope:
            # Drop stale narrow location/filter entities when the follow-up explicitly asks for "all".
            for reset_key, phrase_tokens in (
                ("ma_kho", ("kho",)),
                ("ma_may", ("may", "chuyen")),
                ("ma_kh", ("khach",)),
                ("ma_khuon", ("khuon",)),
            ):
                if any(re.search(rf"\b(?:tat ca|toan bo|moi)\s+(?:cac\s+)?{tok}\b", q_norm) for tok in phrase_tokens):
                    prev_ents = dict(prev_ents, **{reset_key: ""})
        merged_entities = merge_filters(merged_entities, prev_ents)
    if inherits_prior and isinstance(prior_state, dict):
        if not reset_all_scope:
            prior_ents = dict(prior_state.get("detected_entities") or {})
            if _ANAPHORA_RANK_RE.search(q_norm) and not cur_non_date:
                prior_ents.update(_extract_prior_top_entities(prior_state, q_norm))
            if prior_ents:
                merged_entities = merge_filters(merged_entities, prior_ents)
    detected_entities = {k: v for k, v in merged_entities.items() if v}

    dates_from_history = False
    if inherits_prior and not q_dates and not q_months:
        for prev in reversed(topic_history):
            p_dates, p_months = _extract_dates_from_text(prev)
            if p_dates or p_months:
                q_dates, q_months = p_dates, p_months
                dates_from_history = True
                break
        if not q_dates and not q_months and isinstance(prior_state, dict):
            ps_dates = list(prior_state.get("detected_dates_iso") or ())
            ps_months = list(prior_state.get("detected_months") or ())
            if ps_dates or ps_months:
                q_dates, q_months = ps_dates, ps_months
                dates_from_history = True

    return {
        "user_history": user_history,
        "topic_history": topic_history,
        "inherits_prior_topic": inherits_prior,
        "detected_entities": detected_entities,
        "detected_dates_iso": q_dates,
        "detected_months": q_months,
        "dates_inherited_from_history": dates_from_history,
    }


def select_active_history(
    question: str,
    history: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    *,
    max_messages: int = 6,
    prior_state: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Slice chat history to the active topic resolved by resolve_turn_context()."""
    clean_history = [
        {"role": item["role"], "content": item["content"]}
        for item in list(history or ())[-max_messages:]
        if isinstance(item, dict)
        and item.get("role") in ("user", "assistant")
        and isinstance(item.get("content"), str)
    ]
    if not clean_history:
        return []
    ctx = resolve_turn_context(question, clean_history, prior_state=prior_state)
    all_user_indices = [i for i, item in enumerate(clean_history) if item["role"] == "user"]
    if ctx["topic_history"]:
        if len(all_user_indices) < len(ctx["topic_history"]):
            return []
        return clean_history[all_user_indices[-len(ctx["topic_history"])]:]
    return []


def extract_context_hints(
    question: str,
    history: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    datasets: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    person_cues: list[str] | tuple[str, ...] | None = None,
    person_lookup_tool: str = "",
    contracts: dict[str, Any] | None = None,
    prior_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build deterministic date, entity, dataset, and join hints from metadata."""
    ctx = resolve_turn_context(question, history, prior_state=prior_state)
    topic_msgs = [{"role": "user", "content": txt} for txt in ctx["topic_history"]]
    q_dates = ctx["detected_dates_iso"]
    q_months = ctx["detected_months"]
    dates_from_history = ctx["dates_inherited_from_history"]
    merged_entities = ctx["detected_entities"]

    combined_norm = _norm(" ".join([*ctx["topic_history"], question]))
    ranked = [ds for score, ds in score_datasets(question, topic_msgs, datasets, contracts=contracts) if score > 0]
    recommended = ranked[:6]
    if ctx["inherits_prior_topic"] and isinstance(prior_state, dict) and prior_state.get("dataset"):
        prior_ds_id = prior_state["dataset"]
        by_id = {ds["id"]: ds for ds in datasets if isinstance(ds, dict) and ds.get("id")}
        if prior_ds_id in by_id and not any(ds.get("id") == prior_ds_id for ds in recommended):
            recommended = [by_id[prior_ds_id], *recommended][:6]
    if _CROSS_MODULE_RISK_RE.search(combined_norm):
        by_id = {ds["id"]: ds for ds in datasets if isinstance(ds, dict) and ds.get("id")}
        priority_ids = (
            "sales_order_lines",
            "production_orders",
            "bom_materials",
            "planning_stock_snapshot",
            "planning_pending_po",
            "purchase_order_lines",
        )
        prioritized = [by_id[did] for did in priority_ids if did in by_id]
        seen_ids = {ds["id"] for ds in prioritized}
        recommended = (prioritized + [ds for ds in ranked if ds.get("id") not in seen_ids])[:6]

    active_person_cues = tuple(person_cues) if person_cues else _DEFAULT_PERSON_CUES
    hints: dict[str, Any] = {"today": date.today().isoformat()}
    if q_dates:
        hints["detected_dates_iso"] = q_dates
        if len(q_dates) >= 4 and len(q_dates) % 2 == 0:
            hints["detected_date_ranges"] = [
                [q_dates[i], q_dates[i + 1]] for i in range(0, len(q_dates), 2)
            ]
    if q_months:
        hints["detected_months"] = q_months
    if dates_from_history:
        hints["dates_inherited_from_history"] = True
    if merged_entities:
        hints["detected_entities"] = merged_entities
    if ctx["inherits_prior_topic"] and isinstance(prior_state, dict):
        prior_compact: dict[str, Any] = {}
        for k in ("dataset", "dimensions", "metrics", "order_by", "limit"):
            if prior_state.get(k) not in (None, [], ""):
                prior_compact[k] = prior_state[k]
        top_ents = _extract_prior_top_entities(prior_state, _norm(question or "")) if _ANAPHORA_RANK_RE.search(_norm(question or "")) else {}
        if top_ents:
            prior_compact["top_entities"] = top_ents
        q_norm = _norm(question or "")
        if not _ALL_SCOPE_RESET_RE.search(q_norm):
            res_ents = _select_prior_result_entities(prior_state, q_norm)
            if res_ents:
                prior_compact["result_entities"] = res_ents
            elif prior_state.get("result_truncated"):
                prior_compact["result_truncated"] = True
        if prior_compact:
            hints["prior_turn"] = prior_compact
    if any(_has_cue(combined_norm, cue) for cue in active_person_cues):
        hints["employee_lookup_suggested"] = True
        if person_lookup_tool:
            hints["suggested_lookup_tool"] = person_lookup_tool
    if recommended:
        hints["recommended_datasets"] = []
        for ds in recommended:
            item = {
                "id": ds["id"],
                "dimensions": ds.get("dimensions", []),
                "metrics": ds.get("metrics", []),
                "filters": ds.get("filters", []),
                "require_bounded_date": ds.get("require_bounded_date", True),
            }
            if ds.get("notes"):
                item["notes"] = ds["notes"]
            if ds.get("document_key_filters"):
                item["document_key_filters"] = ds["document_key_filters"]
            if ds.get("latest_lookup_filters"):
                item["latest_lookup_filters"] = ds["latest_lookup_filters"]
            hints["recommended_datasets"].append(item)
        if contracts and len(recommended) >= 2:
            joins = recommended_joins_for([d["id"] for d in recommended], contracts)
            if joins:
                hints["available_joins"] = joins
    if _CROSS_MODULE_RISK_RE.search(combined_norm):
        hints["cross_module_guard"] = (
            "Kiểm tra nguy cơ trễ đơn do thiếu nguyên liệu dù đã có PO cần tách rõ cấp thành phẩm và nguyên vật liệu: "
            "phải nối qua BOM hiệu lực (`bom_materials`: `product` -> `material`), đối chiếu tồn khả dụng ở kho đạt (loại trừ kho NG), "
            "ngày cần giao của đơn/lệnh sản xuất (`sales_order_lines` / `production_orders`) và ngày hàng về của PO (`confirmed_delivery_date` hoặc `required_date` trên `planning_pending_po` / `purchase_order_lines`) trước khi kết luận."
        )
    return hints
