from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.qa import answer_question, extract_question, is_knowledge_question, question_plan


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

    def test_faq_ram_without_ollama(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}):
            message, source = answer_question(Config(), "ano ang RAM?")
        self.assertEqual(source, "heuristic")
        self.assertIn("Random Access Memory", message)

    def test_faq_black_hole_without_ollama(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}):
            message, source = answer_question(Config(), "ano ang black hole")
        self.assertEqual(source, "heuristic")
        self.assertIn("black hole", message.lower())

    def test_faq_photosynthesis_without_ollama(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}):
            message, source = answer_question(Config(), "explain photosynthesis")
        self.assertEqual(source, "heuristic")
        self.assertIn("Photosynthesis", message)

    def test_faq_cast_without_ollama(self) -> None:
        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}):
            message, source = answer_question(Config(), "what is CAST")
        self.assertEqual(source, "heuristic")
        self.assertIn("local", message.lower())

    def test_ollama_answers_unknown_question(self) -> None:
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.qa.ollama_available", return_value=True),
            patch(
                "aspin.qa.chat_text",
                return_value="Ang capital ng France ay Paris.",
            ),
        ):
            plan = question_plan(Config(), "what is the capital of France?")
        self.assertEqual(plan.source, "ollama")
        self.assertIn("Paris", plan.actions[0].message)

    def test_extract_question_strips_fillers(self) -> None:
        self.assertEqual(extract_question("ibig sabihin ng RAM"), "RAM")
        self.assertEqual(extract_question("anong RAM"), "RAM")
        self.assertEqual(extract_question("ano yung wifi"), "wifi")

    def test_followup_bakit_uses_history(self) -> None:
        answer_question(Config(), "ano ang RAM?")
        self.assertTrue(is_knowledge_question("bakit"))
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.qa.ollama_available", return_value=True),
            patch("aspin.qa.chat_text", return_value="Para mabilis ma-access ng CPU.") as chat,
        ):
            message, source = answer_question(Config(), "bakit")
        self.assertEqual(source, "ollama")
        self.assertIn("CPU", message)
        prompt = chat.call_args.args[2]
        self.assertIn("ram", prompt.lower())
        self.assertIn("User now", prompt)


if __name__ == "__main__":
    unittest.main()
