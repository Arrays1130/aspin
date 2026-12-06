from __future__ import annotations

import threading
import time
import unittest
from unittest.mock import patch

from aspin.action_queue import queue_depth
from aspin.config import Config, _apply_presentation_mode
from aspin.normalize import cleanup_transcript
from aspin.transcript import Transcript
from aspin.turn_types import TurnResult
from aspin.types import OpenApp, Plan


def _tx(raw: str) -> Transcript:
    return Transcript(raw=raw, cleaned=cleanup_transcript(raw))


class PresentationConfigTests(unittest.TestCase):
    def test_presentation_mode_keeps_accuracy_settings(self) -> None:
        config = _apply_presentation_mode(
            Config(presentation_mode=True, whisper_model="small", whisper_device="auto")
        )
        self.assertTrue(config.confirm_ambiguous)
        self.assertTrue(config.qa_use_ollama)
        self.assertTrue(config.key_sounds)
        self.assertEqual(config.whisper_model, "small")
        self.assertEqual(config.whisper_device, "auto")
        self.assertGreaterEqual(config.whisper_beam_size, 2)
        self.assertGreaterEqual(config.silence_seconds, 0.40)
        self.assertEqual(config.wake_idle_seconds, 2.5)
        self.assertLessEqual(config.mic_block_seconds, 0.12)
        self.assertGreaterEqual(config.session_hold_seconds, 45.0)
        self.assertLessEqual(config.session_hold_seconds, 90.0)
        self.assertGreaterEqual(config.qa_timeout, 16.0)
        self.assertLessEqual(config.qa_timeout, 32.0)
        self.assertGreaterEqual(config.qa_num_predict, 160)
        self.assertLessEqual(config.qa_num_predict, 420)

    def test_normal_mode_unchanged(self) -> None:
        base = Config(presentation_mode=False, whisper_model="small")
        config = _apply_presentation_mode(base)
        self.assertEqual(config.whisper_model, "small")
        self.assertTrue(config.confirm_ambiguous)


class PresentationPlannerTests(unittest.TestCase):
    def test_presentation_tries_short_ollama_fallback(self) -> None:
        import os

        from aspin import planner
        from aspin.planner import plan_command

        planner._LAST_PLAN = None
        config = _apply_presentation_mode(Config(presentation_mode=True))
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}, clear=False),
            patch("aspin.planner.heuristic_plan", return_value=None),
            patch("aspin.planner.is_knowledge_question", return_value=False),
            patch("aspin.planner.ollama_available", return_value=True) as avail,
            patch(
                "aspin.planner.chat_json",
                return_value={"actions": [{"type": "open_app", "app": "notepad"}]},
            ) as chat,
            patch("aspin.planner_ollama.describe_desktop", return_value="Visible windows:\n- Notepad") as desktop,
            patch("aspin.planner_ollama.describe_foreground_ui", return_value="Foreground: Notepad") as ui,
            patch("aspin.planner.log"),
            patch("aspin.planner.agent_log"),
        ):
            plan = plan_command(config, "weird unknown command xyz")
        avail.assert_called()
        chat.assert_called()
        timeout = chat.call_args.kwargs.get("timeout", 99)
        self.assertGreaterEqual(timeout, 10.0)
        self.assertLessEqual(timeout, 12.0)
        desktop.assert_called()
        ui.assert_called()
        self.assertEqual(plan.actions[0].type, "open_app")


class PresentationQueueTests(unittest.TestCase):
    def test_run_once_enqueues_without_blocking(self) -> None:
        from aspin.__main__ import run_once

        config = _apply_presentation_mode(Config(presentation_mode=True))
        chosen = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        started = threading.Event()
        release = threading.Event()

        def slow_execute(*_args, **_kwargs) -> TurnResult:
            started.set()
            release.wait(timeout=2.0)
            return TurnResult(code=0, outcome="ok", planner_source="heuristic")

        with (
            patch("aspin.turn.load_config", return_value=config),
            patch("aspin.turn.set_status"),
            patch("aspin.turn.plan_turn", return_value=chosen),
            patch("aspin.turn.review_plan", return_value=chosen),
            patch("aspin.turn.plan_preview", return_value="open notepad"),
            patch("aspin.turn.speakable_plan", return_value="open notepad"),
            patch("aspin.turn.emit"),
            patch("aspin.turn.log"),
            patch("aspin.action_queue.execute_safe_plan", side_effect=slow_execute),
            patch("aspin.action_queue.log_event"),
            patch("aspin.action_queue.set_status"),
            patch("aspin.action_queue.reset_stop"),
            patch("aspin.action_queue.is_stopped", return_value=False),
        ):
            code = run_once("open notepad", dry_run=False)
            self.assertEqual(code, 0)
            deadline = time.monotonic() + 1.0
            while queue_depth() == 0 and not started.is_set() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(started.is_set() or queue_depth() > 0)
        release.set()

    def test_queued_execute_keeps_queue_status_when_busy(self) -> None:
        from aspin.plan_runner import execute_safe_plan
        from aspin.status import AgentStatus

        config = Config(presentation_mode=True)
        plan = Plan(actions=[OpenApp(app="notepad")], reason="test", source="heuristic")
        statuses: list[tuple] = []

        def capture_status(value, **kwargs):
            statuses.append((value, kwargs.get("queue_depth", 0)))

        with (
            patch("aspin.plan_runner.run_plan") as run_plan,
            patch("aspin.plan_runner.remember_success"),
            patch("aspin.plan_runner.log_event"),
            patch("aspin.plan_runner.set_status", side_effect=capture_status),
            patch("aspin.action_queue.is_busy", return_value=True),
            patch("aspin.action_queue.queue_depth", return_value=2),
        ):
            run_plan.return_value = type("R", (), {"ok": True, "outcome": "ok", "results": ["opened"]})()
            execute_safe_plan(
                config,
                command="open notepad",
                safe=plan,
                transcript=None,
                video_demo=False,
                queued=True,
            )
        self.assertTrue(any(s[0] == AgentStatus.QUEUED and s[1] == 2 for s in statuses))
        self.assertFalse(any(s[0] == AgentStatus.LISTENING for s in statuses))

    def test_bare_play_after_spotify(self) -> None:
        from aspin import planner
        from aspin.planner import heuristic_plan, remember_success

        planner._LAST_PLAN = None
        planner._LAST_SUCCESS_PLAN = None
        open_sp = heuristic_plan("open spotify")
        self.assertIsNotNone(open_sp)
        remember_success(open_sp)  # type: ignore[arg-type]
        play = heuristic_plan("play")
        self.assertIsNotNone(play)
        assert play is not None
        self.assertEqual(play.actions[0].type, "press_keys")

    def test_bare_play_without_context(self) -> None:
        from aspin import planner
        from aspin.planner import heuristic_plan

        planner._LAST_PLAN = None
        planner._LAST_SUCCESS_PLAN = None
        play = heuristic_plan("play")
        self.assertIsNotNone(play)
        assert play is not None
        self.assertEqual(play.actions[0].type, "press_keys")


class PresentationListenOverlapTests(unittest.TestCase):
    def test_listen_returns_before_transcribe(self) -> None:
        from aspin.__main__ import listen_once
        from aspin.stt_queue import drain

        drain()
        config = _apply_presentation_mode(Config(presentation_mode=True, always_listen=True))
        release = threading.Event()

        def slow_tx(*_args, **_kwargs):
            release.wait(timeout=2.0)
            return _tx("CAST open notepad")

        with (
            patch("aspin.__main__.load_config", return_value=config),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.is_busy", return_value=False),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.transcribe_wav", side_effect=slow_tx),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            started = time.monotonic()
            code = listen_once(require_wake=True)
            elapsed = time.monotonic() - started
            self.assertEqual(code, 0)
            self.assertLess(elapsed, 0.4)
            self.assertFalse(run_once.called)
            release.set()
            deadline = time.monotonic() + 1.5
            while not run_once.called and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertTrue(run_once.called)

    def test_always_listen_returns_before_transcribe(self) -> None:
        from aspin.__main__ import listen_once
        from aspin.stt_queue import drain

        drain()
        config = Config(presentation_mode=False, always_listen=True)
        release = threading.Event()

        def slow_tx(*_args, **_kwargs):
            release.wait(timeout=2.0)
            return _tx("CAST open notepad")

        with (
            patch("aspin.__main__.load_config", return_value=config),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.is_busy", return_value=False),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.transcribe_wav", side_effect=slow_tx),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
            self.assertEqual(code, 0)
            self.assertFalse(run_once.called)
            release.set()
            deadline = time.monotonic() + 1.5
            while not run_once.called and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertTrue(run_once.called)


if __name__ == "__main__":
    unittest.main()
