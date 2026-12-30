"""Unit tests for Qwen CJK leakage guard (qwen_chat.language)."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from qwen_chat.language import (
    accept_cleaned_text,
    build_cjk_cleanup_messages,
    contains_cjk,
    find_last_message_text,
    has_unexpected_cjk,
    is_cjk_guard_enabled,
    user_requests_cjk,
)


class TestQwenLanguageGuard(unittest.TestCase):
    def test_long_cleanup_keeps_sentence_boundaries_and_protected_text(self):
        from qwen_chat.language import cleanup_input, merge_cleanup
        prefix = "Dữ liệu đã kiểm tra [7]. " * 18
        original = prefix + "  Phát sinh开销 ở bước 2 [4].  Xem https://example.org.\r\nGiá变化 10%."
        self.assertEqual(cleanup_input(original), "Phát sinh开销 ở bước 2 [4].\nGiá变化 10%.")
        fixed = "Phát sinh chi phí ở bước 2 [4].\nGiá thay đổi 10%."
        self.assertEqual(merge_cleanup(original, fixed),
                         original.replace("开销", " chi phí").replace("变化", " thay đổi"))
        self.assertIsNone(merge_cleanup(original, fixed.replace("[4]", "[8]")))
        table = "| " + prefix + "Giá变化 |"
        self.assertEqual(cleanup_input(table), table)

    def test_detects_and_cleans_cyrillic_and_minor_prose_adjustments(self):
        from qwen_chat.language import cleanup_input, merge_cleanup
        self.assertTrue(contains_cjk("провер Bảng điều khiển"))
        self.assertTrue(has_unexpected_cjk("провер Bảng điều khiển", "Kiểm tra an toàn máy"))
        self.assertFalse(has_unexpected_cjk("Привет", "Dịch sang tiếng Nga"))
        self.assertEqual(cleanup_input("- провер Bảng điều khiển: ok."), "- провер Bảng điều khiển: ok.")
        self.assertEqual(
            merge_cleanup("- провер Bảng điều khiển: ok.", "- Kiểm tra bảng điều khiển: ok."),
            "- Kiểm tra bảng điều khiển: ok.",
        )
        flash = "- **Khắc phục:** Giảm áp suất注射 và áp lực giữ về mức tối thiểu (tốc độ 10%)."
        flash_ok = "- **Khắc phục:** Giảm áp suất phun, và áp lực giữ về mức tối thiểu (tốc độ 10%)."
        self.assertEqual(merge_cleanup(flash, flash_ok), flash_ok)
        self.assertIsNone(merge_cleanup(flash, flash_ok.replace("10%", "20%")))

    def test_translated_gloss_keeps_existing_wording_and_citations(self):
        from qwen_chat.language import clean_translated_glosses
        text = '**Tên** (改善 – "thay đổi để tốt hơn") [4]'
        self.assertEqual(clean_translated_glosses(text), '**Tên** ("thay đổi để tốt hơn") [4]')
        for unsafe in (text + " 漢", "`" + text + "`", "(改善 – 123)", "(改善)"):
            self.assertIsNone(clean_translated_glosses(unsafe))

    def test_detects_unexpected_cjk_on_vietnamese_prompt(self):
        prompt = "So sánh PostgreSQL và Redis theo 3 tiêu chí bằng bảng markdown."
        dirty = "| Tiêu chí | PostgreSQL | Redis |\n| Lưu trữ | 持久化 trên đĩa | Trong RAM |"
        clean = "| Tiêu chí | PostgreSQL | Redis |\n| Lưu trữ | Bền vững trên đĩa | Trong RAM |"
        self.assertTrue(contains_cjk(dirty))
        self.assertFalse(contains_cjk(clean))
        self.assertTrue(has_unexpected_cjk(dirty, prompt))
        self.assertFalse(has_unexpected_cjk(clean, prompt))

    def test_allows_cjk_when_user_explicitly_requests_chinese_or_uses_cjk(self):
        self.assertTrue(user_requests_cjk("Dịch câu 'Xin chào' sang tiếng Trung"))
        self.assertTrue(user_requests_cjk("Translate hello to Japanese kanji"))
        self.assertTrue(user_requests_cjk("Giải thích từ 人工智能 nghĩa là gì"))
        self.assertFalse(has_unexpected_cjk("Xin chào là 你好.", "Dịch câu 'Xin chào' sang tiếng Trung"))
        self.assertFalse(has_unexpected_cjk("人工智能 nghĩa là trí tuệ nhân tạo.", "Giải thích từ 人工智能"))

    def test_env_rollback_flag_disables_guard(self):
        with patch.dict(os.environ, {"QWEN_CJK_GUARD_ENABLED": "0"}):
            self.assertFalse(is_cjk_guard_enabled())
            self.assertFalse(has_unexpected_cjk("Dữ liệu 持久化", "So sánh Redis và Postgres"))

    def test_accept_cleaned_text_rejects_empty_truncated_or_still_dirty(self):
        orig = "Bảng so sánh PostgreSQL và Redis về độ bền 持久化 và hiệu năng đọc ghi."
        self.assertIsNone(accept_cleaned_text(orig, ""))
        self.assertIsNone(accept_cleaned_text(orig, "Ngắn quá"))
        self.assertIsNone(accept_cleaned_text(orig, "Vẫn còn 持久化 ở đây nên phải từ chối bản sửa này."))
        ok = "Bảng so sánh PostgreSQL và Redis về độ bền dữ liệu và hiệu năng đọc ghi."
        self.assertEqual(accept_cleaned_text(orig, ok), ok)

    def test_find_last_message_text_and_cleanup_messages(self):
        output = [
            {"type": "reasoning", "content": [{"type": "reasoning_text", "text": "..."}]},
            {"type": "message", "content": [{"type": "output_text", "text": "Bản nháp"}]},
            {"type": "message", "content": [{"type": "output_text", "text": "Bản cuối có 内存"}]},
        ]
        found = find_last_message_text(output)
        self.assertEqual(found, (2, 0, "Bản cuối có 内存"))
        msgs = build_cjk_cleanup_messages("Bản cuối có 内存 [1]")
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["role"], "system")
        self.assertIn("[1]", msgs[1]["content"])

    def test_should_block_cjk_in_vllm_respects_user_intent_and_flag(self):
        from qwen_chat.language import should_block_cjk_in_vllm

        self.assertTrue(should_block_cjk_in_vllm([
            {"role": "system", "content": "Bạn là trợ lý tiếng Việt."},
            {"role": "user", "content": "Những điều cần chuẩn bị khi triệt sản mèo cái"},
        ]))
        self.assertTrue(should_block_cjk_in_vllm([
            {"role": "user", "content": [{"type": "text", "text": "Tóm tắt báo cáo tài chính"}]},
        ]))
        self.assertFalse(should_block_cjk_in_vllm([
            {"role": "user", "content": "Dịch sang tiếng Trung: Xin chào"},
        ]))
        self.assertFalse(should_block_cjk_in_vllm([
            {"role": "user", "content": "Giải thích từ 人工智能"},
        ]))
        with patch.dict(os.environ, {"QWEN_CJK_GUARD_ENABLED": "0"}):
            self.assertFalse(should_block_cjk_in_vllm([
                {"role": "user", "content": "Chuẩn bị triệt sản mèo cái"},
            ]))


if __name__ == "__main__":
    unittest.main()
