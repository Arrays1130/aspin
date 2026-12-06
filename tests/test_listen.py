from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.normalize import cleanup_transcript
from aspin.transcript import Transcript
from aspin.voice import IdleListen, VoiceError


def _tx(raw: str) -> Transcript:
    return Transcript(raw=raw, cleaned=cleanup_transcript(raw))


def _sync_config(**kwargs) -> Config:
    """ListenWakeTests exercise the sync record→STT→act path."""
    return Config(always_listen=False, presentation_mode=False, **kwargs)


class ListenWakeTests(unittest.TestCase):
    def setUp(self) -> None:
        from aspin.__main__ import _disengage
        from aspin.session import reset_session
        from aspin.stt_queue import drain

        drain()
        _disengage()
        reset_session()

    def test_wake_mode_shows_stt_fail_hint(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch(
                "aspin.__main__.transcribe_wav",
                side_effect=VoiceError("Hindi ko na-catch. Ulitin mo."),
            ),
            patch("aspin.__main__.speak") as speak,
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.stt_fail"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.cleanup_utterance_wav"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        speak.assert_not_called()
        run_once.assert_not_called()
        emit.assert_any_call(
            "will_do",
            text="Narinig ko lang ingay — sabihin: CAST open Spotify",
            sticky=True,
        )

    def test_wake_mode_stt_fail_does_not_pin_error(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch(
                "aspin.__main__.transcribe_wav",
                side_effect=VoiceError("Hindi ko na-catch. Ulitin mo."),
            ),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.stt_fail") as stt_fail,
            patch("aspin.__main__.log"),
            patch("aspin.__main__.cleanup_utterance_wav"),
        ):
            listen_once(require_wake=True)
        stt_fail.assert_called_once_with(partial="", pin_error=False)

    def test_talk_mode_speaks_on_voice_error(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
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
            patch("aspin.__main__.load_config", return_value=_sync_config()),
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
        will = [
            c.kwargs["text"]
            for c in emit.call_args_list
            if c.args and c.args[0] == "will_do" and c.kwargs.get("text")
        ]
        self.assertTrue(will)
        self.assertIn("spotify", will[-1].lower())
        self.assertIn("hindi utos", will[-1])

    def test_wake_mode_acts_on_raw_wake_word(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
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

    def test_wake_mode_rejects_clear_verb_without_wake(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("open notepad")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.cleanup_utterance_wav"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_not_called()

    def test_wake_mode_rejects_ambient_spotify_play(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("play back in black")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.cleanup_utterance_wav"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_not_called()

    def test_wake_mode_answers_question_even_if_cast_dropped(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("ano ang RAM")),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.cleanup_utterance_wav"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.args[0].lower(), "ano ang ram")

    def test_type_after_open_acts_even_if_listen_started_before_session(self) -> None:
        """Race: follow_up=False at capture, but notepad already remembered from open plan."""
        from aspin.__main__ import _act_on_transcript
        from aspin.session import get_session, reset_session

        reset_session()
        get_session().remember_app("notepad")
        # Not engaged yet — typing_target alone must still allow type.
        with (
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.load_config", return_value=_sync_config()),
        ):
            code = _act_on_transcript(
                _tx("type hello world"),
                dry_run=False,
                require_wake=True,
                follow_up=False,
            )
        self.assertEqual(code, 0)
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.args[0].lower(), "type hello world")

    def test_wake_mode_idle_shows_listening_hint(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", side_effect=IdleListen("idle", max_rms=0.0008)),
            patch("aspin.__main__.speak") as speak,
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.refresh_listening_hint"),
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        speak.assert_not_called()
        run_once.assert_not_called()
        emit.assert_any_call("heard", text="Narinig ko lang ingay — sabihin: CAST open Spotify", raw="")
        emit.assert_any_call(
            "will_do",
            text="Narinig ko lang ingay — sabihin: CAST open Spotify",
            sticky=True,
        )

    def test_silent_mic_points_at_mic_button(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", side_effect=IdleListen("idle", max_rms=0.0)),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once"),
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.log"),
        ):
            self.assertEqual(listen_once(require_wake=True), 0)
        heard = [
            c.kwargs.get("text", "")
            for c in emit.call_args_list
            if c.args and c.args[0] == "heard"
        ]
        self.assertTrue(any("Walang audio mula sa mic" in text for text in heard))

    def test_cancelled_listen_keeps_engine_alive(self) -> None:
        from aspin.__main__ import listen_once
        from aspin.voice import cancel_listen, reset_listen_cancel

        cancel_listen()
        try:
            code = listen_once(require_wake=True)
        finally:
            reset_listen_cancel()
        self.assertEqual(code, 0)

    def test_wake_mode_passes_wake_to_recorder(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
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
            patch("aspin.__main__.load_config", return_value=_sync_config()),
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
            patch("aspin.__main__.load_config", return_value=_sync_config()),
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

    def test_wake_only_chains_follow_up_and_opens_app(self) -> None:
        from aspin.__main__ import listen_once

        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch(
                "aspin.__main__.record_utterance",
                side_effect=["wake.wav", "follow.wav"],
            ) as record,
            patch("aspin.__main__.get_pending", return_value=None),
            patch(
                "aspin.__main__.transcribe_wav",
                side_effect=[_tx("CAST"), _tx("open spotify")],
            ),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.cleanup_utterance_wav"),
            patch("aspin.__main__.stt_fail"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        self.assertEqual(record.call_count, 2)
        self.assertTrue(record.call_args_list[1].kwargs.get("follow_up"))
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.args[0].lower(), "open spotify")

    def test_wake_only_follow_up_opens_bare_app(self) -> None:
        from aspin.__main__ import listen_once
        from aspin.session import reset_session

        reset_session()
        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch(
                "aspin.__main__.record_utterance",
                side_effect=["wake.wav", "follow.wav"],
            ),
            patch("aspin.__main__.get_pending", return_value=None),
            patch(
                "aspin.__main__.transcribe_wav",
                side_effect=[_tx("CAST"), _tx("notepad")],
            ),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.cleanup_utterance_wav"),
            patch("aspin.__main__.stt_fail"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_called_once()
        self.assertEqual(run_once.call_args.args[0].lower(), "notepad")

    def test_follow_up_ignores_ambient_speech(self) -> None:
        from aspin.__main__ import _engage, listen_once

        _engage()
        with (
            patch("aspin.__main__.load_config", return_value=_sync_config()),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.record_utterance", return_value="x.wav"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch(
                "aspin.__main__.transcribe_wav",
                return_value=_tx("random ambient chatter about lunch"),
            ),
            patch("aspin.__main__.speak"),
            patch("aspin.__main__.run_once", return_value=0) as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
        ):
            code = listen_once(require_wake=True)
        self.assertEqual(code, 0)
        run_once.assert_not_called()

    def test_tama_na_stops(self) -> None:
        from aspin.__main__ import _act_on_transcript

        with (
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__._handle_stop", return_value=120) as stop,
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.log"),
            patch("aspin.__main__.agent_log"),
        ):
            code = _act_on_transcript(
                _tx("CAST tama na"),
                dry_run=False,
                require_wake=True,
                follow_up=False,
            )
        self.assertEqual(code, 120)
        stop.assert_called_once()
        run_once.assert_not_called()

    def test_busy_stop_preempts_queue(self) -> None:
        from aspin.__main__ import _process_stt_job
        from aspin.config import Config
        from aspin.stt_queue import SttJob
        from pathlib import Path

        job = SttJob(
            config=Config(),
            wav_path=Path("x.wav"),
            require_wake=True,
            follow_up=False,
            dry_run=False,
        )
        with (
            patch("aspin.__main__.listen_cancelled", return_value=False),
            patch("aspin.__main__.is_stopped", return_value=False),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("CAST stop")),
            patch("aspin.__main__.is_busy", return_value=True),
            patch("aspin.__main__._engine_stop") as engine_stop,
            patch("aspin.__main__.cleanup_utterance_wav"),
            patch("aspin.__main__.emit") as emit,
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.agent_log"),
        ):
            _process_stt_job(job)
        engine_stop.assert_called_once()
        emit.assert_any_call("stop_listen", code=120)

    def test_busy_queues_next_command(self) -> None:
        from aspin.__main__ import _process_stt_job
        from aspin.config import Config
        from aspin.stt_queue import SttJob
        from pathlib import Path

        job = SttJob(
            config=Config(always_listen=True),
            wav_path=Path("x.wav"),
            require_wake=True,
            follow_up=True,
            dry_run=False,
        )
        with (
            patch("aspin.__main__.listen_cancelled", return_value=False),
            patch("aspin.__main__.is_stopped", return_value=False),
            patch("aspin.__main__.transcribe_wav", return_value=_tx("open notepad")),
            patch("aspin.__main__.is_busy", return_value=True),
            patch("aspin.__main__._act_on_transcript", return_value=0) as act,
            patch("aspin.__main__.cleanup_utterance_wav"),
            patch("aspin.__main__.emit"),
            patch("aspin.__main__.set_status"),
            patch("aspin.__main__.agent_log"),
            patch("aspin.__main__.busy") as busy_emit,
        ):
            _process_stt_job(job)
        act.assert_called_once()
        busy_emit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
