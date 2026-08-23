from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.normalize import cleanup_transcript
from aspin.transcript import Transcript
from aspin.voice import IdleListen, VoiceError


def _tx(raw: str) -> Transcript:
    return Transcript(raw=raw, cleaned=cleanup_transcript(raw))


class ListenWakeTests(unittest.TestCase):
    def setUp(self) -> None:
        from aspin.__main__ import _disengage

        _disengage()

    def test_wake_mode_silently_ignores_voice_error(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch(
                "aspin.__main__.transcribe_wav",
                side_effect=VoiceError("Hindi ko na-catch. Ulitin mo."),
            ),
            patch("aspin.__main__.speak") as speak,
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        speak.assert_not_called()
        run_once.assert_not_called()
        emit.assert_called_once_with("will_do", text="Pinapakinggan…", sticky=False)

    def test_talk_mode_speaks_on_voice_error(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch(
                "aspin.__main__.transcribe_wav",
                side_effect=VoiceError("Hindi ko na-catch. Ulitin mo."),
            ),
            patch("aspin.__main__.speak") as speak,
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=False)
        self.assertEqual(code, 1)
        speak.assert_called()
        run_once.assert_not_called()

    def test_wake_mode_ignores_app_name_without_wake(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("spotify")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_not_called()

    def test_wake_mode_acts_on_raw_wake_word(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("CAST OPEN SPOTIFY")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.args[0].lower(), "open spotify")
        emit.assert_called()

    def test_wake_mode_ignores_clear_verb_without_wake(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("open notepad")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_not_called()

    def test_wake_mode_idle_is_silent(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", side_effect=IdleListen("idle")),
            patch("aspin.__main__.speak") as speak,
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        speak.assert_not_called()
        run_once.assert_not_called()
        emit.assert_not_called()

    def test_wake_mode_passes_wake_to_recorder(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", side_effect=IdleListen("idle")) as record,
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            listen_once(require_wake=True)
        record.assert_called_once()
        self.assertTrue(record.call_args.kwargs.get("wake"))
        self.assertFalse(record.call_args.kwargs.get("follow_up"))

    def test_follow_up_acts_without_saying_cast_again(self) -> None:
        from aspin.__main__ import _engage, listen_once

        _engage()
        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav") as record,
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("type hello world")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        self.assertTrue(record.call_args.kwargs.get("follow_up"))
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.args[0].lower(), "type hello world")

    def test_wake_word_alone_starts_session(self) -> None:
        from aspin.__main__ import _in_session, listen_once

        with (
            patch("aspin.__main__.load_config", return_value=Config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("CAST")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_not_called()
        self.assertTrue(_in_session())


if __name__ == "__main__":
    unittest.main()
