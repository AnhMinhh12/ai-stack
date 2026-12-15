"""Unit tests for non-blocking Langfuse v2 HTTP observability tracer."""
import os
import unittest
from unittest.mock import patch

import httpx

from erp_ai.observability import build_langfuse_batch, emit_erp_trace, schedule_erp_trace


class ErpObservabilityTests(unittest.IsolatedAsyncioTestCase):
    def test_build_langfuse_batch_redacts_secrets_and_omits_raw_rows(self):
        payload = build_langfuse_batch(
            question="Báo cáo OEE MES theo kỳ cho DUC-0002",
            result={
                "status": "answered",
                "answer": "OEE của DUC-0002 là 48,66%.",
                "metrics": {"rounds": 1, "tool_errors": 0},
                "verified_results": [
                    {
                        "tool": "query_mes_oee_period",
                        "arguments": {"machine": "DUC-0002", "password": "secret-value"},
                        "result": {
                            "status": "complete",
                            "rows": [{"machine": "DUC-0002", "secret_pii": "DO_NOT_EXPORT"}],
                            "total_rows": 1,
                            "has_more": False,
                        },
                    }
                ],
            },
            user={"id": "u1", "email": "pilot@htmp.local"},
            chat_id="chat-123",
            model="qwen2.5-14b",
            started_epoch=1700000000.0,
            ended_epoch=1700000005.2,
            history_turns=2,
        )
        batch = payload["batch"]
        self.assertEqual([e["type"] for e in batch], ["trace-create", "generation-create", "span-create"])
        trace = batch[0]["body"]
        self.assertEqual(trace["userId"], "pilot@htmp.local")
        self.assertEqual(trace["sessionId"], "chat-123")
        self.assertEqual(trace["metadata"]["latency_ms"], 5200)
        self.assertEqual(trace["metadata"]["tools"], ["query_mes_oee_period"])

        span = batch[2]["body"]
        self.assertEqual(span["input"]["password"], "[REDACTED]")
        self.assertEqual(span["output"]["row_count"], 1)
        self.assertNotIn("DO_NOT_EXPORT", str(payload))

    async def test_emit_erp_trace_noop_when_unconfigured(self):
        with patch.dict(os.environ, {"LANGFUSE_PUBLIC_KEY": "", "LANGFUSE_SECRET_KEY": ""}, clear=False):
            ok = await emit_erp_trace(
                question="test",
                result={"status": "answered"},
                user=None,
                chat_id="",
                model="qwen2.5-14b",
                started_epoch=1.0,
                ended_epoch=2.0,
            )
            self.assertFalse(ok)
            self.assertIsNone(schedule_erp_trace(
                question="test",
                result={"status": "answered"},
                user=None,
                chat_id="",
                model="qwen2.5-14b",
                started_epoch=1.0,
                ended_epoch=2.0,
            ))

    async def test_emit_erp_trace_posts_basic_auth_and_swallows_errors(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("authorization")
            return httpx.Response(207, json={"successes": [{"id": "1"}], "errors": []})

        env = {
            "LANGFUSE_HOST": "http://langfuse-web:3000",
            "LANGFUSE_PUBLIC_KEY": "pk-lf-test",
            "LANGFUSE_SECRET_KEY": "sk-lf-test",
        }
        with patch.dict(os.environ, env, clear=False):
            ok = await emit_erp_trace(
                question="OEE DUC-0002",
                result={"status": "answered", "answer": "OK"},
                user={"email": "u@htmp.local"},
                chat_id="c1",
                model="qwen2.5-14b",
                started_epoch=10.0,
                ended_epoch=11.0,
                transport=httpx.MockTransport(handler),
            )
            self.assertTrue(ok)
            self.assertEqual(captured["url"], "http://langfuse-web:3000/api/public/ingestion")
            self.assertTrue((captured["auth"] or "").startswith("Basic "))

            def fail_handler(_request: httpx.Request) -> httpx.Response:
                raise httpx.ConnectError("unreachable")

            ok_fail = await emit_erp_trace(
                question="OEE DUC-0002",
                result={"status": "answered", "answer": "OK"},
                user=None,
                chat_id="",
                model="qwen2.5-14b",
                started_epoch=10.0,
                ended_epoch=11.0,
                transport=httpx.MockTransport(fail_handler),
            )
            self.assertFalse(ok_fail)


if __name__ == "__main__":
    unittest.main()
