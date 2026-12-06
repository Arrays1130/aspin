from __future__ import annotations

import unittest

from aspin.planner import heuristic_plan
from aspin.speech import speakable_ack, speakable_plan


class SpeechTests(unittest.TestCase):
    def test_open_terminal_is_spoken_in_english_by_default(self) -> None:
        plan = heuristic_plan("open terminal and type Hello world!")
        assert plan is not None
        spoken = speakable_plan(plan)
        self.assertIn("opening terminal", spoken.lower())
        self.assertIn("typing", spoken.lower())

    def test_open_terminal_tagalog_acks(self) -> None:
        plan = heuristic_plan("open terminal and type Hello world!")
        assert plan is not None
        spoken = speakable_plan(plan, "tl")
        self.assertIn("bubuksan", spoken.lower())
        self.assertIn("ita-type", spoken.lower())

    def test_video_demo_is_short(self) -> None:
        plan = heuristic_plan("Aspin demo")
        assert plan is not None
        self.assertEqual(speakable_plan(plan), "Sige. Demo time.")
        self.assertEqual(speakable_ack(plan), "Sige. Demo time.")
        self.assertEqual(plan.reason, "video-demo")
        self.assertGreaterEqual(len(plan.actions), 10)
        types = [action.type for action in plan.actions]
        self.assertGreaterEqual(types.count("caption"), 8)
        self.assertIn("open_app", types)
        self.assertIn("type_text", types)

    def test_command_ack_mirrors_language(self) -> None:
        from aspin.qa import detect_reply_lang
        from aspin.types import OpenApp, Plan, PressKeys

        en_cmd = "open notepad"
        tl_cmd = "buksan ang notepad"
        self.assertEqual(detect_reply_lang(en_cmd), "en")
        self.assertEqual(detect_reply_lang(tl_cmd), "tl")
        en_plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic", source="heuristic")
        self.assertIn("Got it", speakable_ack(en_plan, "en"))
        self.assertIn("Sige", speakable_ack(en_plan, "tl"))
        pause = Plan(
            actions=[PressKeys(keys=["playpause"])],
            reason="heuristic pause",
            source="heuristic",
        )
        self.assertIn("play/pause", speakable_plan(pause, "en").lower())
        self.assertIn("pause", speakable_plan(pause, "tl").lower())

    def test_warmer_play_ack(self) -> None:
        from aspin.types import Plan, PlaySpotify

        plan = Plan(
            actions=[PlaySpotify(query="espresso")],
            reason="heuristic spotify",
            source="heuristic",
        )
        spoken = speakable_plan(plan, "tl")
        self.assertIn("Spotify", spoken)
        self.assertIn("espresso", spoken)


if __name__ == "__main__":
    unittest.main()
