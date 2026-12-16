import os
import unittest
from unittest.mock import patch

from qwen_chat.visibility import (
    QWEN_MODEL_ID,
    filter_output_for_user,
    should_hide_trace,
    wrap_event_emitter_for_user,
)


class QwenVisibilityTests(unittest.IsolatedAsyncioTestCase):
    def test_role_and_model_scope(self):
        self.assertTrue(should_hide_trace(QWEN_MODEL_ID, "user"))
        self.assertTrue(should_hide_trace(QWEN_MODEL_ID, None))
        self.assertFalse(should_hide_trace(QWEN_MODEL_ID, "admin"))
        self.assertFalse(should_hide_trace("htmp-erp-agent-staging", "user"))
        self.assertFalse(should_hide_trace("gpt-5.6-luna", "user"))

        with patch.dict(os.environ, {"QWEN_HIDE_TRACE_FOR_NON_ADMIN": "0"}):
            self.assertFalse(should_hide_trace(QWEN_MODEL_ID, "user"))

    def test_filter_output_strips_only_trace_items(self):
        items = [
            {"type": "reasoning", "summary": [{"text": "thinking..."}]},
            {"type": "function_call", "name": "search_web", "arguments": "{}"},
            {"type": "function_call_output", "output": '{"error":"timeout"}'},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Câu trả lời [1]."}]},
        ]
        self.assertEqual(len(filter_output_for_user(items, hide_trace=False)), 4)
        filtered = filter_output_for_user(items, hide_trace=True)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["type"], "message")
        self.assertEqual(filtered[0]["content"][0]["text"], "Câu trả lời [1].")

    async def test_wrapped_emitter_hides_traces_for_user_and_preserves_for_admin(self):
        admin_events = []

        async def admin_sink(ev):
            admin_events.append(ev)

        admin_emitter = wrap_event_emitter_for_user(admin_sink, model_id=QWEN_MODEL_ID, user_role="admin")
        self.assertIs(admin_emitter, admin_sink)

        user_events = []

        async def user_sink(ev):
            user_events.append(ev)

        user_emitter = wrap_event_emitter_for_user(user_sink, model_id=QWEN_MODEL_ID, user_role="user")
        await user_emitter({"type": "chat:completion", "data": {"type": "response.reasoning_text.delta", "delta": "hmm"}})
        await user_emitter({"type": "source", "data": {"source": {"name": "VnExpress"}}})
        await user_emitter(
            {
                "type": "chat:completion",
                "data": {
                    "done": True,
                    "output": [
                        {"type": "reasoning", "content": "secret thought"},
                        {"type": "function_call", "name": "fetch_url"},
                        {"type": "function_call_output", "output": '{"error":"timeout"}'},
                        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Xong [1]."}]},
                    ],
                },
            }
        )

        # Status started, source emitted, status cleared, final completion has only message
        self.assertEqual(user_events[0]["type"], "status")
        self.assertFalse(user_events[0]["data"]["done"])
        self.assertEqual(user_events[1]["type"], "source")
        self.assertEqual(user_events[2]["type"], "status")
        self.assertTrue(user_events[2]["data"]["done"])
        self.assertEqual(user_events[3]["type"], "chat:completion")
        self.assertEqual([i["type"] for i in user_events[3]["data"]["output"]], ["message"])
