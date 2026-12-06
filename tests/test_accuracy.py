from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.planner import _heuristic_needs_arbitration, plan_command
from aspin.types import ClickAt, MoveWindow, OpenApp, Plan, TypeText


class ArbitrationTests(unittest.TestCase):
    def test_clear_open_skips_arbitration(self) -> None:
        plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        self.assertFalse(_heuristic_needs_arbitration(plan, raw="open notepad", cleaned="open notepad"))

    def test_multi_intent_needs_arbitration(self) -> None:
        plan = Plan(
            actions=[OpenApp(app="notepad"), OpenApp(app="spotify")],
            reason="multi-intent",
            source="heuristic",
        )
        self.assertTrue(_heuristic_needs_arbitration(plan, raw=None, cleaned="open notepad and spotify"))

    def test_click_needs_arbitration(self) -> None:
        plan = Plan(actions=[ClickAt(at_cursor=True)], reason="heuristic click cursor", source="heuristic")
        self.assertTrue(_heuristic_needs_arbitration(plan, raw=None, cleaned="click dito"))

    def test_plan_command_arbitrates_ambiguous(self) -> None:
        draft = Plan(actions=[ClickAt(at_cursor=True)], reason="heuristic click cursor", source="heuristic")
        fixed = Plan(actions=[OpenApp(app="notepad")], reason="open notepad", source="ollama")
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.planner.heuristic_plan", return_value=draft),
            patch("aspin.planner.ollama_available", return_value=True),
            patch("aspin.planner.arbitrate_with_ollama", return_value=fixed) as arb,
            patch("aspin.planner.emit"),
            patch("aspin.planner.log"),
            patch("aspin.planner.agent_log"),
        ):
            plan = plan_command(Config(), "click dito", raw="clik dito")
        arb.assert_called_once()
        self.assertEqual(plan.source, "ollama")
        self.assertEqual(plan.actions[0].type, "open_app")


class FocusVerifyTests(unittest.TestCase):
    def test_type_fails_when_focus_unverified(self) -> None:
        from aspin.executor import execute_action
        from aspin.session import reset_session
        import aspin.exec_focus as exec_focus
        import aspin.executor as executor

        reset_session()
        exec_focus._last_focus_ok = False
        exec_focus._last_app = None
        executor._last_focus_ok = False
        executor._last_app = None
        with (
            patch("aspin.executor.emit"),
            patch("aspin.executor.log"),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                execute_action(Config(), TypeText(text="hello"))
        self.assertIn("magta-type", str(ctx.exception).lower())


class OpenWaitTests(unittest.TestCase):
    def test_slow_apps_get_longer_wait(self) -> None:
        from aspin.apps import open_wait_for

        self.assertGreaterEqual(open_wait_for("spotify", 0.35), 0.85)
        self.assertGreaterEqual(open_wait_for("spotify", 0.35, fast=True), 0.50)
        self.assertGreaterEqual(open_wait_for("notepad", 0.35), 0.35)

    def test_slow_app_focus_timeout_allows_cold_start(self) -> None:
        from aspin.exec_focus import focus_timeout

        self.assertGreaterEqual(focus_timeout(Config(action_fast_mode=True), "spotify"), 0.85)
        self.assertGreaterEqual(focus_timeout(Config(action_fast_mode=True), "notepad"), 0.35)


if __name__ == "__main__":
    unittest.main()
