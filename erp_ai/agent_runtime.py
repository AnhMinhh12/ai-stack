"""Async runtime adapters; no credentials are returned or logged."""
from collections import OrderedDict
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .agent import Limits, run_agent
from .agent_backend import ReportBackend
from .export_files import requests_complete_excel
from .observability import schedule_erp_trace
from .semantic_executor import execute_plan
from .semantic_model import load_erp_config
from .semantic_normalizer import parse_plan_arguments
from .semantic_query import excel_row_limit
from .semantic_request import requests_full_grouping, requests_full_list

_SESSION_LOCK = threading.Lock()
_SESSION_STATE_CACHE: OrderedDict[tuple[str, str], tuple[float, dict, dict | None]] = OrderedDict()
_SESSION_MAX_CHATS = 512
_SESSION_TTL_SEC = 7200.0


@dataclass(frozen=True)
class _ExcelQueryLimits:
    rows: int
    seconds: float


def _session_key(user, chat_id: str) -> tuple[str, str] | None:
    cid = str(chat_id or "").strip()
    if not cid or not isinstance(user, dict):
        return None
    uid = str(user.get("id") or user.get("email") or "").strip()
    return (uid, cid) if uid else None


def _get_session_state(user, chat_id: str, history, grant: dict) -> dict | None:
    key = _session_key(user, chat_id)
    if not key:
        return None
    now = time.monotonic()
    with _SESSION_LOCK:
        entry = _SESSION_STATE_CACHE.get(key)
        if not entry:
            return None
        ts, cached_grant, state = entry
        if now - ts > _SESSION_TTL_SEC:
            _SESSION_STATE_CACHE.pop(key, None)
            return None
        previous_question = next(
            (message.get("content") for message in reversed(history) if message.get("role") == "user"),
            None,
        )
        if cached_grant != grant or not state or state.get("question") != previous_question:
            return None
        _SESSION_STATE_CACHE.move_to_end(key)
        return state


def _save_session_state(user, chat_id: str, grant: dict, state: dict | None, started: float) -> None:
    key = _session_key(user, chat_id)
    if not key:
        return
    with _SESSION_LOCK:
        previous = _SESSION_STATE_CACHE.get(key)
        if previous and previous[0] > started:
            return
        _SESSION_STATE_CACHE[key] = (started, grant, state)
        _SESSION_STATE_CACHE.move_to_end(key)
        while len(_SESSION_STATE_CACHE) > _SESSION_MAX_CHATS:
            _SESSION_STATE_CACHE.popitem(last=False)


def _extract_inline_tool_calls(message, tools):
    """Recover Qwen <tool_call> or bare JSON tool blocks if vLLM left them in message content."""
    if not tools or message.get("tool_calls"):
        return message
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        return message
    allowed = {t["function"]["name"] for t in tools if isinstance(t, dict) and isinstance(t.get("function"), dict)}
    decoder = json.JSONDecoder()
    recovered = []

    def _append_obj(obj):
        if not isinstance(obj, dict):
            return
        name = obj.get("name")
        arguments = obj.get("arguments")
        if not isinstance(name, str) or name not in allowed or arguments is None:
            return
        arg_str = json.dumps(arguments, ensure_ascii=False) if isinstance(arguments, dict) else str(arguments)
        recovered.append({"id": f"call_inline_{len(recovered)}", "type": "function",
                          "function": {"name": name, "arguments": arg_str}})

    if "<tool_call>" in content:
        for m in re.finditer(r"<tool_call>\s*", content):
            start = m.end()
            try:
                obj, _ = decoder.raw_decode(content, start)
            except ValueError:
                end_tag = content.find("</tool_call>", start)
                snippet = (content[start:end_tag] if end_tag != -1 else content[start:]).strip()
                try:
                    obj, _ = decoder.raw_decode(snippet + "}", 0)
                except ValueError:
                    continue
            _append_obj(obj)
    else:
        stripped = content.strip()
        if stripped.startswith("```"):
            stripped = re.sub(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", "", stripped).strip()
        if stripped.startswith("{"):
            try:
                obj, end = decoder.raw_decode(stripped, 0)
                if not stripped[end:].strip():
                    _append_obj(obj)
            except ValueError:
                pass

    if recovered:
        message = dict(message, content=None, tool_calls=recovered)
    return message


class QwenClient:
    def __init__(self, client, model):
        self.client, self.model = client, model

    async def __call__(self, messages, tools):
        payload = {
            "model": self.model, "messages": messages,
            "temperature": 0, "max_tokens": 700, "stream": False
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
            payload["parallel_tool_calls"] = False
        response = await self.client.post("chat/completions", json=payload)
        response.raise_for_status()
        return _extract_inline_tool_calls(response.json()["choices"][0]["message"], tools)


def _resolve_dsn() -> str:
    dsn = os.getenv("HTMP_AGENT_DB_DSN", "").strip()
    if dsn:
        return dsn
    host = os.getenv("HTMP_DB_HOST", "").strip()
    user = os.getenv("HTMP_DB_USER", "").strip()
    password = os.getenv("HTMP_DB_PASSWORD", "")
    if not (host and user and password):
        return ""
    port = os.getenv("HTMP_DB_PORT", "5410").strip() or "5410"
    dbname = os.getenv("HTMP_DB_NAME", "3SERP_HTMP_DATA").strip() or "3SERP_HTMP_DATA"
    return f"host={host} port={port} dbname={dbname} user={user} password={password}"


async def query(sql, parameters, limits):
    import psycopg
    from psycopg.rows import dict_row
    dsn = _resolve_dsn()
    async with await psycopg.AsyncConnection.connect(dsn, connect_timeout=5, row_factory=dict_row) as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET TRANSACTION READ ONLY")
            await cur.execute("SELECT set_config('statement_timeout', %s, true)", (str(min(20000, int(limits.seconds*1000))),))
            await cur.execute("SELECT set_config('lock_timeout', '1000', true)")
            await cur.execute(sql, parameters)
            return await cur.fetchmany(limits.rows + 1)


async def _attach_complete_excel(result, question, user, backend, limits):
    """Expand one verified table with the same explicit grant and normalized plan."""
    if result.get("status") not in ("answered", "partial") or not user:
        return
    if "*" in backend.grants or not any(
        principal in backend.grants for principal in (str(user.get("id", "")), str(user.get("email", "")).lower())
    ):
        return
    tables = [block for block in result.get("blocks", []) if block.get("type") == "table"]
    items = result.get("verified_results") or []
    if len(tables) != 1 or len(items) != 1:
        return
    item, table = items[0], tables[0]
    preview = item["result"]
    total = table.get("total_rows")
    if (not table.get("has_more") or table.get("ranked_top")
            or type(total) is not int or total <= len(preview["rows"])):
        return
    if table.get("source_ids") != [source["id"] for source in preview.get("sources", [])]:
        return

    if item.get("tool") != "query_semantic_plan":
        if not requests_complete_excel(question) or total != preview.get("summary", {}).get("total_records"):
            return
        try:
            full = await backend.export_report(
                item["tool"], item["arguments"], user, _ExcelQueryLimits(total, min(limits.seconds, 20)),
            )
        except Exception:
            return
        if (full and not full["has_more"] and full["summary"].get("total_records") == total
                and full["sources"] == preview["sources"] and len(full["rows"]) == total
                and full["rows"][:len(preview["rows"])] == preview["rows"]):
            table["excel_rows"] = full["rows"]
        return

    if result["status"] != "partial" or total != preview.get("total_rows"):
        return

    grant = backend.grant(user)
    try:
        plan = parse_plan_arguments(item["arguments"])
        contracts = backend.config["semantic_contracts"]
        contract = contracts[plan["dataset"]]
        complete_excel_requested = requests_complete_excel(question)
        if total > (excel_row_limit(contract) if complete_excel_requested else 200):
            return
        if not (
            complete_excel_requested or requests_full_list(question)
            or requests_full_grouping(question, [contract], backend.config.get("field_catalog") or {})
        ):
            return
        full = await execute_plan(
            dict(plan, limit=total), contracts=contracts,
            allowed_contracts=set(grant.get("semantic_datasets", [])), erp_user_id=grant.get("erp_user_id"),
            db=backend.db, limits=_ExcelQueryLimits(total, min(limits.seconds, 20 if total > 200 else 10)),
            for_excel=True,
        )
    except Exception:
        # Preserve the verified preview when the full snapshot is unavailable.
        return
    rows = full["rows"]
    preview_rows = preview["rows"]
    if (
        full["status"] in ("complete", "missing") and full["contract_id"] == preview["contract_id"]
        and full["contract_version"] == preview["contract_version"]
        and full["applied_filters"] == preview.get("applied_filters", plan.get("filters", []))
        and full["total_rows"] == total == len(rows) and rows[:len(preview_rows)] == preview_rows
    ):
        table["excel_rows"] = rows


async def answer(question, user, history=(), on_status=None, chat_id=""):
    import httpx
    if os.getenv("HTMP_AGENT_ENABLED") in ("disabled", "-1"):
        return {"status": "disabled", "answer": "Luồng ERP nhiều lượt chưa được bật."}
    dsn = _resolve_dsn()
    if not dsn:
        return {"status": "configuration_error", "answer": "Chưa cấu hình kết nối ERP staging chỉ đọc."}
    root = Path(os.environ.get("HTMP_AGENT_ROOT", "/app/backend" if Path("/app/backend/config/erp-agent.json").exists() else Path(__file__).resolve().parents[1]))
    config = load_erp_config(root)
    grants = json.loads(os.getenv("HTMP_AGENT_GRANTS", "{}"))
    if not grants:
        all_reports = [r["id"] for r in config.get("reports", [])]
        all_datasets = [
            key for key, value in config.get("semantic_contracts", {}).items()
            if isinstance(value, dict) and value.get("status") == "approved"
        ]
        shared_uid = os.getenv("HTMP_ERP_SHARED_USER_ID", "11")
        uid = int(shared_uid) if shared_uid.isdecimal() and int(shared_uid) > 0 else 11
        grants = {"*": {"erp_user_id": uid, "reports": all_reports, "semantic_datasets": all_datasets}}
    backend = ReportBackend(root, config, grants, query)
    if not backend.authorized(user):
        return {"status": "forbidden", "answer": "Chưa được cấp quyền cho báo cáo này."}
    base = os.getenv("HTMP_AGENT_MODEL_URL", "http://vllm:8000/v1/").rstrip("/") + "/"
    key = os.getenv("VLLM_API_KEY", "")
    limits_obj = Limits(**config["limits"])
    grant = backend.grant(user)
    started = time.monotonic()
    started_epoch = time.time()
    model_name = os.getenv("HTMP_AGENT_MODEL", "qwen2.5-14b")
    prior_state = _get_session_state(user, chat_id, history, grant)
    async with httpx.AsyncClient(base_url=base, headers={"Authorization": "Bearer " + key},
                                timeout=float(limits_obj.seconds), follow_redirects=False, trust_env=False) as client:
        result = await run_agent(question, user=user, model=QwenClient(client, model_name),
                                 backend=backend, limits=limits_obj, history=history, on_status=on_status, prior_state=prior_state)
    await _attach_complete_excel(result, question, user, backend, limits_obj)
    _save_session_state(user, chat_id, grant, result.pop("session_state", None), started)
    schedule_erp_trace(
        question=question,
        result=result,
        user=user,
        chat_id=chat_id,
        model=model_name,
        started_epoch=started_epoch,
        ended_epoch=time.time(),
        history_turns=len(history or ()),
    )
    return result
