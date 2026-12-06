from unittest.mock import patch

import pytest

from aspin.config import Config
from aspin.exec_input import execute_type_text
from aspin.session import get_session, reset_session
from aspin.types import TypeText


def test_type_focus_fail_emits_bilingual_error():
    reset_session()
    get_session().remember_app("notepad")
    config = Config()
    action = TypeText(text="hello", press_enter=False)
    with (
        patch("aspin.exec_input.last_focused_app", return_value=None),
        patch("aspin.exec_input.ensure_app_focused", return_value=False),
        patch("aspin.exec_input.foreground_matches_app", return_value=False),
        patch("aspin.exec_input.open_wait_for"),
        patch("aspin.exec_input.focus_fail") as fail,
        patch("aspin.apps.find_app_window", return_value=None),
        patch("aspin.apps.focus_app_window", return_value=False),
    ):
        with pytest.raises(RuntimeError):
            execute_type_text(config, action)
        fail.assert_called_once()


def test_type_prefers_session_target_over_stale_focus():
    reset_session()
    get_session().remember_app("notepad")
    config = Config()
    action = TypeText(text="hello world", press_enter=False)
    focused_targets: list[str | None] = []

    def fake_ensure(app, _config):
        focused_targets.append(app)
        return True

    with (
        patch("aspin.exec_input.last_focused_app", return_value="spotify"),
        patch("aspin.exec_input.ensure_app_focused", side_effect=fake_ensure),
        patch("aspin.exec_input.foreground_matches_app", return_value=True),
        patch("aspin.exec_input._click_target_for_caret"),
        patch("aspin.exec_input._type_with_sounds") as typed,
    ):
        result = execute_type_text(config, action)
    assert result.startswith("typed")
    assert focused_targets == ["notepad"]
    typed.assert_called_once()


def test_followup_type_skips_low_confidence_confirm():
    from aspin.confirm import needs_confirmation
    from aspin.types import FocusApp, Plan, TypeText, Wait

    reset_session()
    get_session().remember_app("terminal")
    plan = Plan(
        actions=[
            FocusApp(app="terminal"),
            Wait(seconds=0.18),
            TypeText(text="echo Hello world!", press_enter=True),
        ],
        reason="followup type",
        source="heuristic",
    )
    msg = needs_confirmation(
        raw="type hello world",
        cleaned="type hello world",
        plan=plan,
        avg_logprob=-1.1,
        confirm_enabled=True,
    )
    assert msg is None
