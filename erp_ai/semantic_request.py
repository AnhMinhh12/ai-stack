"""Validate explicit requirements against normalized semantic plans."""
from __future__ import annotations

import calendar
import re

from .semantic_catalog import extract_source_tables
from .semantic_query import MAX_OR_BRANCHES, PlanError, build_join_output_layout
from .semantic_retriever import has_word_cue, normalize_text

_MONTH = re.compile(r'\b(?:tháng|thang)\s*(\d{1,2})\s*(?:/|[-.]|\s+(?:năm|nam)\s+|\s+)(\d{4})\b', re.I)
_LIST_REQUEST = re.compile(r"\b(?:liet ke|danh sach|toan bo|tat ca)\b")
_RANKED_LIST = re.compile(r"\b(?:top\s+\d+|(?:\d{1,3}|mot)\s+\w+(?:\s+\w+){0,4}\s+(?:cao|thap|nhieu|it|gan|moi)\s+nhat)\b")
_FIRST_RANK = re.compile(r"\b(?:dung dau do|xep hang nhat do|xep hang dau do)\b")
_SINGULAR_RANK = re.compile(r"\bnao(?:\s+\w+){0,5}\s+(cao|thap|nhieu|it|gan|moi)\s+nhat\b")
_EXPLICIT_ROW_COUNT = re.compile(r"\b(?:top\s*\d+|(?:liet ke|danh sach)\s+\d+\b|\d+\s+(?:dong|nhom|muc|ban ghi|ket qua)\b|(?:cao|thap|nhieu|it|gan|moi)\s+nhat\b)")
_LATEST_CUE = re.compile(r"\b(?:gan nhat|moi nhat|sau cung|lan cuoi|moi day|cuoi cung|latest)\b")
_RELATIVE_PERIOD_CUE = re.compile(
    r"\b(?:hom nay|hom qua|ngay nay|tuan nay|tuan truoc|thang nay|thang truoc|nam nay|nam ngoai|quy\s*[1-4]|hien tai|hien hanh|gan day)\b"
)
_EXPLICIT_DATE_OR_YEAR = re.compile(
    r"(?:\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{4}\b|\b(?:thang|nam)\s*\d{1,4}\b|\b20\d{2}\b)"
)
_GROUP_START = re.compile(r"\btheo (?:tung |moi )?")
_GROUP_TAIL_CUT = re.compile(
    r"\b(?:tinh tong|tinh so|tinh trung binh|cho biet|kiem tra|xep top|sap xep|trong thang|trong nam|trong quy|trong khoang|trong he thong|tu ngay|den ngay|tu \d|den \d|ngay \d|thang \d|nam \d|cua khach|cua ma|cua nha|cua may|tai kho|o kho|voi dieu kien|hieu luc|so sanh)\b"
    r"|,\s*(?:tinh|cho|kiem|xep|sap|gom|bao gom|neu)\b"
    r"|[.!?](?:\s|$)|\b(?:va\s+)?xuat\s+(?:toan bo\s+)?(?:ket qua\s+)?ra\s+excel\b"
)
_GROUP_SEPARATOR = re.compile(r"\s*,\s*|\s+va\s+")
_ORIGINAL_CURRENCY_VND_RE = re.compile(
    r"\b(?:nguyen te|loai tien|tien te|tien goc|giao dich bang|chung tu bang|chi tinh tien|chi lay tien)\s+vnd\b"
)
_METRIC_VERBS = {"sum": "tong", "count": "dem", "count_distinct": "dem", "avg": "trung binh"}
_ISO_OR_DMY = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}/\d{4})$")
_DOC_NUMBER_RE = re.compile(r"\b\d{3}-\d{4}-\d{6}\b")
_CODE_WORD = re.compile(r"[a-z0-9]+(?:[-_./][a-z0-9]+)*")
_PLACEHOLDER_FILTER_TOKENS = frozenset({
    "kh", "vt", "ncc", "sp", "kho", "wo", "so", "po", "pr", "to", "sq", "nv", "nsx", "all",
})
_STRICT_ENUM_FIELDS = frozenset({
    "event_type", "wo_status", "status_name", "entry_type", "qc_doc_type", "doc_type", "demand_type",
})
_CODE_ID_FIELDS = frozenset({
    "customer", "supplier", "material", "warehouse", "machine", "mold", "product_code",
    "doc_no", "so_no", "po_no", "pr_no", "work_order", "schedule_code", "lot_no", "serial_tem",
})
_ENUM_STOPWORDS = frozenset({
    "cho", "moi", "cac", "cua", "vao", "theo", "trong", "may", "loai", "nhom", "da", "trang", "thai",
})


def _is_code_token(value: str) -> bool:
    if not value or _ISO_OR_DMY.fullmatch(value):
        return False
    if re.search(r"[0-9]", value) and re.search(r"[a-z]", value):
        return True
    if re.fullmatch(r"\d+(?:[-/]\d+){2,}", value):
        return True
    if re.fullmatch(r"\d{5,}", value):
        return True
    return False


class RequestPlanError(PlanError):
    def __init__(self, code: str, hint: str):
        super().__init__(code)
        self.hint = hint


def is_document_type_label(question: str, document_type: str) -> bool:
    """Recognize a lone parenthetical document-type label after the document name."""
    text = normalize_text(question)
    code = normalize_text(document_type)
    if _CODE_WORD.findall(text).count(code) != 1:
        return False
    return bool(re.search(
        rf"\b(?:phieu|don|lenh|chung tu)(?:\s+(?!(?:ma|so|cua|cho|theo)\b)[a-z]+){{1,7}}\s+\({re.escape(code)}\)",
        text,
    ))


def _field_names(field, contract, field_catalog):
    metadata = field_catalog.get(field) or {}
    names = [metadata.get("label"), (contract.get("field_labels") or {}).get(field)]
    names.extend(metadata.get("request_aliases") or ())
    return {normalize_text(name) for name in names if isinstance(name, str) and name.strip()}


def _requested_groups(text, contracts, field_catalog):
    labels = {}
    for contract in contracts:
        for field in contract.get("dimensions") or {}:
            for name in _field_names(field, contract, field_catalog):
                labels.setdefault(name, set()).add(field)

    grouping_text = re.sub(r" (?:la )?bao nhieu$", "", text)
    for start in _GROUP_START.finditer(grouping_text):
        prefix = text[:start.start()]
        if start[0] == "theo " and not (
            _LIST_REQUEST.search(prefix)
            or re.search(
                r"\b(?:tong|dem|thong ke|bao cao|nhom|phan|doanh thu|so luong|san luong|thoi gian|phat sinh)\b",
                prefix,
            )
        ):
            continue
        tail = grouping_text[start.end():].strip()
        tail = _GROUP_TAIL_CUT.split(tail, maxsplit=1)[0].strip(" ,.")
        tail = re.sub(r"\s+(?:la )?bao nhieu$", "", tail).strip()
        if not tail:
            continue
        if len(options := labels.get(tail, set())) == 1:
            return set(options)
        names = [re.sub(r"^(?:tung|moi|cac)\s+", "", part.strip()) for part in _GROUP_SEPARATOR.split(tail) if part.strip()]
        fields = [labels.get(name, set()) for name in names]
        if fields and all(len(options) == 1 for options in fields):
            return set().union(*fields)
    return set()


def _requested_metrics(text, contracts, field_catalog):
    phrases = {}
    for contract in contracts:
        for field, metric in (contract.get("metrics") or {}).items():
            verb = _METRIC_VERBS.get(metric.get("aggregate"))
            if verb:
                for name in _field_names(field, contract, field_catalog):
                    phrases.setdefault(f"{verb} {name}", set()).add(field)
    if not phrases:
        return set()
    # Prefer the full name when one metric phrase is a prefix of another.
    pattern = "|".join(re.escape(phrase) for phrase in sorted(phrases, key=len, reverse=True))
    return {
        next(iter(fields))
        for match in re.finditer(rf"\b(?:{pattern})\b", text)
        if len(fields := phrases[match[0]]) == 1
    }


def explicit_code_filters(question: str, contract: dict, field_catalog: dict) -> dict[str, set[str]]:
    """Extract explicit role -> code mappings declared by field_catalog labels/aliases in question."""
    text = normalize_text(question).rstrip("?.!").rstrip()
    if not text or re.search(r"\b(?:hoac|khong|tru|ngoai)\b", text):
        return {}
    filter_defs = contract.get("filters") or {}
    labels: dict[str, set[str]] = {}
    for field, definition in filter_defs.items():
        if not isinstance(definition, dict):
            continue
        if definition.get("type") == "text" and "eq" in definition.get("ops", ()):
            for name in _field_names(field, contract, field_catalog):
                if len(name) >= 3 and name not in ("ma", "so"):
                    labels.setdefault(name, set()).add(field)
    out: dict[str, set[str]] = {}
    for name, fields in labels.items():
        if len(fields) != 1:
            continue
        field = next(iter(fields))
        pattern = rf"\b{re.escape(name)}(?:\s+(?:ma|so|la))?(?:\s*[:=#-]\s*|\s+)([a-z0-9]+(?:[-_./][a-z0-9]+)*)\b"
        values = {value for value in re.findall(pattern, text) if _is_code_token(value)}
        if len(values) == 1:
            out.setdefault(field, set()).update(values)
    doc_matches = {m.lower() for m in _DOC_NUMBER_RE.findall(text)}
    if len(doc_matches) == 1:
        doc_fields = [f for f in ("doc_no", "pr_no", "so_no", "po_no") if f in filter_defs and "eq" in (filter_defs[f].get("ops") or ())]
        if len(doc_fields) == 1 and doc_fields[0] not in out:
            out[doc_fields[0]] = doc_matches
    return out


def _plan_matches_code(filters: list, field: str, values: set[str]) -> bool:
    for item in filters or ():
        if not isinstance(item, dict) or item.get("field") != field:
            continue
        op, val = item.get("op"), item.get("value")
        if op == "eq" and isinstance(val, str) and {normalize_text(val)} == values:
            return True
        if (
            op == "in"
            and isinstance(val, (list, tuple))
            and all(isinstance(v, str) for v in val)
            and {normalize_text(v) for v in val} == values
        ):
            return True
    return False


def _require_explicit_codes(text, plan, contract, field_catalog):
    expected = explicit_code_filters(text, contract, field_catalog)
    if not expected:
        return
    filters = plan.get("filters") or []
    for field, values in expected.items():
        if not _plan_matches_code(filters, field, values):
            raise RequestPlanError(
                "requested_code_not_preserved",
                f"Giữ đủ và đúng các mã người dùng ghi rõ bằng bộ lọc eq hoặc in trên trường {field}.",
            )


def _require_grounded_codes(question, plan, contract, catalog, inherited_codes):
    """Reject ungrounded identifier literals without relaxing the proposed filter tree."""
    if not question or not contract:
        return
    filters = plan.get("filters") or []
    if not isinstance(filters, list):
        return
    text = normalize_text(question)
    mentioned = set(_CODE_WORD.findall(text)) | {normalize_text(code) for code in inherited_codes}
    markers = set(_CODE_WORD.findall(normalize_text(contract.get("title") or "")))
    markers.update(normalize_text(cue) for key in ("cues", "secondary_cues") for cue in contract.get(key) or ())
    markers.update(normalize_text(tbl) for tbl in extract_source_tables(contract.get("source_sql") or ""))
    cue_tokens = {
        tok
        for key in ("cues", "secondary_cues")
        for cue in contract.get(key) or ()
        for tok in _CODE_WORD.findall(normalize_text(cue))
    }
    compact_cues = {
        re.sub(r"\s+", "", normalize_text(cue))
        for key in ("cues", "secondary_cues")
        for cue in contract.get(key) or ()
        if isinstance(cue, str) and cue.strip()
    }
    explicit = explicit_code_filters(question, contract, catalog)
    groups, _ = requested_projection(question, [contract], catalog)
    inherited_norm = {normalize_text(code) for code in inherited_codes}
    mentioned_tokens = set(re.findall(r"[a-z0-9]+", text))
    definitions = contract.get("filters") or {}

    def _dim_keep_note(target_field: str) -> str:
        if target_field in groups:
            return f"giữ '{target_field}' trong dimensions"
        if groups:
            return f"KHÔNG thêm '{target_field}' vào dimensions (giữ đúng {', '.join(sorted(groups))})"
        return f"KHÔNG thêm '{target_field}' vào dimensions"

    for item in filters:
        if not isinstance(item, dict):
            continue
        for leaf in item.get("any", [item]):
            if not isinstance(leaf, dict):
                continue
            field = leaf.get("field")
            op = leaf.get("op")
            definition = definitions.get(field) or {}
            if definition.get("type") != "text":
                continue
            values = leaf.get("value")
            if not isinstance(values, (list, tuple)):
                values = (values,)
            aliases = definition.get("value_aliases") or (contract.get("value_aliases") or {}).get(field) or {}
            for value in values:
                if not isinstance(value, str):
                    continue
                code = normalize_text(value)
                if not code:
                    continue
                if code in explicit.get(field, ()) or code in inherited_norm:
                    continue
                if any(
                    normalize_text(str(target)) == code and has_word_cue(text, normalize_text(alias))
                    for alias, target in aliases.items()
                ):
                    continue
                if code in _PLACEHOLDER_FILTER_TOKENS and (
                    field in groups
                    or not _is_code_token(code)
                    and not re.search(rf"\b(?:ma|ten)\s+{re.escape(code)}\s+{re.escape(code)}\b", text)
                    and re.search(rf"\b(?:theo\s+(?:tung\s+)?(?:ma\s+|ten\s+)?|ma\s+|ten\s+){re.escape(code)}\b", text)
                ):
                    raise RequestPlanError(
                        "ungrounded_code_filter",
                        f"'{value}' chỉ là tên trường/loại thực thể, KHÔNG phải giá trị cụ thể cho '{field}'. "
                        f"Hãy BỎ điều kiện '{field}' khỏi filters (KHÔNG hỏi lại người dùng), {_dim_keep_note(field)} và gọi lại ngay.",
                    )
                if field in _STRICT_ENUM_FIELDS and op in ("eq", "contains", "in"):
                    spaced = code.replace("_", " ").strip()
                    enum_tokens = [
                        tok for tok in re.findall(r"[a-z0-9]+", spaced)
                        if len(tok) >= 3 and tok not in _ENUM_STOPWORDS
                    ]
                    if (
                        has_word_cue(text, code)
                        or (spaced != code and has_word_cue(text, spaced))
                        or any(tok in mentioned_tokens for tok in enum_tokens)
                    ):
                        continue
                    raise RequestPlanError(
                        "ungrounded_code_filter",
                        f"Giá trị lọc '{value}' của trường '{field}' không có trong câu hỏi hoặc ngữ cảnh. "
                        f"KHÔNG tự đoán/bịa giá trị cho '{field}' (KHÔNG hỏi lại người dùng); "
                        f"hãy BỎ điều kiện '{field}' khỏi filters, {_dim_keep_note(field)} và gọi lại ngay.",
                    )
                is_dataset_marker = code in markers or (
                    field in _CODE_ID_FIELDS
                    and (
                        code in cue_tokens
                        or code.replace(" ", "") in compact_cues
                        or (
                            not _is_code_token(code)
                            and op in ("eq", "in")
                            and (" " in code or any(ord(ch) > 127 for ch in value))
                        )
                    )
                )
                if is_dataset_marker:
                    raise RequestPlanError(
                        "ungrounded_code_filter",
                        f"'{value}' là tên bảng, loại chứng từ hoặc từ khóa của tập dữ liệu '{plan.get('dataset')}', "
                        f"KHÔNG phải giá trị của trường '{field}'. Hãy BỎ điều kiện '{field}' khỏi filters "
                        f"(KHÔNG hỏi lại người dùng), {_dim_keep_note(field)} và giữ các điều kiện ngày/lọc có căn cứ còn lại.",
                    )
                if not _CODE_WORD.fullmatch(code) or not _is_code_token(code):
                    continue
                if code in mentioned:
                    continue
                if leaf.get("op") == "contains" and definition.get("parent_prefix_fallback") and any(
                    code == candidate.rsplit("-", 1)[0] and "-" in candidate for candidate in mentioned - markers
                ):
                    continue
                raise RequestPlanError(
                    "ungrounded_code_filter",
                    f"Bộ lọc {field} dùng mã không được xác nhận trong câu hỏi hoặc ngữ cảnh. "
                    f"Chỉ giữ điều kiện có căn cứ (KHÔNG hỏi lại người dùng); nếu câu hỏi không nêu mã '{field}' cụ thể, "
                    f"hãy BỎ điều kiện '{field}' khỏi filters, {_dim_keep_note(field)} và gọi lại ngay.",
                )


def requested_turn_metrics(question: str, candidate_contracts: list[tuple[str, dict]], field_catalog: dict) -> dict[str, set[str]]:
    """Identify metrics explicitly requested by verb phrase or metric request_aliases across candidate contracts."""
    text = normalize_text(question).rstrip("?.!").rstrip()
    if not text or not candidate_contracts:
        return {}
    contracts_only = [c for _, c in candidate_contracts]
    verb_metrics = _requested_metrics(text, contracts_only, field_catalog)

    metric_to_datasets: dict[str, set[str]] = {}
    for ds_id, contract in candidate_contracts:
        for field, metric in (contract.get("metrics") or {}).items():
            if isinstance(metric, dict):
                metric_to_datasets.setdefault(field, set()).add(ds_id)
    matched_metrics = verb_metrics | _requested_metric_aliases(text, metric_to_datasets, field_catalog)
    return {m: metric_to_datasets[m] for m in matched_metrics if m in metric_to_datasets}


def _requested_metric_aliases(text, fields, field_catalog):
    alias_phrases: dict[str, set[str]] = {}
    for field in fields:
        for alias in (field_catalog.get(field) or {}).get("request_aliases") or ():
            if isinstance(alias, str) and (phrase := normalize_text(alias)):
                alias_phrases.setdefault(phrase, set()).add(field)

    matched_metrics = set()
    if alias_phrases:
        pattern = "|".join(re.escape(p) for p in sorted(alias_phrases, key=len, reverse=True))
        for match in re.finditer(rf"\b(?:{pattern})\b", text):
            if match[0].startswith("gia ") and text[:match.start()].rstrip().endswith("bang"):
                continue
            fields = alias_phrases[match[0]]
            if len(fields) == 1:
                matched_metrics.add(next(iter(fields)))
    return matched_metrics


def missing_turn_metrics(
    question: str,
    verified: list[dict],
    candidate_dataset_ids: list[str] | tuple[str, ...],
    config: dict | None,
) -> list[dict]:
    """Detect requested semantic metrics/datasets that were omitted across all verified calls in a turn."""
    if not config or not verified or not candidate_dataset_ids:
        return []
    semantic_calls = [v for v in verified if v.get("tool") in ("query_semantic_plan", "query_semantic_join")]
    if not semantic_calls:
        return []
    contracts = config.get("semantic_contracts") or {}
    catalog = config.get("field_catalog") or {}
    candidate_contracts = [
        (ds_id, contracts[ds_id])
        for ds_id in candidate_dataset_ids
        if isinstance(contracts.get(ds_id), dict)
    ]
    requested = requested_turn_metrics(question, candidate_contracts, catalog)
    if not requested:
        return []

    queried_metrics: set[str] = set()
    queried_datasets: set[str] = set()
    for item in semantic_calls:
        args = item.get("arguments") or {}
        if item.get("tool") == "query_semantic_plan":
            plan = args.get("plan_json") if "plan_json" in args else args
            if isinstance(plan, str):
                try:
                    import json
                    plan = json.loads(plan)
                except ValueError:
                    plan = {}
            if isinstance(plan, dict):
                if isinstance(plan.get("dataset"), str):
                    queried_datasets.add(plan["dataset"])
                queried_metrics.update(m for m in (plan.get("metrics") or ()) if isinstance(m, str))
        elif item.get("tool") == "query_semantic_join":
            legs = [args.get("left"), args.get("right"), *(args.get("extra_legs") or ())]
            for leg in legs:
                if isinstance(leg, dict):
                    if isinstance(leg.get("dataset"), str):
                        queried_datasets.add(leg["dataset"])
                    queried_metrics.update(m for m in (leg.get("metrics") or ()) if isinstance(m, str))
        res_cid = (item.get("result") or {}).get("contract_id") or ""
        for ds in res_cid.split("+"):
            if ds:
                queried_datasets.add(ds)

    missing = []
    for metric, ds_set in sorted(requested.items()):
        if metric in queried_metrics:
            continue
        if ds_set & queried_datasets:
            target_ds = sorted(ds_set & queried_datasets)
        elif len(requested) >= 2:
            target_ds = sorted(ds_set)
        else:
            continue
        label = (catalog.get(metric) or {}).get("label") or metric
        missing.append({"metric": metric, "label": label, "datasets": target_ds})
    return missing


def requested_projection(question: str, contracts: list[dict], catalog: dict) -> tuple[set[str], set[str]]:
    text = normalize_text(question).rstrip("?.!").rstrip()
    groups = _requested_groups(text, contracts, catalog)
    metrics = _requested_metrics(text, contracts, catalog)
    if groups:
        fields = {field for contract in contracts for field in contract.get("metrics") or {}}
        metrics.update(_requested_metric_aliases(text, fields, catalog))
    return groups, metrics


def require_grouped_metric_source(question: str, plan: dict, projections: dict, contracts: dict) -> None:
    """Reject a first grouped lookup that conflicts with an explicit grain and metric."""
    text = normalize_text(question)
    sources: dict[str, list[str]] = {}
    for dataset, projection in projections.items():
        grain_cues = contracts[dataset].get("grain_cues") or ()
        if projection["dimensions"] and any(has_word_cue(text, cue) for cue in grain_cues):
            for metric in projection["metrics"]:
                sources.setdefault(metric, []).append(dataset)
    if len(sources) != 1:
        return
    metric, datasets = next(iter(sources.items()))
    if metric not in (contracts.get(plan["dataset"], {}).get("metrics") or {}):
        raise RequestPlanError(
            "requested_metric_source_not_preserved",
            f"Nguồn đã chọn không có chỉ tiêu {metric}. "
            f"Chọn một dataset có chỉ tiêu và chiều nhóm đã nhận diện ({', '.join(datasets)}), rồi gọi lại.",
        )


def _require_grounded_currency_filter(question: str, plan: dict, contract: dict) -> None:
    """Reject currency='VND' filters when querying *_vnd converted metrics unless original currency is asked."""
    if not question or not isinstance(plan, dict) or not isinstance(contract, dict):
        return
    if "currency" not in (contract.get("filters") or {}):
        return
    if "currency" in (plan.get("dimensions") or ()):
        return
    metrics = [m for m in (plan.get("metrics") or ()) if isinstance(m, str)]
    if not any(m.endswith("_vnd") for m in metrics) or any(m.endswith("_orig") for m in metrics):
        return
    filters = plan.get("filters") or ()
    has_vnd_currency_filter = any(
        isinstance(f, dict)
        and f.get("field") == "currency"
        and (
            (f.get("op") == "eq" and isinstance(f.get("value"), str) and f["value"].strip().upper() == "VND")
            or (
                f.get("op") == "in"
                and isinstance(f.get("value"), (list, tuple))
                and [str(v).strip().upper() for v in f["value"]] == ["VND"]
            )
        )
        for f in filters
    )
    if not has_vnd_currency_filter:
        return
    norm_q = normalize_text(question)
    if _ORIGINAL_CURRENCY_VND_RE.search(norm_q):
        return
    raise RequestPlanError(
        "ungrounded_currency_filter",
        "Chỉ tiêu *_vnd đã được quy đổi về VND cho mọi giao dịch (kể cả USD/ngoại tệ). "
        "KHÔNG lọc currency='VND' khi người dùng hỏi số quy đổi VND; hãy BỎ bộ lọc currency và gọi lại ngay.",
    )


def _question_has_period_or_key(question: str, plan: dict, contract: dict, inherited_dates: tuple[str, ...] = ()) -> bool:
    if inherited_dates:
        return True
    norm_q = normalize_text(question or "")
    if _EXPLICIT_DATE_OR_YEAR.search(norm_q) or _MONTH.search(question or "") or _RELATIVE_PERIOD_CUE.search(norm_q) or _LATEST_CUE.search(norm_q):
        return True
    plan_filters = plan.get("filters") or ()
    eq_fields = {f.get("field") for f in plan_filters if isinstance(f, dict) and f.get("op") == "eq"}
    doc_key_fields = {
        f.get("field")
        for f in plan_filters
        if isinstance(f, dict)
        and (
            f.get("op") == "eq"
            or (f.get("op") == "in" and isinstance(f.get("value"), (list, tuple)) and 1 <= len(f["value"]) <= 50)
        )
    }
    doc_keys = set(contract.get("document_key_filters") or ())
    latest_keys = set(contract.get("latest_lookup_filters") or ())
    if doc_key_fields & doc_keys:
        return True
    if (eq_fields & latest_keys) and _LATEST_CUE.search(norm_q):
        return True
    return False


def require_semantic_request(
    question: str,
    plans: list[dict],
    config: dict,
    *,
    joined: bool = False,
    inherited_codes=(),
    inherited_dates: tuple[str, ...] = (),
    require_question_period: bool = False,
) -> None:
    """Check recognized requirements after normalization and before DB execution."""
    contracts = [config.get("semantic_contracts", {}).get(plan.get("dataset"), {}) for plan in plans]
    catalog = config.get("field_catalog") or {}
    for plan, contract in zip(plans, contracts):
        if not joined or contract.get("require_bounded_date", True):
            date_fields = {field for field, meta in (contract.get("filters") or {}).items() if meta.get("type") == "date"}
            require_explicit_month(question, plan, date_fields)
    if not joined and contracts[0].get("require_bounded_date", True) and question:
        c0 = contracts[0]
        d_fields = set(c0.get("bounded_date_fields") or [c0.get("date_field", "day")])
        plan_filters = plans[0].get("filters") or ()
        has_date_bound = any(
            isinstance(f, dict) and f.get("field") in d_fields and f.get("op") in ("eq", "gte", "lte")
            for f in plan_filters
        )
        if not has_date_bound:
            eq_fields = {f.get("field") for f in plan_filters if isinstance(f, dict) and f.get("op") == "eq"}
            doc_key_fields = {
                f.get("field")
                for f in plan_filters
                if isinstance(f, dict)
                and (
                    f.get("op") == "eq"
                    or (f.get("op") == "in" and isinstance(f.get("value"), (list, tuple)) and 1 <= len(f["value"]) <= 50)
                )
            }
            doc_keys = set(c0.get("document_key_filters") or ())
            latest_keys = set(c0.get("latest_lookup_filters") or ())
            if not (doc_key_fields & doc_keys) and (eq_fields & latest_keys) and not _LATEST_CUE.search(normalize_text(question)):
                raise RequestPlanError(
                    "bounded_date_range_required",
                    "Câu hỏi không nêu khoảng ngày hoặc yêu cầu tra giao dịch gần nhất; hãy hỏi lại người dùng khoảng thời gian cần xem.",
                )
        elif require_question_period and not _question_has_period_or_key(question, plans[0], c0, inherited_dates):
            notes_low = normalize_text(c0.get("notes") or "")
            is_snapshot_or_forecast = any(
                tok in notes_low for tok in ("du bao", "tuong lai", "snapshot", "mac dinh")
            )
            if not is_snapshot_or_forecast:
                raise RequestPlanError(
                    "ungrounded_date_range",
                    "Câu hỏi chưa nêu ngày, tháng, năm hoặc khoảng thời gian cụ thể. "
                    "TUYỆT ĐỐI KHÔNG tự chọn ngày/tháng mặc định — hãy trả lời ngay JSON hỏi lại người dùng khoảng thời gian cần xem với \"source_ids\": [].",
                )

    groups, metrics = requested_projection(question, contracts, catalog)
    selected_dims = {field for plan in plans for field in plan.get("dimensions", []) if isinstance(field, str)}
    selected_metrics = {field for plan in plans for field in plan.get("metrics", []) if isinstance(field, str)}
    missing_groups = groups - selected_dims
    missing_metrics = metrics - selected_metrics
    extra_groups = set()
    if groups and not joined:
        metric_defs = contracts[0].get("metrics") or {}
        dim_defs = contracts[0].get("dimensions") or {}
        allowed_units = {(metric_defs.get(field) or {}).get("unit_dimension") for field in (metrics or selected_metrics)}
        fixed = {
            item.get("field") for item in plans[0].get("filters", [])
            if isinstance(item, dict) and item.get("op") == "eq" and isinstance(item.get("field"), str)
        }
        allowed_pair_names = {
            cand
            for g in groups
            for cand in (
                f"{g}_name",
                f"{g}_name_en",
                "employee_name" if g == "employee_code" else "",
                "status_name" if g == "status" else "",
                "price_list_name" if g == "price_list_id" else "",
            )
            if cand and cand in dim_defs
        }
        extra_groups = selected_dims - groups - allowed_units - fixed - allowed_pair_names
    hints = []
    for fields, label in (
        (missing_groups, "Thêm đúng chiều nhóm vào dimensions"),
        (extra_groups, "Bỏ chiều nhóm ngoài yêu cầu khỏi dimensions"),
        (missing_metrics, "Thêm đúng chỉ tiêu vào metrics"),
    ):
        if fields:
            hints.append(f"{label}: {', '.join(sorted(fields))}.")
    if hints:
        raise RequestPlanError("requested_projection_not_preserved", " ".join(hints))
    if not joined:
        _require_explicit_codes(normalize_text(question), plans[0], contracts[0], catalog)
    for plan, contract in zip(plans, contracts):
        _require_grounded_currency_filter(question, plan, contract)
        _require_grounded_codes(question, plan, contract, catalog, inherited_codes)


def _ranked_enrichment_request(question: str):
    text = normalize_text(question)
    ranking, separator, _ = text.partition(" kem ")
    match = re.search(r"\btop\s+(\d{1,3})\b", ranking)
    if separator and match and not re.search(r"\b(?:chi(?! tieu\b)|phai co|du dieu kien)\b", text):
        return ranking, int(match[1])
    return None


def require_ranked_anchor(question: str, plan: dict, config: dict, verified: list[dict]) -> None:
    """Establish the requested ranking before standalone enrichment calls."""
    request = _ranked_enrichment_request(question)
    if not request:
        return
    ranking, cap = request
    catalog = config.get("field_catalog") or {}
    metrics = {name for contract in (config.get("semantic_contracts") or {}).values()
               for name in (contract.get("metrics") or {})}
    fields = {
        name for name in metrics if (definition := catalog.get(name))
        if any(has_word_cue(ranking, normalize_text(cue))
               for cue in [definition.get("label", ""), *definition.get("request_aliases", ())] if cue)
    }
    if len(fields) != 1:
        return
    field = next(iter(fields))

    def ranks(candidate):
        if not isinstance(candidate, dict):
            return False
        ordering = candidate.get("order_by") or []
        return (candidate.get("limit") == cap and field in (candidate.get("metrics") or ())
                and isinstance(ordering, list) and bool(ordering)
                and isinstance(ordering[0], dict) and ordering[0].get("field") == field)

    if ranks(plan):
        return
    for item in verified:
        result = item.get("result") or {}
        rows = result.get("rows") or []
        if not rows or len(rows) > cap or (len(rows) < cap and result.get("has_more")):
            continue
        arguments = item.get("arguments") or {}
        if item.get("tool") == "query_semantic_join" and field in rows[0]:
            return
        if item.get("tool") == "query_semantic_plan":
            candidate = arguments.get("plan_json", arguments)
            if isinstance(candidate, str):
                import json
                candidate = json.loads(candidate)
            if ranks(candidate):
                return
    raise RequestPlanError(
        "ranked_anchor_required",
        f"Trước hết lấy Top {cap} theo {field} ở tập dữ liệu có chỉ tiêu đó, "
        "rồi tra chỉ tiêu bổ sung theo đúng các mã đã xác minh. Có thể dùng LEFT JOIN với tập xếp hạng ở left.",
    )


def preserve_ranked_enrichment(question: str, plan: dict, config: dict) -> None:
    """Preserve entity rank for explicit Top N requests with attached metrics."""
    request = _ranked_enrichment_request(question)
    if not request:
        return
    ranking, cap = request
    legs = [plan["left"], plan["right"], *plan.get("extra_legs", [])]
    key = plan["join_on"]
    layout = build_join_output_layout(legs, key)
    ordering = plan.get("order_by")
    left_metrics = layout["leg_metric_outputs"][0]
    if isinstance(ordering, list) and ordering and isinstance(ordering[0], dict):
        sort_field = ordering[0].get("field")
    else:
        sort_field = left_metrics[0] if ordering is None and left_metrics else None
    catalog = config.get("field_catalog") or {}
    contracts = config.get("semantic_contracts") or {}
    unscoped_units = {
        unit
        for leg in legs
        for metric in leg.get("metrics", ())
        if (unit := contracts.get(leg.get("dataset"), {}).get("metrics", {}).get(metric, {}).get("unit_dimension"))
        and unit != key
        and not any(f.get("field") == unit and f.get("op") == "eq" for f in leg.get("filters", ()))
    }
    if unscoped_units:
        raise RequestPlanError(
            "ranked_enrichment_unit_required",
            f"Chỉ tiêu bổ sung cần tách theo {', '.join(sorted(unscoped_units))}. "
            "Dùng đơn vị tường minh nếu yêu cầu đã nêu. Nếu chỉ tiêu xếp hạng đã cùng đơn vị, lấy Top N trước, "
            "sau đó tra chỉ tiêu bổ sung theo từng đơn vị trên đúng tập mã Top N bằng query_semantic_plan. "
            "Nếu chỉ tiêu xếp hạng có nhiều đơn vị, hỏi rõ đơn vị áp dụng.",
        )
    ranking_fields = {
        name for index, field, name in layout["metric_sources"]
        if any(has_word_cue(ranking, label) for label in _field_names(
            field, contracts.get(legs[index].get("dataset"), {}), catalog
        ))
    }
    # A unique metric named in the ranking clause determines the anchor,
    # independently of how the model arranged the enrichment legs.
    if (len(ranking_fields) == 1 and all(leg.get("dimensions") == [key] for leg in legs)
            and len(ordering or []) <= 1 and 1 <= cap <= config.get("limits", {}).get("rows", 50)):
        metric = next(iter(ranking_fields))
        index, field, _ = next(source for source in layout["metric_sources"] if source[2] == metric)
        direction = "asc" if re.search(r"\b(?:(?:thap|it|nho|ngan) nhat|tang dan)\b", ranking) else "desc"
        anchored = [legs[index], *(leg for offset, leg in enumerate(legs) if offset != index)]
        plan.update(left=anchored[0], right=anchored[1], join_type="left", limit=cap)
        if len(anchored) == 3:
            plan["extra_legs"] = anchored[2:]
        anchored_metrics = build_join_output_layout(anchored, key)["metric_sources"]
        output = next(output for leg_index, name, output in anchored_metrics if leg_index == 0 and name == field)
        plan["order_by"] = [{"field": output, "direction": direction}]
        return
    if (plan.get("join_type") != "left" or any(leg.get("dimensions") != [key] for leg in legs)
            or sort_field not in left_metrics or (ranking_fields and sort_field not in ranking_fields)
            or plan.get("limit") != cap):
        target = f" ({', '.join(sorted(ranking_fields))})" if ranking_fields else ""
        raise RequestPlanError(
            "ranked_enrichment_not_preserved",
            f"Đặt tập gốc chứa chỉ tiêu xếp hạng{target} ở left, dùng LEFT JOIN, "
            f"dimensions=[{key}] ở mọi vế và order_by/limit={cap} ở ngoài. "
            "Đưa các chỉ tiêu bổ sung vào right và extra_legs để mỗi mã có một dòng.",
        )


def is_intentional_ranked_request(question: str, returned_rows: int | None, plan: dict) -> bool:
    text = normalize_text(question)
    if not plan.get("order_by") or re.search(r"\b(?:tat ca|toan bo)\b", text):
        return False
    match = _RANKED_LIST.search(text)
    if match:
        words = match.group().split()
        count = words[1] if words[0] == "top" else words[0]
        requested = 1 if count == "mot" else int(count)
    elif _FIRST_RANK.search(text) and not _LIST_REQUEST.search(text):
        requested = 1
    elif (singular := _SINGULAR_RANK.search(text)) and not _LIST_REQUEST.search(text):
        order = plan["order_by"][0]
        direction = "asc" if singular[1] in ("thap", "it") else "desc"
        if order.get("field") not in (plan.get("metrics") or ()) or order.get("direction") != direction:
            return False
        requested = 1
    else:
        return False
    return requested == returned_rows == plan.get("limit")


def has_explicit_row_limit(question: str) -> bool:
    """Return True only when the user explicitly asks for a capped/top/latest subset."""
    text = normalize_text(question)
    return bool(
        _EXPLICIT_ROW_COUNT.search(text)
        or _RANKED_LIST.search(text)
        or _FIRST_RANK.search(text)
        or _SINGULAR_RANK.search(text)
        or _LATEST_CUE.search(text)
    )


def requests_full_list(question: str) -> bool:
    text = normalize_text(question)
    return bool(_LIST_REQUEST.search(text) and not _EXPLICIT_ROW_COUNT.search(text))


def requests_full_grouping(question: str, contracts: list[dict], catalog: dict) -> bool:
    text = normalize_text(question).rstrip("?.!").rstrip()
    if _EXPLICIT_ROW_COUNT.search(text):
        return False
    if _requested_groups(text, contracts, catalog):
        return True
    stripped = re.sub(
        r"(?:\s+\([^)]*\))?(?:\s+(?:trong\s+(?:thang|nam)|tu\s+ngay|ngay|cua|tai|o)\b.*)?$",
        "",
        text,
    ).strip()
    return bool(stripped and _requested_groups(stripped, contracts, catalog))


def explicit_named_filter_group(question: str, contract: dict) -> list[dict] | None:
    """Bind simple list requests whose entire predicate is named in the contract."""
    named = contract.get("named_filters") or {}
    subject = named.get("subject")
    predicates = {normalize_text(phrase): predicate for phrase, predicate in (named.get("predicates") or {}).items()}
    if not subject or len(predicates) < 2:
        return None
    text = normalize_text(question).rstrip("?.!").rstrip()
    subject_pattern = re.escape(normalize_text(subject))
    prefix = (
        r"(?:(?:liet ke|danh sach|cho xem) )?"
        r"(?:(?:tat ca|toan bo) )?"
        rf"(?:(?:cac |nhung )?{subject_pattern} (?:nao )?la |(?:cac |nhung ))?"
    )
    atoms = "|".join(re.escape(phrase) for phrase in sorted(predicates, key=len, reverse=True))
    match = re.fullmatch(
        rf"{prefix}(?P<expression>(?:{atoms})(?: hoac (?:{atoms})){{1,{MAX_OR_BRANCHES - 1}}})(?: trong he thong)?",
        text,
    )
    if not match:
        return None
    leaves = [dict(predicates[phrase]) for phrase in match["expression"].split(" hoac ")]
    if len({leaf["field"] for leaf in leaves}) != len(leaves):
        return None
    return [{"any": leaves}]


def require_explicit_month(question: str, plan: dict, date_fields: set[str]) -> None:
    """Fail closed when an explicit calendar month is dropped or changed."""
    months = _MONTH.findall(question or '')
    if not months:
        return
    if len(months) != 1 or not isinstance(plan, dict):
        raise PlanError('unsupported_requested_period')
    month, year = map(int, months[0])
    if not 1 <= month <= 12 or not 1 <= year <= 9999:
        raise PlanError('unsupported_requested_period')
    start = f'{year:04d}-{month:02d}-01'
    end = f'{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}'
    filters = plan.get('filters', [])
    if not isinstance(filters, list):
        raise PlanError('requested_period_not_preserved')
    dates = [(f.get('field'), f.get('op'), f.get('value')) for f in filters if isinstance(f, dict)]
    starts = [(f, v) for f, op, v in dates if op == 'gte' and v == start]
    ends = [(f, v) for f, op, v in dates if op == 'lte' and v == end]
    if len(starts) != 1 or len(ends) != 1 or starts[0][0] != ends[0][0] or starts[0][0] not in date_fields:
        raise PlanError('requested_period_not_preserved')
