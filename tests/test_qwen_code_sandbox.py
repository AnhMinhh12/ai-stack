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
