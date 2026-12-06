from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.turn import handle_turn, run_once
from aspin.turn_types import TurnResult
from aspin.types import OpenApp, Plan


class TurnPipelineTests(unittest.TestCase):
    def test_dry_run_skips_execute(self) -> None:
        plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        with (
            patch("aspin.turn.load_config", return_value=Config()),
            patch("aspin.turn.plan_turn", return_value=plan),
            patch("aspin.turn.review_plan", return_value=plan),
            patch("aspin.turn.run_plan") as run_plan,
            patch("aspin.turn.log_event"),
            patch("aspin.turn.set_status"),
            patch("aspin.turn.emit"),
            patch("aspin.turn.log"),
        ):
            code = handle_turn("open notepad", dry_run=True)
        self.assertEqual(code, 0)
        run_plan.assert_called_once()

    def test_presentation_mode_enqueues(self) -> None:
        config = Config(presentation_mode=True)
        plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        with (
            patch("aspin.turn.load_config", return_value=config),
            patch("aspin.turn.plan_turn", return_value=plan),
            patch("aspin.turn.review_plan", return_value=plan),
            patch("aspin.action_queue.enqueue_plan", return_value=True) as enqueue,
            patch("aspin.turn.execute_safe_plan") as execute,
            patch("aspin.turn.log_event"),
            patch("aspin.turn.set_status"),
            patch("aspin.turn.emit"),
            patch("aspin.turn.log"),
            patch("aspin.turn.speakable_plan", return_value="open notepad"),
            patch("aspin.turn.plan_preview", return_value="open notepad"),
        ):
            code = handle_turn("open notepad", dry_run=False, config=config)
        self.assertEqual(code, 0)
        enqueue.assert_called_once()
        execute.assert_not_called()

    def test_always_listen_enqueues(self) -> None:
        config = Config(presentation_mode=False, always_listen=True)
        plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        with (
            patch("aspin.turn.load_config", return_value=config),
            patch("aspin.turn.plan_turn", return_value=plan),
            patch("aspin.turn.review_plan", return_value=plan),
            patch("aspin.action_queue.enqueue_plan", return_value=True) as enqueue,
            patch("aspin.turn.execute_safe_plan") as execute,
            patch("aspin.turn.log_event"),
            patch("aspin.turn.set_status"),
            patch("aspin.turn.emit"),
            patch("aspin.turn.log"),
            patch("aspin.turn.speakable_plan", return_value="open notepad"),
            patch("aspin.turn.plan_preview", return_value="open notepad"),
            patch("aspin.turn.speakable_ack", return_value=""),
        ):
            code = handle_turn("open notepad", dry_run=False, config=config)
        self.assertEqual(code, 0)
        enqueue.assert_called_once()
        execute.assert_not_called()

    def test_sync_mode_executes(self) -> None:
        config = Config(presentation_mode=False, always_listen=False)
        plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        with (
            patch("aspin.turn.load_config", return_value=config),
            patch("aspin.turn.plan_turn", return_value=plan),
            patch("aspin.turn.review_plan", return_value=plan),
            patch(
                "aspin.turn.execute_safe_plan",
                return_value=TurnResult(code=0, outcome="ok", planner_source="heuristic"),
            ) as execute,
            patch("aspin.turn.log_event"),
            patch("aspin.turn.set_status"),
            patch("aspin.turn.emit"),
            patch("aspin.turn.log"),
            patch("aspin.turn.speakable_plan", return_value="open notepad"),
            patch("aspin.turn.plan_preview", return_value="open notepad"),
            patch("aspin.turn.speakable_ack", return_value="ok"),
            patch("aspin.turn.speak"),
        ):
            code = handle_turn("open notepad", dry_run=False, config=config)
        self.assertEqual(code, 0)
        execute.assert_called_once()

    def test_run_once_alias(self) -> None:
        with patch("aspin.turn.handle_turn", return_value=0) as handle:
            self.assertEqual(run_once("open notepad"), 0)
        handle.assert_called_once()


if __name__ == "__main__":
    unittest.main()
