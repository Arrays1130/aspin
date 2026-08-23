from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.types import OpenApp, Plan


class PlannerContextExpiryTests(unittest.TestCase):
    def test_last_plan_expires(self) -> None:
        from aspin import planner

        planner._LAST_PLAN = None
        planner._CONTEXT_AT = 0.0
        planner.remember_plan(Plan(actions=[OpenApp(app="notepad")], source="heuristic"))
        self.assertIsNotNone(planner.last_plan())
        with patch("aspin.planner.time.monotonic", return_value=planner._CONTEXT_AT + 91.0):
            self.assertIsNone(planner.last_plan())
            self.assertFalse(planner._in_music_context())


class EngineStopTests(unittest.TestCase):
    def test_engine_stop_cancels_listen_and_queues(self) -> None:
        from aspin.__main__ import _engine_stop
        from aspin.action_queue import enqueue_plan, queue_depth
        from aspin.hotkeys import is_stopped, reset_stop
        from aspin.stt_queue import drain as drain_stt
        from aspin.voice import listen_cancelled, reset_listen_cancel

        reset_stop()
        reset_listen_cancel()
        drain_stt()
        plan = Plan(actions=[OpenApp(app="notepad")], source="heuristic")
        enqueue_plan(
            Config(),
            command="open notepad",
            safe=plan,
            transcript=None,
            video_demo=False,
        )
        self.assertGreater(queue_depth(), 0)
        with patch("aspin.__main__.speak"), patch("aspin.__main__.emit"), patch("aspin.__main__.set_status"):
            _engine_stop(speak_ack=False)
        self.assertTrue(listen_cancelled())
        self.assertTrue(is_stopped())
        self.assertEqual(queue_depth(), 0)
        reset_stop()
        reset_listen_cancel()


class UniqueWavTests(unittest.TestCase):
    def test_utterance_paths_are_unique(self) -> None:
        import time
        import uuid
        from pathlib import Path

        paths = {
            Path(f"utterance-{time.time_ns()}-{uuid.uuid4().hex[:8]}.wav")
            for _ in range(20)
        }
        self.assertEqual(len(paths), 20)


if __name__ == "__main__":
    unittest.main()
