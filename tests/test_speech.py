from __future__ import annotations

import unittest

from aspin.planner import heuristic_plan
from aspin.speech import speakable_ack, speakable_plan


class SpeechTests(unittest.TestCase):
    def test_open_terminal_is_spoken_in_taglish(self) -> None:
        plan = heuristic_plan("open terminal and type Hello world!")
        assert plan is not None
        spoken = speakable_plan(plan)
        self.assertIn("Opening terminal", spoken)
        self.assertIn("Typing now", spoken)

    def test_video_demo_is_short(self) -> None:
        plan = heuristic_plan("Aspin demo")
        assert plan is not None
        self.assertEqual(speakable_plan(plan), "Sige. Demo time.")
        self.assertEqual(speakable_ack(plan), "Sige. Demo time.")


if __name__ == "__main__":
    unittest.main()
