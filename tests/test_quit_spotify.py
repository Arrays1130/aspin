from unittest.mock import MagicMock, patch

from aspin.confirm import needs_confirmation
from aspin.planner import heuristic_plan
from aspin.types import Plan, QuitApp


def test_heuristic_quit_spotify():
    plan = heuristic_plan("quit spotify")
    assert plan is not None
    assert len(plan.actions) == 1
    assert isinstance(plan.actions[0], QuitApp)
    assert plan.actions[0].app == "spotify"


def test_heuristic_patayin_spotify():
    plan = heuristic_plan("patayin ang spotify")
    assert plan is not None
    assert isinstance(plan.actions[0], QuitApp)


def test_quit_always_needs_confirm():
    plan = Plan(actions=[QuitApp(app="spotify")], reason="test", source="heuristic")
    msg = needs_confirmation(
        raw="quit spotify",
        cleaned="quit spotify",
        plan=plan,
        avg_logprob=0.0,
        confirm_enabled=True,
    )
    assert msg is not None
    assert "Spotify" in msg


def test_execute_quit_spotify_mock_kill():
    from aspin.config import Config
    from aspin.exec_quit import execute_quit_app
    from aspin.types import QuitApp

    with (
        patch("aspin.exec_quit.subprocess.run") as run,
        patch("aspin.exec_quit.app_process_running", return_value=False),
        patch("aspin.exec_quit.emit_will_do") as will_do,
    ):
        run.return_value = MagicMock(returncode=0)
        result = execute_quit_app(Config(), QuitApp(app="spotify"))
    assert result == "quit spotify"
    will_do.assert_called_once()
