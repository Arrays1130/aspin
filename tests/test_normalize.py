from __future__ import annotations

import unittest

from aspin.normalize import (
    cleanup_transcript,
    has_clear_command, 
    has_wake_word,
    is_likely_garbage,
    should_act_transcript,
)


class NormalizeTests(unittest.TestCase):
    def test_strips_whisper_period_and_fillers(self) -> None:
        text = cleanup_transcript("Um, open the terminal and type hello world period")
        self.assertEqual(text.lower(), "open terminal and type hello world")

    def test_keeps_core_command(self) -> None:
        self.assertEqual(cleanup_transcript("ano ang RAM?"), "ano ang RAM")

    def test_maps_whisper_aspen_to_demo(self) -> None:
        self.assertEqual(cleanup_transcript("Aspen, demo").lower(), "demo")
        self.assertEqual(cleanup_transcript("CAST demo").lower(), "demo")
        self.assertEqual(cleanup_transcript("kast, demo").lower(), "demo")

    def test_rejects_garbage_transcripts(self) -> None:
        from aspin.normalize import is_likely_garbage

        self.assertTrue(is_likely_garbage("Aya! Aya! Aya! Aya!"))
        self.assertTrue(is_likely_garbage("Agap"))
        self.assertFalse(is_likely_garbage("open Spotify"))
        self.assertFalse(is_likely_garbage("ano ang RAM"))
        self.assertFalse(is_likely_garbage("back in black"))
        self.assertFalse(is_likely_garbage("die with a smile"))

    def test_strips_wake_word_and_repairs_whisper(self) -> None:
        text = cleanup_transcript("CAST type hello world in terminal")
        self.assertEqual(text.lower(), "type hello world in terminal")
        repaired = cleanup_transcript("CAST pillow world in hormonal")
        self.assertIn("hello world", repaired.lower())
        self.assertIn("terminal", repaired.lower())

    def test_keeps_valid_tagalog_commands(self) -> None:
        self.assertFalse(is_likely_garbage("ano ang RAM"))
        self.assertFalse(is_likely_garbage("hanapin photos of dogs"))
        self.assertFalse(is_likely_garbage("ilapit mo yung windows"))
        self.assertTrue(has_clear_command("ano ang RAM"))
        self.assertTrue(has_clear_command("hanapin photos of dogs"))
        self.assertTrue(has_clear_command("ilapit mo yung windows"))
        self.assertTrue(has_clear_command("move Spotify here"))
        self.assertTrue(has_clear_command("ilipat mo yung spotify dito"))

    def test_wake_word_is_detected_on_raw_transcript(self) -> None:
        self.assertTrue(has_wake_word("CAST open Spotify"))
        self.assertTrue(has_wake_word("CAST OPEN SPOTIFY"))
        self.assertTrue(has_wake_word("Aspin open Spotify"))
        self.assertTrue(has_wake_word("aspen, demo"))
        self.assertFalse(has_wake_word("open Spotify"))
        cleaned = cleanup_transcript("CAST OPEN SPOTIFY")
        self.assertEqual(cleaned.lower(), "open spotify")
        self.assertFalse(has_wake_word(cleaned))

    def test_should_act_ignores_noise_when_wake_required(self) -> None:
        self.assertFalse(should_act_transcript("Aya! Aya! Aya! Aya!", require_wake=True))
        self.assertFalse(should_act_transcript("Agap", require_wake=True))
        self.assertFalse(should_act_transcript("spotify", require_wake=True))
        self.assertFalse(should_act_transcript("open notepad", require_wake=True))
        self.assertFalse(should_act_transcript("open Spotify", require_wake=True))
        self.assertTrue(should_act_transcript("CAST OPEN SPOTIFY", require_wake=True))
        self.assertTrue(should_act_transcript("Aspin open Spotify", require_wake=True))
        self.assertTrue(should_act_transcript("CAST notepad", require_wake=True))
        self.assertTrue(should_act_transcript("open Spotify", require_wake=False))
        self.assertTrue(should_act_transcript("back in black", require_wake=False))
        self.assertFalse(should_act_transcript("back in black", require_wake=True))

    def test_repairs_book_sun_and_office_aliases(self) -> None:
        self.assertIn("buksan", cleanup_transcript("book sun notepad").lower())
        self.assertIn("patugtog", cleanup_transcript("pa tugtog sagip").lower())
        self.assertIn("word", cleanup_transcript("open microsoft word").lower())
        self.assertIn("excel", cleanup_transcript("open ms excel").lower())

    def test_repairs_move_tutok_terminal_stt(self) -> None:
        mufre = cleanup_transcript("mufre terminal").lower()
        self.assertIn("move", mufre)
        self.assertIn("terminal", mufre)
        emove = cleanup_transcript("e-move yung terminal").lower()
        self.assertIn("move", emove)
        self.assertIn("tutok", cleanup_transcript("naka tutuk").lower())
        self.assertIn("terminal", cleanup_transcript("termnal").lower())
        self.assertIn("terminal", cleanup_transcript("termine").lower())
        self.assertIn("terminal", cleanup_transcript("terminl").lower())
        self.assertIn("cursor", cleanup_transcript("kursor").lower())
        self.assertIn("ilipat", cleanup_transcript("elipat mo dito").lower())

    def test_repairs_common_whisper_mishears(self) -> None:
        self.assertIn("notepad", cleanup_transcript("open note pad").lower())
        self.assertIn("spotify", cleanup_transcript("open spotted fly").lower())
        self.assertIn("spotify", cleanup_transcript("spot if i").lower())
        self.assertIn("buksan", cleanup_transcript("book some notepad").lower())
        self.assertEqual(cleanup_transcript("baking black").lower(), "back in black")
        self.assertEqual(cleanup_transcript("dye with a smile").lower(), "die with a smile")
        self.assertEqual(cleanup_transcript("expresso").lower(), "espresso")

    def test_repairs_tagalog_commands_and_questions(self) -> None:
        self.assertEqual(cleanup_transcript("anong RAM").lower(), "ano ang ram")
        self.assertEqual(cleanup_transcript("sinong president ng pilipinas").lower(), "sino ang president ng pilipinas")
        self.assertIn("buksan", cleanup_transcript("book sun notepad").lower())
        self.assertIn("buksan", cleanup_transcript("buxan ang terminal").lower())
        self.assertIn("hanapin", cleanup_transcript("hanap in photos of dogs").lower())
        self.assertIn("hanapin", cleanup_transcript("maghanap sa google cats").lower())
        self.assertIn("patugtog", cleanup_transcript("tugtog back in black").lower())
        self.assertIn("type", cleanup_transcript("isulat mo hello world").lower())
        self.assertIn("click", cleanup_transcript("klik dito").lower())
        self.assertIn("dito", cleanup_transcript("ilipat detto").lower())
        self.assertFalse(is_likely_garbage("anong RAM"))
        self.assertFalse(is_likely_garbage("buksan mo ang notepad po"))
        self.assertTrue(has_wake_word("cost open spotify"))
        cleaned = cleanup_transcript("CAST buksan mo ang notepad po")
        self.assertIn("buksan", cleaned.lower())
        self.assertIn("notepad", cleaned.lower())


if __name__ == "__main__":
    unittest.main()
