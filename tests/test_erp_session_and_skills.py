import time
import unittest

from erp_ai.session_store import SessionStateStore, grant_fingerprint
from erp_ai.skill_registry import SkillRegistry, SkillSpec, build_default_skill_registry


class _FakeRedis:
    def __init__(self, *, fail=False):
        self.data = {}
        self.ttls = {}
        self.fail = fail

    def get(self, key):
        if self.fail:
            raise ConnectionError("redis down")
        return self.data.get(key)

    def setex(self, key, ttl, value):
        if self.fail:
            raise ConnectionError("redis down")
        self.data[key] = value
        self.ttls[key] = ttl

    def delete(self, key):
        if self.fail:
            raise ConnectionError("redis down")
        self.data.pop(key, None)


class _FakeBackend:
    def __init__(self, grants):
        self._grants = grants

    def grant(self, user):
        uid = (user or {}).get("id")
        return self._grants.get(uid, {})

    def retrieve(self, *args, **kwargs):
        return {"recommended_datasets": ["purchase_requests"]}

    def execute(self, *args, **kwargs):
        return {"rows": []}


class SessionStoreAndSkillRegistryTests(unittest.TestCase):
    def test_redis_persistence_survives_store_restart_and_isolates_grant(self):
        fake_redis = _FakeRedis()
        user = {"id": "u-100", "email": "buyer@htmp.com.vn"}
        grant_a = {"erp_user_id": 11, "datasets": ["purchase_requests"]}
        grant_b = {"erp_user_id": 12, "datasets": ["sales_order_lines"]}
        state = {
            "question": "gửi cho t phiếu yêu cầu mua hàng ngày 11/12/2026",
            "result_entities": {"so_ct": ["001-2612-000095", "001-2612-000096"]},
        }
        history = [{"role": "user", "content": state["question"]}]

        store1 = SessionStateStore(redis_client=fake_redis, ttl_sec=3600)
        where = store1.save(user, "chat-42", grant_a, state, started_epoch=1000.0)
        self.assertEqual(where, "redis")
        self.assertEqual(len(fake_redis.data), 1)
        # Ensure raw user email/id is not leaked in Redis key name
        key_name = next(iter(fake_redis.data.keys()))
        self.assertNotIn("buyer@htmp.com.vn", key_name)
        self.assertNotIn("u-100", key_name)
        self.assertIn(grant_fingerprint(grant_a), key_name)

        # Simulate container restart with fresh in-memory cache but same Redis
        store2 = SessionStateStore(redis_client=fake_redis, ttl_sec=3600)
        loaded = store2.get(user, "chat-42", history, grant_a)
        self.assertEqual(loaded, state)
        # Different grant must NOT see previous session state
        self.assertIsNone(store2.get(user, "chat-42", history, grant_b))

    def test_stale_write_does_not_overwrite_newer_state(self):
        fake_redis = _FakeRedis()
        store = SessionStateStore(redis_client=fake_redis, ttl_sec=3600)
        user = {"id": "u-1"}
        grant = {"erp_user_id": 11}
        newer = {"question": "q2", "result_entities": {"so_ct": ["NEW"]}}
        older = {"question": "q1", "result_entities": {"so_ct": ["OLD"]}}

        self.assertEqual(store.save(user, "c1", grant, newer, started_epoch=2000.0), "redis")
        self.assertEqual(store.save(user, "c1", grant, older, started_epoch=1500.0), "stale")
        self.assertEqual(store.get(user, "c1", [{"role": "user", "content": "q2"}], grant), newer)

    def test_redis_failure_falls_back_to_memory_safely(self):
        broken_redis = _FakeRedis(fail=True)
        store = SessionStateStore(redis_client=broken_redis, ttl_sec=3600)
        user = {"id": "u-2"}
        grant = {"erp_user_id": 11}
        state = {"question": "q-fallback", "result_entities": {"ma_vt": ["ABS014B"]}}

        where = store.save(user, "c2", grant, state, started_epoch=time.time())
        self.assertEqual(where, "memory_fallback")
        loaded = store.get(user, "c2", [{"role": "user", "content": "q-fallback"}], grant)
        self.assertEqual(loaded, state)

    def test_skill_registry_enforces_acl_and_supports_extension(self):
        backend = _FakeBackend({"u-erp": {"datasets": ["purchase_requests"], "reports": []}})
        reg = build_default_skill_registry(backend=backend)
        self.assertEqual(reg.names(), ("erp_mes_readonly",))

        erp_user = {"id": "u-erp"}
        guest_user = {"id": "u-guest"}
        self.assertEqual([s.name for s in reg.list_for_user(erp_user)], ["erp_mes_readonly"])
        self.assertEqual(reg.list_for_user(guest_user), [])

        # Plug in a second skill without touching ERP skill
        reg.register(
            SkillSpec(
                name="internal_doc_rag",
                version="0.1",
                description="Tra cứu quy trình nội bộ ISO có ACL.",
                capabilities=("doc_search",),
                read_only=True,
                acl_check=lambda u, _ctx: bool(u and u.get("id") in ("u-erp", "u-guest")),
                retrieve=lambda q: [],
                execute=lambda q: {},
                verify=lambda r: r,
                present=lambda r: r,
            )
        )
        self.assertEqual([s.name for s in reg.list_for_user(erp_user)], ["erp_mes_readonly", "internal_doc_rag"])
        self.assertEqual([s.name for s in reg.list_for_user(guest_user)], ["internal_doc_rag"])

    def test_explicit_named_filter_group_accepts_tat_ca_prefix(self):
        from erp_ai.semantic_request import explicit_named_filter_group

        contract = {
            "named_filters": {
                "subject": "kho",
                "predicates": {
                    "kho QC": {"field": "qc_flag", "op": "eq", "value": "Có"},
                    "kho NG": {"field": "ng_flag", "op": "eq", "value": "Có"},
                },
            }
        }
        filters = explicit_named_filter_group("Liệt kê tất cả kho QC hoặc kho NG", contract)
        self.assertIsNotNone(filters)
        self.assertEqual(len(filters), 1)
        self.assertIn("any", filters[0])
        self.assertEqual(len(filters[0]["any"]), 2)

    def test_presentation_adds_verified_status_breakdown_and_followup_hint(self):
        from erp_ai.presentation import receipt_blocks

        config = {
            "semantic_contracts": {
                "purchase_requests": {
                    "title": "Tổng hợp phiếu yêu cầu / đề nghị mua hàng (PR0: ph91/ct91)",
                    "document_key_filters": ["so_ct"],
                    "metrics": {"quantity": {"aggregate": "sum", "unit_dimension": "unit"}},
                }
            }
        }
        verified = [
            {
                "tool": "query_semantic_plan",
                "arguments": {"dataset": "purchase_requests", "dimensions": ["so_ct", "status_name", "unit"], "metrics": ["quantity"]},
                "result": {
                    "contract_id": "purchase_requests",
                    "status": "complete",
                    "has_more": False,
                    "sources": [{"id": "s1", "label": "PR0"}],
                    "rows": [
                        {"so_ct": "001-2612-000095", "status_name": "Chờ duyệt", "unit": "PCS", "quantity": 11},
                        {"so_ct": "001-2612-000096", "status_name": "GĐ duyệt", "unit": "PCS", "quantity": 5},
                    ],
                },
            }
        ]
        blocks = receipt_blocks("gửi phiếu yêu cầu mua hàng ngày 11/12/2026", verified, "answered", config=config)
        summary = next(b["text"] for b in blocks if b["type"] == "summary")
        self.assertIn("Trạng thái: 1 Chờ duyệt, 1 GĐ duyệt.", summary)
        self.assertIn("hỏi tiếp để xem chi tiết vật tư", summary)
        self.assertIn("Đây là bảng tra cứu. Chưa có bản in gốc từ ERP", summary)

    def test_doc_rag_skill_enforces_fail_closed_acl_and_citations(self):
        from erp_ai.doc_rag_skill import InternalDocRAGSkill, build_doc_chunk_point, build_qdrant_acl_filter

        docs = [
            {
                "doc_id": "SOP-QC-01",
                "chunk_id": "SOP-QC-01#0",
                "title": "Quy trình kiểm tra IQC",
                "section": "Mục 4.2",
                "revision": "03",
                "updated": "2026-10-15",
                "department": "qc",
                "access": "restricted",
                "allowed_roles": ["qc_engineer"],
                "allowed_departments": ["qc"],
                "excerpt": "Lấy mẫu theo AQL 0.65 cho lô nhựa nguyên sinh.",
                "score": 0.91,
            },
            {
                "doc_id": "HR-SAL-01",
                "chunk_id": "HR-SAL-01#0",
                "title": "Quy chế lương mật",
                "department": "hr",
                "access": "restricted",
                "allowed_roles": ["hr_director"],
                "excerpt": "Dữ liệu lương nội bộ chỉ dành cho BGĐ.",
                "score": 0.95,
            },
            {
                "doc_id": "ISO-ALL-01",
                "chunk_id": "ISO-ALL-01#0",
                "title": "Nội quy an toàn nhà máy",
                "department": "hse",
                "access": "public_internal",
                "excerpt": "Đeo bảo hộ khi vào khu vực máy ép.",
                "score": 0.80,
            },
        ]
        # Even if a buggy vector backend ignores the Qdrant filter and returns all 3 chunks,
        # verify() MUST strip restricted chunks not matching the user's ACL.
        skill = InternalDocRAGSkill(search_fn=lambda q, flt, k: list(docs))

        qc_user = {"id": "u-qc", "role": "user", "roles": ["qc_engineer"], "department": "qc"}
        sales_user = {"id": "u-sales", "role": "user", "department": "sales"}

        self.assertIn("should", build_qdrant_acl_filter(qc_user))
        self.assertIsNone(build_qdrant_acl_filter(None))

        qc_res = skill.execute("quy trình IQC", qc_user)
        self.assertEqual(qc_res["status"], "answered")
        qc_ids = [c["doc_id"] for c in qc_res["chunks"]]
        self.assertIn("SOP-QC-01", qc_ids)
        self.assertIn("ISO-ALL-01", qc_ids)
        self.assertNotIn("HR-SAL-01", qc_ids)
        self.assertEqual(qc_res["chunks"][0]["updated"], "15/10/2026")
        blocks = skill.present(qc_res)
        self.assertIn("Quy trình kiểm tra IQC", blocks[0]["text"])
        self.assertTrue(blocks[0]["source_ids"])

        sales_res = skill.execute("quy chế lương", sales_user)
        self.assertEqual([c["doc_id"] for c in sales_res["chunks"]], ["ISO-ALL-01"])

        anon_res = skill.execute("quy trình", None)
        self.assertEqual(anon_res["status"], "forbidden")
        self.assertEqual(anon_res["chunks"], [])

        pt = build_doc_chunk_point(
            doc_id="SOP-QC-01",
            chunk_index=0,
            title="Quy trình IQC",
            excerpt="Nội dung",
            vector=[0.1, 0.2],
            department="QC",
            allowed_roles=("QC_Engineer",),
        )
        self.assertEqual(pt["payload"]["allowed_roles"], ["qc_engineer"])
        self.assertEqual(pt["payload"]["chunk_id"], "SOP-QC-01#0")

    def test_python_sandbox_skill_computes_verified_table_and_blocks_escapes(self):
        from erp_ai.python_sandbox_skill import PythonAnalysisSandboxSkill

        sandbox = PythonAnalysisSandboxSkill(timeout_sec=3.0)
        analyst = {"id": "u-an", "role": "analyst"}
        guest = {"id": "u-guest", "role": "user"}

        # ACL fail-closed
        self.assertEqual(sandbox.execute("result = 1 + 1", user=guest)["status"], "forbidden")

        # Legitimate quantitative calculation (Pareto / share % on verified table)
        code = """
data = tables["sales"]
total = sum(r["qty"] for r in data)
rows = [
    {"ma_vt": r["ma_vt"], "qty": r["qty"], "share_pct": round(r["qty"] * 100.0 / total, 2)}
    for r in sorted(data, key=lambda x: -x["qty"])
]
result = {"total": total, "top_item": rows[0]["ma_vt"]}
summary = f"Tổng số lượng {total:,} PCS; mã dẫn đầu là {rows[0]['ma_vt']} ({rows[0]['share_pct']}%)."
"""
        res = sandbox.execute(
            code,
            tables={"sales": [{"ma_vt": "A", "qty": 300}, {"ma_vt": "B", "qty": 700}]},
            user=analyst,
        )
        self.assertEqual(res["status"], "answered")
        self.assertEqual(res["result"], {"total": 1000, "top_item": "B"})
        self.assertEqual(res["rows"][0]["ma_vt"], "B")
        self.assertEqual(res["rows"][0]["share_pct"], 70.0)
        blocks = sandbox.present(res)
        self.assertEqual([b["type"] for b in blocks], ["summary", "table"])

        # Security escape attempts must be rejected before execution
        for bad_code in (
            "import os\nresult = os.environ",
            "import subprocess\nresult = subprocess.check_output(['id'])",
            "result = open('/etc/passwd').read()",
            "result = ().__class__.__base__.__subclasses__()",
            "result = __import__('os').listdir('.')",
            "from pathlib import Path\nresult = Path('.').read_text()",
        ):
            bad_res = sandbox.execute(bad_code, user=analyst)
            self.assertEqual(bad_res["status"], "rejected", bad_code)

        # Non-finite float must be rejected by verify()
        nan_res = sandbox.execute("import math\nresult = math.nan", user=analyst)
        self.assertEqual(nan_res["status"], "error")
        self.assertEqual(nan_res["error"], "non_finite_number")

    def test_platform_skill_registry_registers_all_three_stage2_skills(self):
        from erp_ai.doc_rag_skill import InternalDocRAGSkill
        from erp_ai.skill_registry import build_platform_skill_registry

        backend = _FakeBackend({"u-admin": {"datasets": ["purchase_requests"], "reports": []}})
        reg = build_platform_skill_registry(backend=backend, doc_rag=InternalDocRAGSkill())
        self.assertEqual(reg.names(), ("erp_mes_readonly", "internal_doc_rag", "python_analysis_sandbox", "web_search"))

        admin_user = {"id": "u-admin", "role": "admin"}
        self.assertEqual(
            [s.name for s in reg.list_for_user(admin_user)],
            ["erp_mes_readonly", "internal_doc_rag", "python_analysis_sandbox", "web_search"],
        )
        regular_user = {"id": "u-reg", "role": "user"}
        self.assertEqual(
            [s.name for s in reg.list_for_user(regular_user)],
            ["internal_doc_rag"],
        )

    def test_openwebui_knowledge_rag_acl_and_tenant_isolation(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        from erp_ai.doc_rag_skill import OpenWebUIKnowledgeRAGSkill, resolve_openwebui_knowledge_ids

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "webui.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE knowledge (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL);
                CREATE TABLE access_grant (
                    id TEXT PRIMARY KEY, resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
                    principal_type TEXT NOT NULL, principal_id TEXT NOT NULL, permission TEXT NOT NULL
                );
                CREATE TABLE group_member (id TEXT PRIMARY KEY, group_id TEXT NOT NULL, user_id TEXT NOT NULL);
                INSERT INTO knowledge VALUES ('kb-iso', 'u-owner', 'HTMP ISO');
                INSERT INTO knowledge VALUES ('kb-hr', 'u-owner', 'HR Secret');
                INSERT INTO group_member VALUES ('gm1', 'grp-qc', 'u-qc');
                INSERT INTO access_grant VALUES ('ag1', 'knowledge', 'kb-iso', 'group', 'grp-qc', 'read');
                """
            )
            conn.commit()
            conn.close()

            admin = {"id": "u-admin", "role": "admin"}
            qc = {"id": "u-qc", "role": "user"}
            outsider = {"id": "u-outsider", "role": "user"}

            self.assertEqual(resolve_openwebui_knowledge_ids(admin, db_path=db_path), ["kb-hr", "kb-iso"])
            self.assertEqual(resolve_openwebui_knowledge_ids(qc, db_path=db_path), ["kb-iso"])
            self.assertEqual(resolve_openwebui_knowledge_ids(outsider, db_path=db_path), [])

            raw_points = [
                {
                    "text": "Quy trình IQC nhựa đầu vào theo AQL 0.65.",
                    "metadata": {"name": "MQT-QC.01.01.xlsx", "file_id": "f1", "page_label": "2"},
                    "tenant_id": "kb-iso",
                    "score": 0.88,
                },
                {
                    "text": "Bảng lương mật ban giám đốc.",
                    "metadata": {"name": "HR-Secret.pdf", "file_id": "f2", "page_label": "1"},
                    "tenant_id": "kb-hr",
                    "score": 0.92,
                },
            ]
            # Even if search_fn leaked kb-hr, verify() must strip any tenant not in allowed_ids.
            skill = OpenWebUIKnowledgeRAGSkill(db_path=str(db_path), search_fn=lambda q, ids, k: list(raw_points))
            self.assertTrue(skill.acl_check(qc))
            self.assertFalse(skill.acl_check(outsider))

            qc_res = skill.execute("quy trình IQC", qc)
            self.assertEqual(qc_res["status"], "answered")
            self.assertEqual(len(qc_res["chunks"]), 1)
            self.assertEqual(qc_res["chunks"][0]["title"], "MQT-QC.01.01.xlsx")
            self.assertEqual(qc_res["sources"][0]["id"], "doc:f1#2")

            self.assertEqual(skill.execute("quy trình IQC", outsider)["status"], "forbidden")

    def test_agent_executes_run_python_analysis_on_verified_erp_rows(self):
        import asyncio
        import json
        from pathlib import Path
        from erp_ai.agent import Limits, run_agent
        from erp_ai.agent_backend import ReportBackend
        from erp_ai.semantic_model import load_erp_config

        root = Path(__file__).resolve().parents[1]
        cfg = load_erp_config(root)
        admin = {"id": "u-admin", "email": "admin@htmp.local", "role": "admin"}
        guest = {"id": "u-guest", "email": "guest@htmp.local", "role": "user"}
        grants = {
            "u-admin": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["sales_delivery_lines"]},
            "u-guest": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["sales_delivery_lines"]},
        }

        async def fake_db(sql, params, limits):
            return [
                {"material": "A", "unit": "PCS", "quantity": 300, "__total_rows": 2},
                {"material": "B", "unit": "PCS", "quantity": 700, "__total_rows": 2},
            ]

        backend = ReportBackend(root, cfg, grants, fake_db)
        admin_tools = {s["function"]["name"] for s in backend.model_specs("tính tỷ trọng %", user=admin)}
        guest_tools = {s["function"]["name"] for s in backend.model_specs("tính tỷ trọng %", user=guest)}
        self.assertIn("run_python_analysis", admin_tools)
        self.assertNotIn("run_python_analysis", guest_tools)

        # Calling run_python_analysis without prior ERP tables must fail with no_verified_tables
        no_tbl = asyncio.run(backend.execute("run_python_analysis", {"code": "result = 1"}, admin, Limits()))
        self.assertEqual(no_tbl.get("error"), "no_verified_tables")

        plan = {
            "dataset": "sales_delivery_lines",
            "dimensions": ["material", "unit"],
            "metrics": ["quantity"],
            "filters": [
                {"field": "day", "op": "gte", "value": "2026-11-01"},
                {"field": "day", "op": "lte", "value": "2026-11-30"},
            ],
            "order_by": [{"field": "quantity", "direction": "desc"}],
            "limit": 5,
        }
        py_code = (
            "data = tables['t0']\n"
            "tot = sum(r['quantity'] for r in data)\n"
            "rows = [{'material': r['material'], 'quantity': r['quantity'], 'share_pct': round(r['quantity']*100/tot, 2)} for r in data]\n"
            "summary = f'Tổng {tot} PCS; mã B chiếm {rows[1][\"share_pct\"]}%.'\n"
        )
        script = [
            {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps(plan)}}]},
            {"tool_calls": [{"id": "c2", "type": "function", "function": {"name": "run_python_analysis", "arguments": json.dumps({"code": py_code})}}]},
            {"content": json.dumps({"answer": "Đã tính tỷ trọng % bằng Python.", "source_ids": ["sandbox:python_analysis"]})},
        ]

        async def fake_model(messages, specs):
            return script.pop(0)

        res = asyncio.run(
            run_agent(
                "Top 2 vật tư xuất bán tháng 11/2026 và tính tỷ trọng % bằng Python",
                user=admin,
                model=fake_model,
                backend=backend,
            )
        )
        self.assertEqual(res["status"], "answered")
        self.assertEqual([v["tool"] for v in res["verified_results"]], ["query_semantic_plan", "run_python_analysis"])
        self.assertIn("70.0%", res["answer"])
        tables = [b for b in res["blocks"] if b.get("type") == "table"]
        self.assertEqual(len(tables), 2)
        self.assertEqual(tables[1]["title"], "Bảng kết quả phân tích Python")

    def test_pilot_open_skills_env_flag_and_session_entity_carryover(self):
        import asyncio
        import json
        import os
        import sqlite3
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from erp_ai.agent import run_agent
        from erp_ai.agent_backend import ReportBackend
        from erp_ai.context_hints import resolve_turn_context
        from erp_ai.doc_rag_skill import resolve_openwebui_knowledge_ids
        from erp_ai.python_sandbox_skill import PythonAnalysisSandboxSkill
        from erp_ai.semantic_model import load_erp_config

        # 1. Pilot open skills flag unlocks RAG + Python for authenticated regular user without changing code
        regular = {"id": "u-mai", "email": "hp0176", "role": "user"}
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "webui.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE knowledge (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL);
                CREATE TABLE access_grant (
                    id TEXT PRIMARY KEY, resource_type TEXT NOT NULL, resource_id TEXT NOT NULL,
                    principal_type TEXT NOT NULL, principal_id TEXT NOT NULL, permission TEXT NOT NULL
                );
                CREATE TABLE group_member (id TEXT PRIMARY KEY, group_id TEXT NOT NULL, user_id TEXT NOT NULL);
                INSERT INTO knowledge VALUES ('kb-1', 'u-admin', 'HTMP ISO');
                """
            )
            conn.commit()
            conn.close()
            with patch.dict(os.environ, {"HTMP_PILOT_OPEN_SKILLS": "0"}):
                self.assertEqual(resolve_openwebui_knowledge_ids(regular, db_path=db_path), [])
                self.assertFalse(PythonAnalysisSandboxSkill().acl_check(regular))
            with patch.dict(os.environ, {"HTMP_PILOT_OPEN_SKILLS": "1"}):
                self.assertEqual(resolve_openwebui_knowledge_ids(regular, db_path=db_path), ["kb-1"])
                self.assertTrue(PythonAnalysisSandboxSkill().acl_check(regular))
                self.assertEqual(resolve_openwebui_knowledge_ids(None, db_path=db_path), [])
                self.assertFalse(PythonAnalysisSandboxSkill().acl_check(None))

        # 2. Session state preserves active entity across an intervening broad/clarification turn
        #    while still isolating fresh standalone questions.
        root = Path(__file__).resolve().parents[1]
        cfg = load_erp_config(root)
        grants = {"u-mai": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["sales_delivery_lines"]}}

        async def fake_db(sql, params, limits):
            return [{"unit": "PCS", "quantity": 100, "__total_rows": 1}]

        backend = ReportBackend(root, cfg, grants, fake_db)
        plan = {
            "dataset": "sales_delivery_lines",
            "dimensions": ["unit"],
            "metrics": ["quantity"],
            "filters": [
                {"field": "day", "op": "gte", "value": "2026-01-01"},
                {"field": "day", "op": "lte", "value": "2026-12-15"},
            ],
            "limit": 50,
        }
        prior = {"question": "giá mã RC6-3027-000", "detected_entities": {"ma_vt": "RC6-3027-000"}}

        async def model_broad(messages, specs):
            return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "query_semantic_plan", "arguments": json.dumps(plan)}}]}

        res_broad = asyncio.run(
            run_agent(
                "từ 01/01/2026 đến hiện tại xuất bán được bao nhiêu sản phẩm",
                user=regular,
                model=model_broad,
                backend=backend,
                prior_state=prior,
            )
        )
        # Active entity RC6-3027-000 stays available in session_state for explicit anaphora ("mã này")...
        self.assertEqual(res_broad["session_state"]["detected_entities"].get("ma_vt"), "RC6-3027-000")
        ctx_anaphora = resolve_turn_context(
            "mã này tháng 11/2026 xuất bán được bao nhiêu pcs",
            [{"role": "user", "content": "từ 01/01/2026 đến hiện tại xuất bán được bao nhiêu sản phẩm"}],
            prior_state=res_broad["session_state"],
        )
        self.assertTrue(ctx_anaphora["inherits_prior_topic"])
        self.assertEqual(ctx_anaphora["detected_entities"].get("ma_vt"), "RC6-3027-000")
        # ...but does NOT leak into an unrelated standalone question!
        ctx_fresh = resolve_turn_context(
            "thống kê xuất kho bán hàng tháng 11/2026 theo kho",
            [{"role": "user", "content": "từ 01/01/2026 đến hiện tại xuất bán được bao nhiêu sản phẩm"}],
            prior_state=res_broad["session_state"],
        )
        self.assertFalse(ctx_fresh["inherits_prior_topic"])
        self.assertNotIn("ma_vt", ctx_fresh["detected_entities"])

    def test_explicit_rank_and_head_list_expressions_preserve_row_limit(self):
        from erp_ai.semantic_request import has_explicit_row_limit, is_intentional_ranked_request

        self.assertTrue(has_explicit_row_limit("vậy mã đứng đầu là mã nào?"))
        self.assertTrue(has_explicit_row_limit("Đếm số vị trí kho trống hiện tại tại KHOTP00 và liệt kê 10 mã đầu"))
        plan_top1 = {"order_by": [{"field": "revenue_vnd", "direction": "desc"}], "limit": 1}
        plan_head10 = {"order_by": [{"field": "location", "direction": "asc"}], "limit": 10}
        self.assertTrue(is_intentional_ranked_request("vậy mã đứng đầu là mã nào?", returned_rows=1, plan=plan_top1))
        self.assertTrue(is_intentional_ranked_request("Đếm số vị trí kho trống hiện tại tại KHOTP00 và liệt kê 10 mã đầu", returned_rows=10, plan=plan_head10))

    def test_web_search_skill_acl_sanitization_and_verified_links(self):
        import asyncio
        import json
        import os
        from pathlib import Path
        from unittest.mock import patch
        from erp_ai.agent import run_agent
        from erp_ai.agent_backend import ReportBackend
        from erp_ai.semantic_model import load_erp_config
        from erp_ai.web_search_skill import WebSearchSkill

        fake_results = [
            {
                "title": "Python 3.13 Release Notes",
                "url": "https://docs.python.org/3.13/whatsnew/3.13.html",
                "content": "Python 3.13 introduces free-threaded mode and an improved interactive interpreter.",
                "engine": "duckduckgo",
            },
            {
                "title": "Bad JS URL",
                "url": "javascript:alert(1)",
                "content": "should be dropped",
            },
        ]
        skill = WebSearchSkill(search_fn=lambda q, k, lang: list(fake_results))
        admin = {"id": "u-admin", "role": "admin"}
        regular = {"id": "u-reg", "email": "reg@htmp.local", "role": "user"}

        with patch.dict(os.environ, {"HTMP_PILOT_OPEN_SKILLS": "0"}):
            self.assertTrue(skill.acl_check(admin))
            self.assertFalse(skill.acl_check(regular))
        with patch.dict(os.environ, {"HTMP_PILOT_OPEN_SKILLS": "1"}):
            self.assertTrue(skill.acl_check(regular))
            self.assertFalse(skill.acl_check(None))

        # Sensitive queries must be blocked before leaving local network
        blocked = skill.execute("password=secret 3serp_htmp_data", admin)
        self.assertEqual(blocked["status"], "rejected")

        # Valid query filters out non-http URLs and returns web:0 source
        res = skill.execute("Python 3.13 new features", admin)
        self.assertEqual(res["status"], "answered")
        self.assertEqual(len(res["results"]), 1)
        self.assertEqual(res["sources"][0]["id"], "web:0")

        # End-to-end through run_agent: LLM cites web:0 without writing URLs, backend appends verified link
        root = Path(__file__).resolve().parents[1]
        cfg = load_erp_config(root)
        grants = {"u-admin": {"erp_user_id": 11, "reports": [], "semantic_datasets": ["sales_delivery_lines"]}}
        backend = ReportBackend(root, cfg, grants, None, web_search=skill)
        script = [
            {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": "web_search", "arguments": json.dumps({"query": "Python 3.13 new features"})}}]},
            {"content": json.dumps({"answer": "Python 3.13 bổ sung chế độ free-threaded và trình tương tác mới.", "source_ids": ["web:0"]})},
        ]

        async def fake_model(messages, specs):
            return script.pop(0)

        out = asyncio.run(run_agent("Python 3.13 có tính năng gì mới?", user=admin, model=fake_model, backend=backend))
        self.assertEqual(out["status"], "answered")
        self.assertIn("https://docs.python.org/3.13/whatsnew/3.13.html", out["answer"])
        self.assertIn("Nguồn tham khảo:", out["answer"])

        # SSRF guard blocks private/internal hostnames and HTML extractor pulls clean paragraphs
        from erp_ai.web_search_skill import _extract_readable_html_text, _is_public_hostname
        self.assertFalse(_is_public_hostname("localhost"))
        self.assertFalse(_is_public_hostname("127.0.0.1"))
        self.assertFalse(_is_public_hostname("192.168.31.10"))
        self.assertFalse(_is_public_hostname("searxng"))
        html_sample = "<html><script>alert(1)</script><body><p>Đoạn tin công nghệ rất chi tiết với nhiều số liệu mới nhất ngày 15/12/2026.</p></body></html>"
        extracted = _extract_readable_html_text(html_sample)
        self.assertIn("Đoạn tin công nghệ rất chi tiết", extracted)
        self.assertNotIn("alert(1)", extracted)


if __name__ == "__main__":
    unittest.main()
