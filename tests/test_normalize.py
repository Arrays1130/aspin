from __future__ import annotations

import unittest

from aspin.normalize import (
    cleanup_transcript,
    has_clear_command,
    has_wake_word,
    is_likely_garbage,
    should_act_transcript,
    should_follow_up_act,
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
        self.assertFalse(
            is_likely_garbage("CAST Open Notepad. CAST Open Notepad. CAST Open Notepad.")
        )
        self.assertTrue(should_act_transcript(
            "CAST Open Notepad. CAST Open Notepad. CAST Open Notepad.",
            require_wake=True,
        ))
        self.assertEqual(
            cleanup_transcript("CAST Open Notepad. CAST Open Notepad. CAST Open Notepad.").lower(),
            "open notepad",
        )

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
        self.assertFalse(has_wake_word("hey gem open spotify"))
        self.assertFalse(has_wake_word("Gemini play music"))
        self.assertFalse(has_wake_word("open Spotify"))
        cleaned = cleanup_transcript("CAST OPEN SPOTIFY")
        self.assertEqual(cleaned.lower(), "open spotify")
        self.assertFalse(has_wake_word(cleaned))

    def test_should_act_ignores_noise_when_wake_required(self) -> None:
        self.assertFalse(should_act_transcript("Aya! Aya! Aya! Aya!", require_wake=True))
        self.assertFalse(should_act_transcript("Agap", require_wake=True))
        self.assertFalse(should_act_transcript("spotify", require_wake=True))
        # Strict wake: clear desktop commands without CAST must not act (ambient TV/chat).
        self.assertFalse(should_act_transcript("open notepad", require_wake=True))
        self.assertFalse(should_act_transcript("notepad", require_wake=True))
        self.assertFalse(should_act_transcript("open note pad", require_wake=True))
        self.assertFalse(should_act_transcript("open Spotify", require_wake=True))
        self.assertFalse(should_act_transcript("play back in black", require_wake=True))
        self.assertFalse(should_act_transcript("it cost money to play Spotify", require_wake=True))
        # Knowledge Q&A: Whisper often drops CAST — still answer.
        self.assertTrue(should_act_transcript("ano ang RAM", require_wake=True))
        self.assertTrue(should_act_transcript("what is an information system", require_wake=True))
        self.assertTrue(should_act_transcript("CAST ano ang RAM", require_wake=True))
        # Type follow-up after open: allow without CAST when session/target exists.
        from aspin.session import get_session, reset_session

        reset_session()
        self.assertFalse(should_act_transcript("type hello world", require_wake=True))
        get_session().remember_app("notepad")
        self.assertTrue(should_act_transcript("type hello world", require_wake=True))
        get_session().engage(90.0)
        self.assertTrue(should_act_transcript("type hello world", require_wake=True))
        self.assertTrue(should_act_transcript("CAST type hello world", require_wake=True))
        reset_session()
        self.assertTrue(should_act_transcript("CAST OPEN SPOTIFY", require_wake=True))
        self.assertTrue(should_act_transcript("Aspin open Spotify", require_wake=True))
        self.assertTrue(should_act_transcript("CAST notepad", require_wake=True))
        self.assertTrue(should_act_transcript("CAST play About You", require_wake=True))
        self.assertTrue(should_act_transcript("cost open spotify", require_wake=True))
        self.assertTrue(should_act_transcript("open Spotify", require_wake=False))
        self.assertTrue(should_act_transcript("back in black", require_wake=False))
        self.assertFalse(should_act_transcript("back in black", require_wake=True))

    def test_follow_up_ignores_bare_song_titles(self) -> None:
        from aspin.session import get_session, reset_session

        reset_session()
        get_session().engage(90.0)
        get_session().remember_spotify_query("about you")
        # Ambient titles must not act — say "play …" or CAST …
        self.assertFalse(should_follow_up_act("back in black"))
        self.assertFalse(should_follow_up_act("espresso"))
        self.assertTrue(should_follow_up_act("play back in black"))
        self.assertTrue(should_follow_up_act("CAST play espresso"))
        reset_session()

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
        self.assertIn("notepad", cleanup_transcript("open pekines").lower())
        self.assertIn("notepad", cleanup_transcript("CAST. Open Pekines. CAST. Op").lower())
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

    def test_repairs_type_mishearings(self) -> None:
        self.assertEqual(cleanup_transcript("Import hello world").lower(), "type hello world")
        self.assertEqual(cleanup_transcript("Empot hello world").lower(), "type hello world")
        self.assertEqual(cleanup_transcript("emport hello world").lower(), "type hello world")
        self.assertEqual(cleanup_transcript("halo world").lower(), "hello world")

    def test_demo_song_and_app_aliases(self) -> None:
        self.assertIn("about you", cleanup_transcript("a bout you").lower())
        self.assertIn("about you", cleanup_transcript("about u").lower())
        self.assertIn("figma", cleanup_transcript("open fig ma").lower())
        self.assertIn("notion", cleanup_transcript("open no shun").lower())
        self.assertIn("discord", cleanup_transcript("open disk cord").lower())
        self.assertIn("chrome", cleanup_transcript("open gogle chrome").lower())

    def test_natural_taglish_pause_and_window(self) -> None:
        self.assertEqual(cleanup_transcript("pause muna").lower(), "pause")
        self.assertEqual(cleanup_transcript("next na lang").lower(), "next")
        cleaned = cleanup_transcript("pwede bang i-minimize yang window").lower()
        self.assertIn("minimize", cleaned)
        self.assertIn("yan", cleaned)

    def test_follow_up_requires_command_shape(self) -> None:
        self.assertTrue(should_follow_up_act("type hello world"))
        self.assertTrue(should_follow_up_act("Import hello world"))
        self.assertTrue(should_follow_up_act("hello world"))
        self.assertTrue(should_follow_up_act("close notepad"))
        self.assertTrue(should_follow_up_act("isara ang chrome"))
        self.assertTrue(should_follow_up_act("what's up here"))
        self.assertTrue(should_follow_up_act("ano ang RAM"))
        self.assertFalse(should_follow_up_act("random ambient speech"))
        self.assertFalse(should_follow_up_act("spotify"))
        # Clear commands still act even when Whisper confidence is weak (quiet mic).
        self.assertTrue(should_follow_up_act("type hello world", avg_logprob=-1.5))
        self.assertTrue(should_follow_up_act("move notepad here", avg_logprob=-1.4))
        self.assertTrue(should_follow_up_act("open spotify", avg_logprob=-1.8))
        self.assertFalse(should_follow_up_act("mmm hmm yeah", avg_logprob=-0.4))

    def test_follow_up_bare_app_after_cast_session(self) -> None:
        from aspin.session import get_session, reset_session

        reset_session()
        self.assertFalse(should_follow_up_act("notepad"))
        get_session().engage(90.0)
        self.assertTrue(should_follow_up_act("notepad"))
        self.assertTrue(should_follow_up_act("spotify"))
        self.assertTrue(should_follow_up_act("ano ang RAM"))
        reset_session()
        self.assertFalse(should_follow_up_act("spotify"))

    def test_preserves_stop_phrases(self) -> None:
        from aspin.normalize import is_stop_phrase

        self.assertEqual(cleanup_transcript("tama na").lower(), "tama na")
        self.assertEqual(cleanup_transcript("CAST tama na").lower(), "tama na")
        self.assertEqual(cleanup_transcript("huwag na").lower(), "huwag na")
        self.assertTrue(is_stop_phrase("CAST tama na"))
        self.assertTrue(is_stop_phrase("tama na"))
        self.assertTrue(is_stop_phrase("huwag na"))
        self.assertFalse(is_stop_phrase("tama"))
    def test_tagalog_open_app_spacing(self) -> None:
        self.assertEqual(cleanup_transcript("e open spotify").lower(), "open spotify")
        self.assertEqual(cleanup_transcript("e open ko spotify").lower(), "open spotify")
        self.assertEqual(cleanup_transcript("e open ang spotify").lower(), "open spotify")
        self.assertEqual(cleanup_transcript("buksan mo spotify").lower(), "buksan spotify")
        self.assertEqual(cleanup_transcript("buksan mo ang spotify").lower(), "buksan spotify")
        self.assertEqual(cleanup_transcript("i-open ang spotify").lower(), "open spotify")
        self.assertEqual(cleanup_transcript("paki open spotify").lower(), "open spotify")
        self.assertEqual(cleanup_transcript("spotifly").lower(), "spotify")
        self.assertEqual(cleanup_transcript("espotipay").lower(), "spotify")
        self.assertEqual(cleanup_transcript("pakibukas notepad").lower(), "open notepad")
        self.assertEqual(cleanup_transcript("pakisara spotify").lower(), "close spotify")
        self.assertEqual(cleanup_transcript("ipasara mo notepad").lower(), "close notepad")
        self.assertEqual(cleanup_transcript("isarado mo chrome").lower(), "close chrome")
        self.assertEqual(cleanup_transcript("open ulit").lower(), "reopen")
        self.assertEqual(cleanup_transcript("buksan muli").lower(), "reopen")
        self.assertEqual(cleanup_transcript("quit mo spotify").lower(), "quit spotify")
        self.assertEqual(cleanup_transcript("exit spotify").lower(), "quit spotify")
        self.assertEqual(cleanup_transcript("notepad aspin").lower(), "notepad")
        self.assertEqual(cleanup_transcript("spotify aspen").lower(), "spotify")
        self.assertEqual(cleanup_transcript("Anu aoi").lower(), "ano ang black hole")
        self.assertEqual(cleanup_transcript("ano aoi").lower(), "ano ang black hole")
        self.assertEqual(cleanup_transcript("anu ang blackhole").lower(), "ano ang black hole")
        self.assertTrue(has_clear_command("ano ang black hole"))
        self.assertTrue(should_follow_up_act("Anu aoi"))
        self.assertTrue(has_clear_command("isara"))
        self.assertTrue(has_clear_command("fokus"))
        self.assertTrue(should_follow_up_act("isara"))
        self.assertTrue(should_follow_up_act("focus"))


if __name__ == "__main__":
    unittest.main()

