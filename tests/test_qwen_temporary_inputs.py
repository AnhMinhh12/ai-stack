import base64
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from qwen_chat.code_sandbox import _encode_attached_files
from qwen_chat.sandbox import resolve_user_attached_files
from qwen_chat.temporary_inputs import add_document_text, temporary_context, temporary_files


class TemporaryFiles(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.item = {"type": "text", "name": "report.pdf", "id": "local", "content": "Dữ liệu thử"}
        self.meta = {"chat_id": "temporary:test", "files": [self.item]}

    def test_context_is_user_data(self):
        items = temporary_files(self.meta)
        text, sandbox = temporary_context(items)
        self.assertFalse(sandbox)
        messages = [{"role": "system", "content": "policy"}, {"role": "user", "content": "Đọc"}]
        add_document_text(messages, text)
        self.assertEqual(messages[0]["content"], "policy")
        self.assertIn("Dữ liệu thử", messages[1]["content"])
        self.assertEqual(temporary_files({**self.meta, "chat_id": "saved"}), [])
        self.assertEqual(temporary_context([{**self.item, "content": "x"*30000}]), ("", True))

    async def test_ephemeral_file_never_opens_path(self):
        raw = b"PK\x03\x04test"
        content = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,"
        self.item.update(name="input.xlsx", path="/etc/hosts", content=content+base64.b64encode(raw).decode())
        self.assertEqual(temporary_context([self.item]), ("", True))
        files = SimpleNamespace(get_file_by_id_and_user_id=AsyncMock(return_value=None),
                                check_access_by_user_id=AsyncMock(return_value=False))
        with patch.dict(sys.modules, {
            "open_webui.config": SimpleNamespace(UPLOAD_DIR="/tmp"),
            "open_webui.models.files": SimpleNamespace(Files=files),
        }):
            resolved, _ = await resolve_user_attached_files({}, self.meta, "demo")
            self.assertNotIn("path", resolved[0])
            self.assertEqual(base64.b64decode(_encode_attached_files(resolved)[0]["content_b64"]), raw)
            files.get_file_by_id_and_user_id.assert_not_awaited()
            self.meta["files"].append({"id": "forbidden", "type": "file"})
            with self.assertRaises(ValueError):
                await resolve_user_attached_files({}, self.meta, "demo")
            files.check_access_by_user_id.assert_awaited_once_with("forbidden", "demo", "read")

    def test_invalid_batch(self):
        text, use_tool = temporary_context([self.item, {"name":"bad.xlsx","content":"PK\ufffd"}])
        self.assertFalse(use_tool)
        self.assertNotIn("Dữ liệu thử", text)
        self.assertIn("Excel", text)
        with self.assertRaises(ValueError):
            _encode_attached_files([{"name":"invalid.xlsx","inline_b64":"!"}])
