import json
import unittest
from unittest.mock import patch

from qwen_chat.python_review import checked_stream, enabled, review
from qwen_chat.python_check import diagnose

CALL = "def seed(db):\n    pass\ndb = 1\nseed()\n"
ROWS = """def pick(rows):
    return [q for d, q in rows]
rows = cur.execute('SELECT id, date, qty FROM schedules').fetchall()
pick(rows)
"""


class Checks(unittest.TestCase):
    def test_calls(self):
        self.assertIn("db", diagnose(CALL)[4])
        self.assertIn(3, diagnose("def f(a):\n    pass\nf(1,2)"))
        self.assertIn(3, diagnose("def f(*, x):\n    pass\nf()"))
        self.assertFalse(diagnose("def f(a=1,*args,**kw): pass\nf()\nf(*xs)\nf(1,2,b=3)"))

    def test_syntax(self):
        self.assertIn(1, diagnose("return 5"))
        self.assertIn(1, diagnose("def f(:\n    pass"))

    def test_rows(self):
        self.assertIn("3 trường", diagnose(ROWS)[2])
        self.assertFalse(diagnose(ROWS.replace("d, q", "_, d, q")))
        self.assertFalse(diagnose(ROWS.replace("d, q", "*d, q")))
        self.assertFalse(diagnose(ROWS.replace("id, date, qty", "*")))
        self.assertIn(2, diagnose("data=[(1,2,3)]\nfor a,b in data: pass"))

    def test_dynamic(self):
        self.assertFalse(diagnose("def f(db): pass\ndef g(f): f()\nf(**args)"))
        self.assertFalse(diagnose("for x, y in unknown(): pass"))
        self.assertFalse(diagnose("@wrap\ndef f(db): pass\nf()"))

    def test_scope(self):
        with patch.dict("os.environ", QWEN_PYTHON_REVIEW="1"):
            self.assertTrue(enabled("viết chương trình python"))
            self.assertFalse(enabled("Phiên bản Python mới nhất"))
        with patch.dict("os.environ", QWEN_PYTHON_REVIEW="0"):
            self.assertFalse(enabled("write python code"))

class Stream(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite(self):
        rows = ROWS.replace("q for d, q", "qty for date, qty")
        for code, expected in [(rows, "for _, date, qty in rows"), (CALL, "seed(db)\n")]:
            fixed, warning = await review(code)
            self.assertFalse(warning)
            self.assertFalse(diagnose(fixed))
            self.assertNotEqual(fixed, code)
            self.assertIn(expected, fixed)

    async def test_ambiguous(self):
        for code in (ROWS, CALL.replace("db = 1", ""), "x = (\n",
                     "data=[(1, 'date', 3)]\nfor d,q in data: pass"):
            text, warning = await review(code)
            self.assertEqual(text, code)
            self.assertIn("dòng", warning)

    async def test_worker_failure(self):
        with patch("qwen_chat.python_review.inspect_code", side_effect=TimeoutError):
            text, warning = await review(CALL)
        self.assertEqual(text, CALL)
        self.assertIn("Chưa kiểm tra", warning)

    async def test_split_fences(self):
        async def events():
            for c in "Đây\n```python\n" + CALL + "```\nXong\n```py\n" + CALL + "```":
                yield ("data: "+json.dumps({"choices":[{"delta":{"content":c}}]})+"\n\n").encode()
            yield 'data: {"usage":{"prompt_tokens":88},"choices":[]}\n\n'
            yield "data: [DONE]\n\n"
        out = [line.decode() if isinstance(line, bytes) else line async for line in checked_stream(events())]
        self.assertEqual(out[-1], "data: [DONE]\n\n")
        self.assertIn("prompt_tokens", out[-2])
        text = "".join(json.loads(line[5:])["choices"][0]["delta"]["content"] for line in out[:-2])
        self.assertIn("seed(db)\n```\nXong", text)
        self.assertEqual(text.count("seed(db)\n"), 2)

    async def test_no_execution(self):
        code = "raise SystemExit(5)\n"
        self.assertEqual(await review(code), (code, ""))

    async def test_vllm_last_content_and_stop(self):
        async def events():
            for text, finish in [("```", None), ("python\n" + CALL, None), ("```", "stop")]:
                yield "data: " + json.dumps({"choices": [{"delta": {"content": text}, "finish_reason": finish}]})
        choices = [json.loads(line[5:])["choices"][0] async for line in checked_stream(events())]
        self.assertEqual([c["finish_reason"] for c in choices], [None, "stop"])
        self.assertIn("seed(db)\n```", choices[0]["delta"]["content"])

    async def test_bound_and_tool_passthrough(self):
        text = ("```python\n" + CALL + "```\n") * 5
        tool = 'data: {"choices":[{"delta":{"tool_calls":[{}]}}]}'
        async def events():
            yield "data: " + json.dumps({"choices":[{"delta":{"content":text}}]})
            yield tool
        out = [line async for line in checked_stream(events())]
        self.assertEqual(len(out), 6)
        self.assertEqual(out[-1], tool)
        self.assertIn("seed()", out[-2])

    async def test_connection_scope(self):
        header = "def seed(conn): pass\n"
        for body in ["with sqlite3.connect(path) as conn:\n    seed()\n",
                     "if __name__ == '__main__':\n    conn = connect()\n    seed()\n",
                     "def main(conn):\n    seed()\n"]:
            fixed, warning = await review(header + body)
            self.assertFalse(warning)
            self.assertIn("    seed(conn)", fixed)
        for body in ["if flag:\n    conn=connect()\nelse:\n    seed()\n",
                     "conn = connect()\ndel conn\nseed()\n",
                     "with connect() as conn:\n    pass\nseed()\n"]:
            fixed, warning = await review(header + body)
            self.assertTrue(warning)
            self.assertEqual(header + body, fixed)
