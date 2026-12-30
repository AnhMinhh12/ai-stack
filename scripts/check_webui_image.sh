#!/usr/bin/env bash
# Test the image with the same source overlays as Compose, without production data.
set -euo pipefail
cd "$(dirname "$0")/.."
image=${1:?Supply an Open WebUI image digest}
[[ "$image" =~ @sha256:[a-f0-9]{64}$ ]] || { echo 'Expected image@sha256:digest' >&2; exit 2; }
docker run --rm -i --network none --entrypoint python3 -w /audit \
    -v "$PWD/qwen_chat:/audit/qwen_chat:ro" \
    -v "$PWD/backend-patches:/audit/backend-patches:ro" \
    -v "$PWD/erp_ai:/audit/erp_ai:ro" \
    -v "$PWD/functions:/audit/functions:ro" \
    -v "$PWD/tests:/audit/tests:ro" \
    -v "$PWD/scripts/register_qwen_chat.py:/audit/scripts/register_qwen_chat.py:ro" \
    "$image" -B - <<'PY'
import unittest
from importlib import import_module

for dependency in ("docx", "pptx", "openpyxl", "fpdf", "pypdfium2"):
    import_module(dependency)

suite = unittest.TestSuite()
for pattern in ("test_qwen_*.py", "test_openai_key_policy.py", "test_docs_pipe.py", "test_chat_latency.py"):
    cases = unittest.TestLoader().discover("tests", pattern=pattern)
    if not cases.countTestCases():
        raise SystemExit(f"Missing tests for {pattern}")
    suite.addTests(cases)
result = unittest.TextTestRunner().run(suite)
for case, reason in result.skipped:
    print(f"Skipped {case}: {reason}")
raise SystemExit(int(not result.wasSuccessful() or bool(result.skipped)))
PY
