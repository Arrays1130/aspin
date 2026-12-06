from __future__ import annotations

import unittest

from aspin.planner import heuristic_plan
from aspin.safety import command_is_destructive, refusal_message, review_plan
from aspin.types import Plan, PressKeys, TypeText


class SafetyTests(unittest.TestCase):
    def test_allows_hello_world(self) -> None:
        plan = heuristic_plan("open terminal and type Hello world!")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsNotNone(review_plan("open terminal and type Hello world!", plan))

    def test_allows_video_demo_actions(self) -> None:
        plan = heuristic_plan("Aspin demo")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsNotNone(review_plan("Aspin demo", plan))

    def test_refuses_delete_intent(self) -> None:
        plan = Plan(actions=[], source="heuristic")
        self.assertIsNone(review_plan("delete file secret.txt", plan))
        self.assertIn("Refused", refusal_message("delete file secret.txt", plan))

    def test_refuses_destructive_typed_shell(self) -> None:
        plan = Plan(actions=[TypeText(text="del important.txt", press_enter=True)])
        self.assertIsNone(review_plan("open terminal and type del important.txt", plan))

    def test_refuses_alt_f4(self) -> None:
        plan = Plan(actions=[PressKeys(keys=["alt", "f4"])], source="heuristic")
        self.assertIsNone(review_plan("close with alt f4", plan))

    def test_refuses_win_key_combo(self) -> None:
        plan = Plan(actions=[PressKeys(keys=["win", "r"])], source="heuristic")
        self.assertIsNone(review_plan("open run dialog", plan))

    def test_refuses_broad_delete_intents(self) -> None:
        plan = Plan(actions=[], source="heuristic")
        self.assertIsNone(review_plan("delete this", plan))
        self.assertIsNone(review_plan("delete all files", plan))
        self.assertIsNone(review_plan("burahin mo yan", plan))

    def test_refuses_standalone_delete_key(self) -> None:
        plan = Plan(actions=[PressKeys(keys=["delete"])], source="heuristic")
        self.assertIsNone(review_plan("press delete", plan))

    def test_allows_media_keys(self) -> None:
        plan = Plan(actions=[PressKeys(keys=["playpause"])], source="heuristic")
        self.assertIsNotNone(review_plan("play", plan))

    def test_detects_shutdown(self) -> None:
        self.assertIsNotNone(command_is_destructive("shutdown the computer now"))

    def test_refuses_settings(self) -> None:
        plan = Plan(actions=[], source="heuristic")
        self.assertIsNone(review_plan("open settings", plan))
        self.assertIsNone(review_plan("change settings", plan))
        self.assertIn("settings", refusal_message("open settings", plan).lower())


if __name__ == "__main__":
    unittest.main()
