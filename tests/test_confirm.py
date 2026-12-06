from __future__ import annotations

import unittest

from aspin.confirm import is_no, is_yes, needs_confirmation, transcript_was_repaired
from aspin.types import ClickAt, ClickUi, MoveWindow, OpenApp, Plan, PressKeys


class ConfirmTests(unittest.TestCase):
    def test_new_command_replaces_pending_hello_world(self) -> None:
        from aspin.confirm import is_replacement_command

        self.assertTrue(is_replacement_command("CAST open Spotify", "type hello world"))
        self.assertFalse(is_replacement_command("type hello world", "type hello world"))
        self.assertFalse(is_replacement_command("oo", "type hello world"))

    def test_yes_no_phrases(self) -> None:
        self.assertTrue(is_yes("oo"))
        self.assertTrue(is_yes("sige"))
        self.assertTrue(is_no("hindi"))
        self.assertTrue(is_no("cancel"))
        self.assertTrue(is_no("tama na"))
        self.assertTrue(is_no("CAST tama na"))
        self.assertFalse(is_yes("tama na"))
        self.assertTrue(is_yes("tama"))

    def test_wake_only_not_repaired(self) -> None:
        self.assertFalse(transcript_was_repaired("CAST type hello", "type hello"))

    def test_repaired_transcript_detected(self) -> None:
        self.assertTrue(transcript_was_repaired("mufre terminal", "move terminal"))

    def test_needs_confirmation_for_repaired_move(self) -> None:
        # Safe repaired "move terminal" with good confidence auto-runs.
        plan = Plan(actions=[MoveWindow(where="cursor", app="terminal")], source="heuristic")
        msg = needs_confirmation(
            raw="mufre terminal",
            cleaned="move terminal",
            plan=plan,
            avg_logprob=-0.5,
            confirm_enabled=True,
        )
        self.assertIsNone(msg)

    def test_needs_confirmation_for_unsafe_repaired_click(self) -> None:
        plan = Plan(actions=[ClickAt(at_cursor=True)], source="heuristic")
        msg = needs_confirmation(
            raw="clik heir",
            cleaned="click here",
            plan=plan,
            avg_logprob=-0.2,
            confirm_enabled=True,
        )
        self.assertIsNotNone(msg)

    def test_needs_confirmation_for_low_confidence_click(self) -> None:
        plan = Plan(actions=[ClickAt(at_cursor=True)], source="heuristic")
        msg = needs_confirmation(
            raw="click here",
            cleaned="click here",
            plan=plan,
            avg_logprob=-1.0,
            confirm_enabled=True,
        )
        self.assertIsNotNone(msg)

    def test_needs_confirmation_for_repaired_press_keys(self) -> None:
        plan = Plan(actions=[PressKeys(keys=["enter"])], source="heuristic")
        msg = needs_confirmation(
            raw="pres enter",
            cleaned="press enter",
            plan=plan,
            avg_logprob=-0.2,
            confirm_enabled=True,
        )
        self.assertIsNotNone(msg)

    def test_dangerous_click_ui_always_confirms(self) -> None:
        plan = Plan(actions=[ClickUi(name="Delete")], source="heuristic")
        msg = needs_confirmation(
            raw="click delete",
            cleaned="click delete",
            plan=plan,
            avg_logprob=-0.1,
            confirm_enabled=False,
        )
        self.assertIsNotNone(msg)
        assert msg is not None
        self.assertIn("delete", msg.lower())

    def test_skips_confirmation_for_clean_open(self) -> None:
        plan = Plan(actions=[OpenApp(app="terminal")], source="heuristic")
        msg = needs_confirmation(
            raw="open terminal",
            cleaned="open terminal",
            plan=plan,
            avg_logprob=-0.2,
            confirm_enabled=True,
        )
        self.assertIsNone(msg)


if __name__ == "__main__":
    unittest.main()
