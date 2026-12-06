from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from aspin.action_queue import QueuedJob, _worker_loop
from aspin.config import Config
from aspin.turn_types import TurnResult
from aspin.types import OpenApp, Plan, TypeText


class ActionQueueOutcomeTests(unittest.TestCase):
    def test_partial_run_does_not_remember_success(self) -> None:
        job = QueuedJob(
            config=Config(),
            command="type hello",
            safe=Plan(
                actions=[TypeText(text="hello", press_enter=False)],
                reason="test",
                source="heuristic",
            ),
            transcript=None,
            video_demo=False,
        )
        with (
            patch("aspin.action_queue._queue") as q,
            patch("aspin.action_queue.is_stopped", return_value=False),
            patch("aspin.action_queue.reset_stop"),
            patch("aspin.action_queue.review_plan", side_effect=lambda cmd, plan: plan),
            patch(
                "aspin.action_queue.execute_safe_plan",
                return_value=TurnResult(code=1, outcome="partial", planner_source="heuristic"),
            ),
            patch("aspin.action_queue.log_event") as log_event,
            patch("aspin.action_queue.emit"),
            patch("aspin.action_queue.set_status"),
            patch("aspin.action_queue.log"),
        ):
            q.get.side_effect = [job, None]
            q.task_done = MagicMock()
            _worker_loop()
        self.assertEqual(log_event.call_count, 0)

    def test_ok_run_invokes_execute_safe_plan(self) -> None:
        plan = Plan(
            actions=[OpenApp(app="notepad")],
            reason="test",
            source="heuristic",
        )
        job = QueuedJob(
            config=Config(),
            command="open notepad",
            safe=plan,
            transcript=None,
            video_demo=False,
        )
        with (
            patch("aspin.action_queue._queue") as q,
            patch("aspin.action_queue.is_stopped", return_value=False),
            patch("aspin.action_queue.reset_stop"),
            patch("aspin.action_queue.review_plan", side_effect=lambda cmd, plan: plan),
            patch(
                "aspin.action_queue.execute_safe_plan",
                return_value=TurnResult(code=0, outcome="ok", planner_source="heuristic"),
            ) as execute,
            patch("aspin.action_queue.log_event"),
            patch("aspin.action_queue.emit"),
            patch("aspin.action_queue.set_status"),
            patch("aspin.action_queue.log"),
        ):
            q.get.side_effect = [job, None]
            q.task_done = MagicMock()
            _worker_loop()
        execute.assert_called_once()


if __name__ == "__main__":
    unittest.main()
