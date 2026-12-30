import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qwen_chat.code_sandbox import (
    RUN_CODE_TOOL_SPEC,
    _encode_attached_files,
    is_code_sandbox_enabled,
    run_isolated_code,
)


class CodeSandboxClientTests(unittest.IsolatedAsyncioTestCase):
    def test_spec_and_toggle(self):
        self.assertEqual(RUN_CODE_TOOL_SPEC["name"], "run_code")
        self.assertIn("mode", RUN_CODE_TOOL_SPEC["parameters"]["properties"])
        with patch.dict("os.environ", {"QWEN_CODE_SANDBOX_ENABLED": "0"}):
            self.assertFalse(is_code_sandbox_enabled())
        with patch.dict("os.environ", {"QWEN_CODE_SANDBOX_ENABLED": "1"}):
            self.assertTrue(is_code_sandbox_enabled())

    def test_encode_attached_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.csv"
            p.write_text("a,b\n1,2\n", encoding="utf-8")
            encoded = _encode_attached_files([{"name": "sample.csv", "path": str(p)}])
            self.assertEqual(len(encoded), 1)
            self.assertEqual(encoded[0]["name"], "sample.csv")
            self.assertEqual(base64.b64decode(encoded[0]["content_b64"]).decode("utf-8"), "a,b\n1,2\n")

    async def test_unavailable_sandbox_returns_clean_error(self):
        with patch.dict("os.environ", {"QWEN_CODE_SANDBOX_URL": "http://127.0.0.1:1"}):
            res = await run_isolated_code(code="print(1)", timeout_s=2)
        self.assertFalse(res["ok"])
        self.assertIn("sandbox", res["error"].lower())

    async def test_incomplete_batch_never_reaches_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp, patch("urllib.request.urlopen") as send:
            p = Path(tmp) / "input.csv"
            p.write_text("x\n1")
            item = {"name": "a b.csv", "path": str(p)}
            bad_batches = [
                ([item] * 11, "10 tệp"),
                ([item, {"path": str(p.with_suffix(".missing"))}], "thứ 2"),
                ([item, dict(item, name="a-b.csv")], "trùng"),
            ]
            for files, reason in bad_batches:
                result = await run_isolated_code(files=files, mode="analyze")
                self.assertFalse(result["ok"])
                self.assertIn(reason, result["error"])
            with p.open("wb") as stream:
                stream.truncate(15 * 1024 * 1024 + 1)
            result = await run_isolated_code(files=[item], mode="analyze")
            self.assertIn("15 MiB", result["error"])
            send.assert_not_called()

    async def test_no_partial_data_when_second_attachment_is_denied(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from qwen_chat.sandbox import resolve_user_attached_files

        owned = SimpleNamespace(id="ok", filename="sample.csv", path="/tmp/sample.csv")
        files = SimpleNamespace(get_file_by_id_and_user_id=AsyncMock(side_effect=[owned, None]),
                                check_access_by_user_id=AsyncMock(return_value=False))
        with patch.dict(sys.modules, {
            "open_webui.config": SimpleNamespace(UPLOAD_DIR="/tmp"),
            "open_webui.models.files": SimpleNamespace(Files=files),
        }):
            with self.assertRaisesRegex(ValueError, "quyền"):
                await resolve_user_attached_files({}, {"files": [{"id": "ok"}, {"id": "denied"}]}, "u")
        files.check_access_by_user_id.assert_awaited_once_with("denied", "u", "read")
