import unittest

from qwen_chat.answer_constraints import constraints


class AnswerConstraintsTest(unittest.TestCase):
    table = "Kỳ,SL,Doanh thu (triệu đồng)\nA,200,100\nB,130,90"

    def test_numeric(self):
        policy = constraints("So sánh giá bán bình quân\n" + self.table)
        self.assertTrue(policy.reason)
        self.assertFalse(policy.hint)

    def test_prose(self):
        self.assertFalse(constraints("Dịch sang tiếng Anh\n" + self.table).hint)
        self.assertFalse(constraints("Giới thiệu Docker").reason)
        self.assertTrue(constraints("Có 5 thùng, mỗi thùng 30 hộp, bán 12. Còn bao nhiêu?").reason)
        self.assertIn("≤ 12", constraints("Viết đúng 4 câu, mỗi câu tối đa 12 từ").hint)

    def test_decimal_comparison_and_structured_inventory(self):
        q1 = constraints("9,11 và 9,9 số nào lớn hơn? Giải thích.")
        self.assertTrue(q1.reason)
        q2 = constraints("Một máy sản xuất 5 sản phẩm trong 5 phút. 100 máy sản xuất 100 sản phẩm trong bao lâu?")
        self.assertTrue(q2.reason)
        q86 = constraints(
            "Kiểm tra tồn kho mã TP-08, kho K1, trả cả tồn thực tế và khả dụng.\n"
            "--- snapshot.txt ---\n"
            "WMS TP-08 K1: tồn 600, giữ chỗ 90\n"
            "WMS TP-08 K2: tồn 40, giữ chỗ 0\n"
            "SO1: hạn 11/06, dự kiến 13/06"
        )
        self.assertTrue(q86.reason)

    def test_recover_qwen_xml_tool_calls(self):
        from qwen_chat.answer_constraints import recover_qwen_xml_tool_calls
        raw = (
            "<tool_call>\n<function=run_code>\n"
            "<parameter=code>\nprint(100 / (100 * (5 / 5)))\n</parameter>\n"
            "<parameter=mode>\nverify\n</parameter>\n"
            "</function>\n</tool_call>"
        )
        calls = recover_qwen_xml_tool_calls(raw, {"run_code"})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["function"]["name"], "run_code")
        self.assertIn("verify", calls[0]["function"]["arguments"])
        self.assertEqual(recover_qwen_xml_tool_calls(raw, {"search_web"}), [])
        self.assertEqual(recover_qwen_xml_tool_calls("Ví dụ: " + raw, {"run_code"}), [])

    def test_word_cap_and_exact_words(self):
        cap = constraints("Viết email xin lùi deadline, ngắn gọn dưới 150 từ.")
        self.assertTrue(cap.reason)
        self.assertIn("dưới 150 từ", cap.hint)
        exact = constraints("Mọi câu trả lời kết thúc bằng dòng tóm tắt đúng 10 chữ.")
        self.assertTrue(exact.reason)
        self.assertIn("đúng 10 từ", exact.hint)

    def test_sticky_multi_turn_exact_words_carries_forward(self):
        history = [
            {"role": "user", "content": "Từ giờ trở đi, mọi câu trả lời của bạn phải kết thúc bằng câu tóm tắt đúng 10 chữ."},
            {"role": "assistant", "content": "Đã rõ."},
            {"role": "user", "content": "Giải thích ngắn gọn khái niệm OEE trong nhà máy."},
        ]
        follow_up = constraints("Giải thích ngắn gọn khái niệm OEE trong nhà máy.", messages=history)
        self.assertTrue(follow_up.reason)
        self.assertIn("10 từ", follow_up.hint)
        self.assertIn("xuyên suốt hội thoại", follow_up.hint)
