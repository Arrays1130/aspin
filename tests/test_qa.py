from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.qa import (
    answer_question,
    answer_question_streaming,
    detect_reply_lang,
    extract_question,
    is_knowledge_question,
    question_plan,
)


class QaTests(unittest.TestCase):
    def setUp(self) -> None:
        import aspin.qa as qa

        qa._HISTORY.clear()

    def tearDown(self) -> None:
        import aspin.qa as qa

        qa._HISTORY.clear()

    def test_detects_varied_questions(self) -> None:
        self.assertTrue(is_knowledge_question("ano ang RAM?"))
        self.assertTrue(is_knowledge_question("anong RAM"))
        self.assertTrue(is_knowledge_question("ano yung wifi"))
        self.assertTrue(is_knowledge_question("sino ang president ng pilipinas"))
        self.assertTrue(is_knowledge_question("explain photosynthesis"))
        self.assertTrue(is_knowledge_question("paliwanag mo ang gravity"))
        self.assertTrue(is_knowledge_question("ibig sabihin ng wifi"))
        self.assertTrue(is_knowledge_question("what is the capital of France?"))
        self.assertTrue(is_knowledge_question("tell me a joke"))
        self.assertFalse(is_knowledge_question("open terminal"))
        self.assertFalse(is_knowledge_question("play back in black"))

    def test_detect_reply_lang(self) -> None:
        self.assertEqual(detect_reply_lang("what is RAM?"), "en")
        self.assertEqual(detect_reply_lang("explain photosynthesis"), "en")
        self.assertEqual(detect_reply_lang("ano ang RAM?"), "tl")
        self.assertEqual(detect_reply_lang("sino ang presidente"), "tl")
        self.assertEqual(detect_reply_lang("ibig sabihin ng wifi"), "tl")

    def test_faq_ram_english(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}):
            message, source = answer_question(Config(), "what is RAM?")
        self.assertEqual(source, "heuristic")
        self.assertIn("Random Access Memory", message)
        self.assertNotIn("Dito naka-store", message)
        self.assertNotIn("Nawawala ito", message)

    def test_faq_ram_tagalog(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}):
            message, source = answer_question(Config(), "ano ang RAM?")
        self.assertEqual(source, "heuristic")
        self.assertIn("Random Access Memory", message)
        self.assertIn("Dito naka-store", message)

    def test_faq_black_hole_without_ollama(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": ""}, clear=False),
            patch("aspin.qa.gemini_available", return_value=False),
        ):
            message, source = answer_question(Config(), "ano ang black hole")
        self.assertEqual(source, "heuristic")
        self.assertIn("black hole", message.lower())
        self.assertIn("rehiyon", message.lower())

    def test_faq_photosynthesis_without_ollama(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": ""}, clear=False),
            patch("aspin.qa.gemini_available", return_value=False),
        ):
            message, source = answer_question(Config(), "explain photosynthesis")
        self.assertEqual(source, "heuristic")
        self.assertIn("Photosynthesis", message)
        self.assertIn("sunlight", message.lower())

    def test_faq_cast_without_ollama(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}, clear=False):
            message, source = answer_question(Config(), "what is CAST")
        self.assertEqual(source, "heuristic")
        self.assertIn("local", message.lower())

    def test_casual_whats_up_without_cloud(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": ""}, clear=False):
            message, source = answer_question(Config(), "what's up here?")
        self.assertEqual(source, "heuristic")
        self.assertIn("CAST", message)
        self.assertNotIn("GEMINI_API_KEY", message)

    def test_casual_kumusta_without_cloud(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": ""}, clear=False):
            message, source = answer_question(Config(), "kumusta?")
        self.assertEqual(source, "heuristic")
        self.assertIn("handa", message.lower())

    def test_ollama_uses_english_system_prompt(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0", "GEMINI_API_KEY": ""}, clear=False),
            patch("aspin.qa.gemini_available", return_value=False),
            patch("aspin.qa.ollama_available", return_value=True),
            patch(
                "aspin.qa.chat_text",
                return_value="The capital of France is Paris.",
            ) as chat,
        ):
            plan = question_plan(Config(qa_provider="ollama"), "what is the capital of France?")
        self.assertEqual(plan.source, "ollama")
        self.assertIn("Paris", plan.actions[0].message)
        system = chat.call_args.args[1]
        self.assertIn("warm, sharp voice companion", system)
        self.assertIn("Do not dodge", system)

    def test_ollama_uses_tagalog_system_prompt(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0", "GEMINI_API_KEY": ""}, clear=False),
            patch("aspin.qa.gemini_available", return_value=False),
            patch("aspin.qa.ollama_available", return_value=True),
            patch(
                "aspin.qa.chat_text",
                return_value="Ang capital ng France ay Paris.",
            ) as chat,
        ):
            plan = question_plan(Config(qa_provider="ollama"), "ano ang capital ng France?")
        self.assertEqual(plan.source, "ollama")
        system = chat.call_args.args[1]
        self.assertIn("Tagalog", system)

    def test_extract_question_strips_fillers(self) -> None:
        self.assertEqual(extract_question("ibig sabihin ng RAM"), "RAM")
        self.assertEqual(extract_question("anong RAM"), "RAM")
        self.assertEqual(extract_question("ano yung wifi"), "wifi")

    def test_followup_bakit_uses_history_and_tl_prompt(self) -> None:
        answer_question(Config(), "ano ang RAM?")
        self.assertTrue(is_knowledge_question("bakit"))
        self.assertEqual(detect_reply_lang("bakit"), "tl")
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0", "GEMINI_API_KEY": ""}, clear=False),
            patch("aspin.qa.gemini_available", return_value=False),
            patch("aspin.qa.ollama_available", return_value=True),
            patch("aspin.qa.chat_text", return_value="Para mabilis ma-access ng CPU.") as chat,
        ):
            message, source = answer_question(Config(qa_provider="ollama"), "bakit")
        self.assertEqual(source, "ollama")
        self.assertIn("CPU", message)
        prompt = chat.call_args.args[2]
        self.assertIn("ram", prompt.lower())
        self.assertIn("User now", prompt)
        self.assertIn("Tagalog", chat.call_args.args[1])

    def test_followup_why_after_english_keeps_en(self) -> None:
        answer_question(Config(), "what is RAM?")
        self.assertEqual(detect_reply_lang("why"), "en")

    def test_gemini_answers_hard_question(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": "test-key"}),
            patch("aspin.qa.gemini_available", return_value=True),
            patch(
                "aspin.qa.chat_text_gemini",
                return_value="EDSA People Power in 1986 restored democracy in the Philippines.",
            ) as gemini,
            patch("aspin.qa.chat_text") as ollama,
        ):
            plan = question_plan(
                Config(qa_provider="auto"),
                "what was EDSA people power?",
            )
        self.assertEqual(plan.source, "gemini")
        self.assertIn("EDSA", plan.actions[0].message)
        gemini.assert_called_once()
        ollama.assert_not_called()
        system = gemini.call_args.args[1]
        self.assertIn("warm, sharp voice companion", system)
        self.assertIn("Do not dodge", system)

    def test_gemini_tagalog_prompt(self) -> None:
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("aspin.qa.gemini_available", return_value=True),
            patch(
                "aspin.qa.chat_text_gemini",
                return_value="Ang EDSA ay mahalagang bahagi ng kasaysayan ng Pilipinas.",
            ) as gemini,
        ):
            message, source = answer_question(
                Config(qa_provider="gemini"),
                "ano ang EDSA people power?",
            )
        self.assertEqual(source, "gemini")
        self.assertIn("EDSA", message)
        self.assertIn("Tagalog", gemini.call_args.args[1])

    def test_no_gemini_key_falls_back_to_ollama(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0", "GEMINI_API_KEY": ""}, clear=False),
            patch("aspin.qa.gemini_available", return_value=False),
            patch("aspin.qa.ollama_available", return_value=True),
            patch("aspin.qa.chat_text_gemini") as gemini,
            patch("aspin.qa.chat_text", return_value="Paris is the capital.") as ollama,
        ):
            message, source = answer_question(
                Config(qa_provider="auto"),
                "what is the capital of France?",
            )
        self.assertEqual(source, "ollama")
        self.assertIn("Paris", message)
        gemini.assert_not_called()
        ollama.assert_called_once()

    def test_gemini_http_client_parses_response(self) -> None:
        from aspin import gemini_qa
        from aspin.gemini_qa import chat_text_gemini

        fake = {
            "candidates": [
                {"content": {"parts": [{"text": "  Manila is the capital.  "}]}}
            ]
        }
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("aspin.gemini_qa._http_client") as client_factory,
        ):
            gemini_qa._CLIENT = None
            client = client_factory.return_value
            response = client.post.return_value
            response.status_code = 200
            response.json.return_value = fake
            text = chat_text_gemini(
                Config(gemini_model="gemini-3.5-flash-lite"),
                "system",
                "what is the capital of the Philippines?",
            )
        self.assertEqual(text, "Manila is the capital.")
        client.post.assert_called_once()
        kwargs = client.post.call_args
        params = kwargs.kwargs.get("params") or (kwargs[1].get("params") if len(kwargs) > 1 else {}) or {}
        self.assertIn("key", params)

    def test_streaming_emits_chunks(self) -> None:
        chunks: list[tuple[str, bool]] = []

        def on_chunk(text: str, done: bool) -> None:
            chunks.append((text, done))

        def fake_stream(_config, _system, _user, chunk_cb, **_kwargs):
            chunk_cb("Hello", False)
            chunk_cb("Hello world", True)
            return "Hello world"

        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": "test-key"}),
            patch("aspin.qa.gemini_available", return_value=True),
            patch("aspin.qa.stream_text_gemini", side_effect=fake_stream),
        ):
            message, source = answer_question_streaming(
                Config(qa_provider="gemini"),
                "what is gravity?",
                on_chunk=on_chunk,
            )
        self.assertEqual(source, "gemini")
        self.assertEqual(message, "Hello world")
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(chunks[-1][1])

    def test_balanced_upgrades_hard_question_to_flash(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": "test-key"}),
            patch("aspin.qa.gemini_available", return_value=True),
            patch("aspin.qa.stream_text_gemini", return_value="It restored democracy in 1986.") as stream,
        ):
            answer_question_streaming(
                Config(qa_provider="gemini", qa_quality="balanced"),
                "bakit mahalaga ang EDSA people power?",
                on_chunk=lambda _t, _d: None,
            )
        self.assertEqual(stream.call_args.kwargs.get("model"), "gemini-3.5-flash")

    def test_science_faq_prefers_gemini_when_available(self) -> None:
        rich = (
            "A black hole is a region where gravity is so strong that not even light "
            "can escape. It often forms when a massive star collapses, and the event "
            "horizon marks the point of no return."
        )
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": "test-key"}),
            patch("aspin.qa.gemini_available", return_value=True),
            patch("aspin.qa.stream_text_gemini", return_value=rich) as stream,
        ):
            message, source = answer_question_streaming(
                Config(qa_provider="gemini", qa_quality="balanced"),
                "ano ang black hole?",
                on_chunk=lambda _t, _d: None,
            )
        self.assertEqual(source, "gemini")
        self.assertIn("event horizon", message.lower())
        self.assertEqual(stream.call_args.kwargs.get("model"), "gemini-3.5-flash")
        self.assertGreaterEqual(stream.call_args.kwargs.get("num_predict"), 320)

    def test_weak_gemini_answer_retries_full_flash(self) -> None:
        rich = (
            "Photosynthesis is how plants turn sunlight, water, and carbon dioxide "
            "into sugar and oxygen, powering most food chains on Earth."
        )
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": "test-key"}),
            patch("aspin.qa.gemini_available", return_value=True),
            patch("aspin.qa.stream_text_gemini", return_value="I don't know.") as stream,
            patch("aspin.qa.chat_text_gemini", return_value=rich) as chat,
        ):
            message, source = answer_question_streaming(
                Config(
                    qa_provider="gemini",
                    qa_quality="fast",
                    gemini_model="gemini-3.5-flash-lite",
                ),
                "what is photosynthesis?",
                on_chunk=lambda _t, _d: None,
            )
        self.assertEqual(source, "gemini")
        self.assertIn("sunlight", message.lower())
        stream.assert_called_once()
        self.assertEqual(chat.call_args.kwargs.get("model"), "gemini-3.5-flash")

    def test_ph_civics_faq_before_cloud(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1", "GEMINI_API_KEY": "test-key"}),
            patch("aspin.qa.gemini_available", return_value=True),
            patch("aspin.qa.stream_text_gemini") as stream,
        ):
            message, source = answer_question_streaming(
                Config(qa_provider="gemini"),
                "sino ang president ng pilipinas?",
                on_chunk=lambda _t, _d: None,
            )
        self.assertEqual(source, "heuristic")
        self.assertIn("Marcos", message)
        stream.assert_not_called()

    def test_gemini_stream_client_parses_sse(self) -> None:
        from aspin import gemini_qa
        from aspin.gemini_qa import stream_text_gemini

        chunks: list[tuple[str, bool]] = []

        def on_chunk(text: str, done: bool) -> None:
            chunks.append((text, done))

        sse_lines = [
            'data: {"candidates":[{"content":{"parts":[{"text":"Hello "}]}}]}',
            'data: {"candidates":[{"content":{"parts":[{"text":"world"}]}}]}',
        ]

        class FakeStream:
            status_code = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def iter_lines(self):
                for line in sse_lines:
                    yield line.encode("utf-8")

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("aspin.gemini_qa._http_client") as client_factory,
        ):
            gemini_qa._CLIENT = None
            client = client_factory.return_value
            client.stream.return_value = FakeStream()
            text = stream_text_gemini(
                Config(gemini_model="gemini-3.5-flash-lite"),
                "system",
                "hello",
                on_chunk,
            )
        self.assertEqual(text, "Hello world")
        self.assertGreaterEqual(len(chunks), 1)


if __name__ == "__main__":
    unittest.main()
