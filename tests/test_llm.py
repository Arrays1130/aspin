from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from aspin.config import Config
from aspin.llm import chat_json, ollama_available, parse_llm_json, reset_ollama_cache, warmup_ollama


class LlmParseTests(unittest.TestCase):
    def test_parse_plain_object(self) -> None:
        parsed = parse_llm_json('{"actions":[{"type":"open_app","app":"notepad"}]}')
        assert parsed is not None
        self.assertEqual(parsed["actions"][0]["app"], "notepad")

    def test_parse_fenced_and_list(self) -> None:
        fenced = parse_llm_json('```json\n{"actions":[]}\n```')
        assert fenced is not None
        self.assertEqual(fenced["actions"], [])
        listed = parse_llm_json('[{"type":"ask_popup","message":"Hi"}]')
        assert listed is not None
        self.assertEqual(listed["actions"][0]["message"], "Hi")

    def test_parse_rejects_garbage(self) -> None:
        self.assertIsNone(parse_llm_json("not json"))
        self.assertIsNone(parse_llm_json(""))


class LlmClientTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_ollama_cache()

    def tearDown(self) -> None:
        reset_ollama_cache()

    def test_available_is_cached(self) -> None:
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"models": [{"name": "llama3.1:8b"}]}
        with patch("aspin.llm.httpx.Client") as client_cls:
            client_cls.return_value.__enter__.return_value.get.return_value = response
            self.assertTrue(ollama_available(Config(model="llama3.1:8b")))
            self.assertTrue(ollama_available(Config(model="llama3.1:8b")))
        self.assertEqual(client_cls.return_value.__enter__.return_value.get.call_count, 1)

    def test_available_requires_configured_model(self) -> None:
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"models": [{"name": "other:7b"}]}
        with patch("aspin.llm.httpx.Client") as client_cls:
            client_cls.return_value.__enter__.return_value.get.return_value = response
            self.assertFalse(ollama_available(Config(model="qwen2.5:7b")))

    def test_ollama_status_reports_missing_model(self) -> None:
        from aspin.llm import ollama_status

        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"models": [{"name": "llama3.1:8b"}]}
        with patch("aspin.llm.httpx.Client") as client_cls:
            client_cls.return_value.__enter__.return_value.get.return_value = response
            ok, message = ollama_status(Config(model="missing:1b"))
        self.assertFalse(ok)
        self.assertIn("missing", message.lower())

    def test_chat_json_sends_keep_alive(self) -> None:
        response = MagicMock()
        response.json.return_value = {
            "message": {"content": '{"actions":[{"type":"open_app","app":"notepad"}]}'}
        }
        response.raise_for_status = MagicMock()
        with patch("aspin.llm.httpx.Client") as client_cls:
            client_cls.return_value.__enter__.return_value.post.return_value = response
            parsed = chat_json(Config(), "sys", "user", timeout=12.0)
        payload = client_cls.return_value.__enter__.return_value.post.call_args.kwargs["json"]
        self.assertEqual(payload["keep_alive"], "30m")
        self.assertEqual(payload["format"], "json")
        assert parsed is not None
        self.assertEqual(parsed["actions"][0]["app"], "notepad")

    def test_warmup_posts_short_chat(self) -> None:
        response = MagicMock()
        response.raise_for_status = MagicMock()
        with patch("aspin.llm.httpx.Client") as client_cls:
            client_cls.return_value.__enter__.return_value.post.return_value = response
            self.assertTrue(warmup_ollama(Config(), timeout=2.0))
        payload = client_cls.return_value.__enter__.return_value.post.call_args.kwargs["json"]
        self.assertEqual(payload["keep_alive"], "30m")
        self.assertEqual(payload["options"]["num_predict"], 4)


if __name__ == "__main__":
    unittest.main()
