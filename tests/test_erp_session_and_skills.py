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


if __name__ == "__main__":
    unittest.main()
