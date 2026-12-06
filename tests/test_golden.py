from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from aspin.config import Config
from aspin.confirm import set_pending
from aspin.normalize import cleanup_transcript, should_follow_up_act
from aspin.planner import heuristic_plan, remember_plan
from aspin.session import get_session, reset_session
from aspin.transcript import Transcript
from aspin.types import Caption, OpenApp, Plan, TypeText, Wait


def _tx(raw: str, *, avg_logprob: float = 0.0) -> Transcript:
    return Transcript(raw=raw, cleaned=cleanup_transcript(raw), avg_logprob=avg_logprob)


class GoldenPathTests(unittest.TestCase):
    def setUp(self) -> None:
        from aspin import planner

        reset_session()
        planner._LAST_PLAN = None
        planner._LAST_SUCCESS_PLAN = None
        planner._MUSIC_CONTEXT = False
        vis = patch("aspin.planner.app_visible", return_value=False)
        vis.start()
        self.addCleanup(vis.stop)

    def test_follow_up_hello_world_binds_to_opened_terminal(self) -> None:
        open_plan = heuristic_plan("open terminal")
        self.assertIsNotNone(open_plan)
        assert open_plan is not None
        remember_plan(open_plan)
        self.assertEqual(get_session().last_opened_app, "terminal")

        follow = heuristic_plan("hello world")
        self.assertIsNotNone(follow)
        assert follow is not None
        apps = [a.app for a in follow.actions if isinstance(a, OpenApp)]
        typed = [a for a in follow.actions if isinstance(a, TypeText)]
        self.assertIn("terminal", apps)
        self.assertTrue(typed)
        self.assertIn("hello world", typed[0].text.lower())

    def test_confirm_pending_blocks_other_commands(self) -> None:
        from aspin.__main__ import _act_on_transcript

        plan = Plan(
            actions=[TypeText(text="secret", press_enter=False)],
            reason="test",
            source="heuristic",
        )
        set_pending(plan, "type secret", "Oo ba?", ttl_seconds=45.0)
        with (
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.load_config", return_value=Config()),
        ):
            # Ambiguous noise during confirm stays blocked (must answer oo/hindi).
            code = _act_on_transcript(
                _tx("random ambient speech"),
                dry_run=False,
                require_wake=False,
                follow_up=True,
            )
        self.assertEqual(code, 0)
        run_once.assert_not_called()

    def test_confirm_pending_replaced_by_new_clear_command(self) -> None:
        from aspin.__main__ import _act_on_transcript

        plan = Plan(
            actions=[TypeText(text="secret", press_enter=False)],
            reason="test",
            source="heuristic",
        )
        set_pending(plan, "type secret", "Oo ba?", ttl_seconds=45.0)
        with (
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.load_config", return_value=Config()),
        ):
            # Clear new command replaces pending confirm (continuous listen).
            code = _act_on_transcript(
                _tx("open notepad"),
                dry_run=False,
                require_wake=False,
                follow_up=True,
            )
        self.assertEqual(code, 0)
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.args[0], "open notepad")

    def test_confirm_yes_runs_pending(self) -> None:
        from aspin.__main__ import _act_on_transcript

        plan = Plan(
            actions=[TypeText(text="ok", press_enter=False)],
            reason="test",
            source="heuristic",
        )
        set_pending(plan, "type ok", "Oo ba?", ttl_seconds=45.0)
        with (
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__._engage"),
        ):
            code = _act_on_transcript(
                _tx("oo"),
                dry_run=False,
                require_wake=False,
                follow_up=True,
            )
        self.assertEqual(code, 0)
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.kwargs.get("skip_confirm"), True)

    def test_phone_text_confirm_yes_uses_shared_path(self) -> None:
        from aspin.__main__ import _act_on_text_command

        plan = Plan(
            actions=[TypeText(text="ok", press_enter=False)],
            reason="test",
            source="heuristic",
        )
        set_pending(plan, "type ok", "Oo ba?", ttl_seconds=45.0)
        with (
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__._engage"),
        ):
            code = _act_on_text_command("oo")
        self.assertEqual(code, 0)
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.kwargs.get("skip_confirm"), True)
        self.assertEqual(run_once.call_args.args[0], "type ok")

    def test_demo_plan_order(self) -> None:
        plan = heuristic_plan("Aspin demo")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.reason, "video-demo")
        captions = [a.text for a in plan.actions if isinstance(a, Caption)]
        self.assertEqual(captions[0], "SA KANYA NA")
        self.assertIn("NAG SPAWN", captions)
        types = [a.type for a in plan.actions]
        self.assertIn("open_app", types)
        self.assertIn("type_text", types)
        self.assertIn("play_spotify", types)
        self.assertIn("spawn_window", types)
        # Terminal open comes before type.
        open_idx = next(i for i, a in enumerate(plan.actions) if isinstance(a, OpenApp) and a.app == "terminal")
        type_idx = next(i for i, a in enumerate(plan.actions) if isinstance(a, TypeText))
        self.assertLess(open_idx, type_idx)

    def test_follow_up_rejects_low_confidence(self) -> None:
        # Ambient / non-command still needs confidence; clear verbs always act.
        self.assertFalse(should_follow_up_act("mmm ambient noise", avg_logprob=-1.2))
        self.assertTrue(should_follow_up_act("type hello world", avg_logprob=-1.2))
        self.assertTrue(should_follow_up_act("type hello world", avg_logprob=-0.4))
        self.assertTrue(should_follow_up_act("type hello world", avg_logprob=0.0))
        self.assertTrue(should_follow_up_act("move notepad here", avg_logprob=-1.5))

    def test_agent_log_silent_without_debug(self) -> None:
        root = Path(__file__).resolve().parents[1]
        stray = root / "debug-2f789b.log"
        gated = root / "debug-aspin.log"
        before_stray = stray.exists()
        before_gated = gated.stat().st_mtime if gated.exists() else None

        os.environ.pop("ASPIN_DEBUG", None)
        # Re-import would keep old flag; call agent_log which checks module _ENABLED at call time
        # via the module-level constant set at import. Force-disable for this test.
        import aspin.dbg as dbg

        was = dbg._ENABLED
        dbg._ENABLED = False
        try:
            dbg.agent_log("T", "tests/test_golden.py", "should not write", {"ok": True})
            self.assertFalse(stray.exists() and not before_stray)
            if before_gated is None:
                self.assertFalse(gated.exists())
            else:
                self.assertEqual(gated.stat().st_mtime, before_gated)
        finally:
            dbg._ENABLED = was

    def test_session_hold_capped_at_90(self) -> None:
        session = get_session()
        session.engage(600.0)
        # Still in session, but not for 600s — cap is 90.
        self.assertTrue(session.in_session())
        # engaged_until should be ~now+90, not now+600
        remaining = session.engaged_until - __import__("time").monotonic()
        self.assertLessEqual(remaining, 90.5)
        self.assertGreater(remaining, 80.0)


if __name__ == "__main__":
    unittest.main()
