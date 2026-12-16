import json
import os
import time
import unittest
from unittest.mock import patch

from qwen_chat.cache import TTLCache
from qwen_chat.context import count_successful_fetches


class QwenCacheAndEarlyStopTests(unittest.TestCase):
    def test_ttl_cache_expires_and_respects_maxsize_and_env(self):
        cache = TTLCache(maxsize=2)
        cache.set("a", [1], ttl_seconds=10)
        cache.set("b", [2], ttl_seconds=10)
        self.assertEqual(cache.get("a"), [1])
        # Adding c should evict least-recently-used key ("b")
        cache.set("c", [3], ttl_seconds=10)
        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.get("a"), [1])
        self.assertEqual(cache.get("c"), [3])

        cache.set("short", "val", ttl_seconds=0.01)
        time.sleep(0.02)
        self.assertIsNone(cache.get("short"))

        with patch.dict(os.environ, {"QWEN_WEB_CACHE_ENABLED": "0"}):
            self.assertIsNone(cache.get("a"))

    def test_count_successful_fetches_ignores_errors_and_searches(self):
        messages = [
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "s1", "function": {"name": "search_web", "arguments": "{}"}},
                    {"id": "f1", "function": {"name": "fetch_url", "arguments": "{}"}},
                    {"id": "f2", "function": {"name": "fetch_url", "arguments": "{}"}},
                    {"id": "f3", "function": {"name": "fetch_url", "arguments": "{}"}},
                    {"id": "f4", "function": {"name": "fetch_url", "arguments": "{}"}},
                ],
            },
            {"role": "tool", "tool_call_id": "s1", "content": "[]"},
            {"role": "tool", "tool_call_id": "f1", "content": "source_id=1\nArticle 1"},
            {"role": "tool", "tool_call_id": "f2", "content": json.dumps({"error": "timeout"})},
            {"role": "tool", "tool_call_id": "f3", "content": "Empty page. Use another source."},
            {"role": "tool", "tool_call_id": "f4", "content": "source_id=4\nArticle 4"},
        ]
        self.assertEqual(count_successful_fetches(messages), 2)
