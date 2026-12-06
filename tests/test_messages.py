from unittest.mock import patch

from aspin import messages


def test_busy_uses_bilingual_helper():
    with patch("aspin.messages.emit_bilingual_error") as emit_err:
        messages.busy("close spotify")
    emit_err.assert_called_once()
    args, kwargs = emit_err.call_args
    assert kwargs["code"] == "busy"
    assert "Still busy" in args[0]


def test_stt_fail_taglish():
    with patch("aspin.messages.emit_bilingual_error") as emit_err:
        messages.stt_fail("cast open notepad")
    emit_err.assert_called_once()
    assert "Hindi" in emit_err.call_args[0][1]


def test_stt_fail_soft_uses_will_do_only():
    with (
        patch("aspin.messages.emit_bilingual_error") as emit_err,
        patch("aspin.bus.emit_will_do") as emit_will,
    ):
        messages.stt_fail("cast", pin_error=False)
    emit_err.assert_not_called()
    emit_will.assert_called_once()
