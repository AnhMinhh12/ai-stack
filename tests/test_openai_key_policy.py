"""Run the deployed routers' key selection offline with synthetic identities."""
import ast
import json
import logging
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse


class Denied(Exception):
    def __init__(self, status_code, detail):
        self.status_code = status_code


class ProviderKeyTests(unittest.TestCase):
    def test_chat_and_image_keys(self):
        scope = dict(json=json, os=os, urlparse=urlparse, log=logging.getLogger(__name__),
                     HTTPException=Denied, status=SimpleNamespace(HTTP_403_FORBIDDEN=403), UserModel=object)
        for filename in ("openai", "images"):
            path = Path(__file__).parents[1] / "backend-patches" / (filename + ".py")
            tree = ast.parse(path.read_text())
            tree.body = [node for node in tree.body if getattr(node, "name", "") in {
                "_is_openai_public_endpoint", "_get_user_openai_api_key",
                "openai_key_for_user", "get_openai_image_api_key"}]
            exec(compile(tree, str(path), "exec"), scope)
        user = SimpleNamespace(username="Demo", email="me@example.org", id="fixture")
        url = "https://api.openai.com/v1"
        router = SimpleNamespace(openai_key_for_user=scope["openai_key_for_user"])
        with patch.dict(sys.modules, {"open_webui.routers.openai": router}), patch.dict(os.environ):
            for select in (router.openai_key_for_user, scope["get_openai_image_api_key"]):
                for raw in ("[]", "null", "{}", '{"demo":" "}'):
                    os.environ["HTMP_OPENAI_USER_KEY_MAP"] = raw
                    with self.assertRaises(Denied) as error:
                        select(url, "bootstrap", user)
                    self.assertEqual(error.exception.status_code, 403)
                for identity in ("demo", user.email, user.id):
                    os.environ["HTMP_OPENAI_USER_KEY_MAP"] = json.dumps({identity: "mapped"})
                    self.assertEqual(select(url, "bootstrap", user), "mapped")
                    self.assertEqual(select("http://vllm:8000/v1", "local", user), "local")
