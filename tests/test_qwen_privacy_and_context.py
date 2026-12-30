import json
import unittest

from qwen_chat.context import extract_latest_user_query, select_relevant_excerpt
from qwen_chat.privacy import blocked_query_payload, inspect_web_query


class QwenPrivacyGuardTests(unittest.TestCase):
    def test_allows_public_queries(self):
        public_queries = [
            "tin tức công nghệ hôm nay",
            "Python 3.13 release notes PEP 703 PEP 744",
            "dự báo thời tiết Hà Nội ngày mai",
            "giá vàng SJC hôm nay 16/12/2026",
            "so sánh RAM DDR5 và SSD NVMe Gen 5",
            "Nvidia hướng dẫn cách phát âm tên công ty",
            "public IP 8.8.8.8 DNS Google",
        ]
        for query in public_queries:
            verdict = inspect_web_query(query)
            self.assertTrue(verdict["allowed"], f"Unexpectedly blocked: {query} -> {verdict}")
            self.assertEqual(verdict["reasons"], [])

    def test_blocks_internal_and_sensitive_queries(self):
        cases = [
            ("lỗi kết nối 192.168.31.10 port 8080", "private_ip"),
            ("check http://10.0.1.25/api/status", "private_ip"),
            ("3serp_htmp_data timeout on open-webui", "internal_host_or_service"),
            ("api.internal.local ssl error", "internal_host_or_service"),
            ("postgres://user:pass@db.example/prod", "credentials_or_secret"),
            ("Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", "credentials_or_secret"),
            ("api_key=sk-1234567890abcdef12345678", "credentials_or_secret"),
            ("tra cứu nhân viên nguyen.van.a@htmp.vn", "email_address"),
            ("số điện thoại khách hàng 0912345678", "phone_number"),
            ("tra cứu CCCD 001095012345", "national_id"),
            ("phiếu đề nghị mua hàng 001-2612-000095", "internal_erp_code"),
            ('mã phiếu "001-2612" tra cứu phiếu hỗ trợ kỹ thuật', "internal_erp_code"),
            ("báo cáo doanh thu nội bộ HTMP quý 4", "confidential_internal_data"),
        ]
        for query, expected_reason in cases:
            verdict = inspect_web_query(query)
            self.assertFalse(verdict["allowed"], f"Failed to block: {query}")
            self.assertIn(expected_reason, verdict["reasons"], f"Wrong reason for {query}: {verdict}")

    def test_blocked_payload_is_valid_error_json(self):
        payload = json.loads(blocked_query_payload(["private_ip", "email_address"]))
        self.assertIn("error", payload)
        self.assertIn("private_ip", payload["error"])
        self.assertIn("email_address", payload["error"])


class QwenContextEvidenceTests(unittest.TestCase):
    def test_preserves_end_of_article_fact_matching_query(self):
        filler = "\n".join(
            f"Đoạn giới thiệu số {i}: Nội dung nền chung về thị trường phần mềm toàn cầu và các xu hướng cũ."
            for i in range(1, 220)
        )
        tail_fact = (
            "Kết luận cuối bài: Tính năng Free-threading được định nghĩa trong PEP 703 "
            "và trình biên dịch JIT thử nghiệm thuộc PEP 744, cả hai đều tắt mặc định."
        )
        article = f"Published (RSS, UTC+7): 2026-12-16T08:00:00+07:00\n{filler}\n{tail_fact}"
        self.assertGreater(len(article), 16000)

        excerpt = select_relevant_excerpt(
            article,
            max_chars=2500,
            query="Kiểm chứng PEP 703 và PEP 744 bật hay tắt mặc định?",
        )
        self.assertTrue(excerpt.startswith("Published (RSS, UTC+7): 2026-12-16T08:00:00+07:00\n"))
        self.assertIn("PEP 703", excerpt)
        self.assertIn("PEP 744", excerpt)
        self.assertIn("tắt mặc định", excerpt)
        self.assertLessEqual(len(excerpt), 2520)

    def test_keeps_conclusion_even_without_query_overlap(self):
        body = "\n".join(
            [f"Paragraph {i}: General background context repeated for length testing." for i in range(60)]
            + ["Final conclusion: The official release date is December 16, 2026."]
        )
        excerpt = select_relevant_excerpt(body, max_chars=800, query="")
        self.assertIn("Paragraph 0:", excerpt)
        self.assertIn("Final conclusion: The official release date is December 16, 2026.", excerpt)

    def test_extract_latest_user_query_handles_string_and_multimodal(self):
        messages = [
            {"role": "user", "content": "câu hỏi cũ"},
            {"role": "assistant", "content": "trả lời cũ"},
            {"role": "user", "content": [{"type": "text", "text": "câu hỏi mới nhất"}]},
        ]
        self.assertEqual(extract_latest_user_query(messages), "câu hỏi mới nhất")


class QwenMiddlewareP0IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_qwen_web_search_blocks_before_calling_provider(self):
        import ast
        import asyncio
        import logging
        import sys
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock, patch

        source = Path(__file__).resolve().parents[1] / "backend-patches/middleware.py"
        fn = next(f for f in ast.parse(source.read_text()).body if getattr(f, "name", "") == "qwen_web_search")
        scope = dict(asyncio=asyncio, json=json, log=logging.getLogger(__name__))
        exec(compile(ast.Module([fn], []), str(source), "exec"), scope)

        provider = MagicMock(side_effect=AssertionError("Provider must not be called for blocked query"))
        news = SimpleNamespace(search=AsyncMock(side_effect=AssertionError("News must not be called")))
        cfg = {"web.search.engine": "duckduckgo", "web.search.ddgs_backend": "auto",
                              "web.search.domain.filter_list": [], "web.search.concurrent_requests": 1}

        with patch.dict(sys.modules, {
            "open_webui.models.config": SimpleNamespace(Config=SimpleNamespace(get_many=AsyncMock(return_value=cfg))),
            "open_webui.routers.retrieval": SimpleNamespace(
                search_duckduckgo=provider),
            "open_webui.retrieval.web.utils": SimpleNamespace(validate_url=lambda u: None),
        }):
            raw = await scope["qwen_web_search"]("lỗi server 192.168.31.10 phiếu 001-2612-000095", news=news)
            payload = json.loads(raw)
            self.assertIn("error", payload)
            self.assertIn("private_ip", payload["error"])
            self.assertIn("internal_erp_code", payload["error"])
            provider.assert_not_called()
            news.search.assert_not_awaited()

    def test_compact_qwen_web_messages_retains_tail_fact_for_user_query(self):
        import ast
        import re
        from pathlib import Path

        source = Path(__file__).resolve().parents[1] / "backend-patches/middleware.py"
        fn = next(f for f in ast.parse(source.read_text()).body if getattr(f, "name", "") == "compact_qwen_web_messages")
        scope = dict(json=json, re=re)
        exec(compile(ast.Module([fn], []), str(source), "exec"), scope)

        filler = "\n".join(f"Đoạn nền số {i}: Thông tin giới thiệu chung không liên quan." for i in range(1, 320))
        tail = "Dữ kiện kiểm tra cuối bài: Mã kiểm chứng HTMP-ALPHA-9942 đạt 99,8%."
        link = "https://example.org/long-article"
        messages = [
            {"role": "user", "content": "Mã kiểm chứng HTMP-ALPHA-9942 đạt bao nhiêu phần trăm?"},
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "fetch_url", "arguments": json.dumps({"url": link})}}
                ],
            },
            {"role": "tool", "tool_call_id": "c1", "content": filler + "\n" + tail},
        ]
        self.assertGreater(len(messages[2]["content"]), 16000)
        scope["compact_qwen_web_messages"](messages, budget=4000, source_ids={link: 2})
        self.assertTrue(messages[2]["content"].startswith("source_id=2\n"))
        self.assertIn("HTMP-ALPHA-9942", messages[2]["content"])
        self.assertIn("99,8%", messages[2]["content"])
