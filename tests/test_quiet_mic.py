from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from aspin.config import Config, load_config, mic_policy
from aspin.normalize import follow_up_confidence_ok
from aspin.transcript import Transcript
from aspin.voice import (
    VoiceError,
    _boost_pcm,
    _transcribe_kwargs,
    active_mic_label,
    resolve_input_device,
    transcribe_wav,
)


class QuietMicConfigTests(unittest.TestCase):
    def test_quiet_mic_mode_raises_beam_size(self) -> None:
        config = Config(quiet_mic_mode=True, whisper_beam_size=1)
        from aspin.config import _apply_quiet_mic_mode

        tuned = _apply_quiet_mic_mode(config)
        self.assertEqual(tuned.whisper_beam_size, 1)

    def test_quiet_mic_accuracy_mode_bumps_beam(self) -> None:
        config = Config(quiet_mic_mode=True, whisper_beam_size=1, action_fast_mode=False)
        from aspin.config import _apply_quiet_mic_mode

        tuned = _apply_quiet_mic_mode(config)
        self.assertEqual(tuned.whisper_beam_size, 2)

    def test_mic_policy_quiet_values(self) -> None:
        policy = mic_policy(
            Config(quiet_mic_mode=True, mic_cooldown_seconds=0.35, mic_recalibrate_seconds=12.0)
        )
        self.assertTrue(policy.quiet)
        self.assertEqual(policy.calibrate_multiplier, 1.38)
        self.assertEqual(policy.boost_peak, 0.55)
        self.assertEqual(policy.boost_max_gain, 12.0)
        self.assertEqual(policy.vad_threshold, 0.30)
        self.assertEqual(policy.no_speech_threshold, 0.50)
        self.assertFalse(policy.recalibrate_each_capture)
        self.assertEqual(policy.recalibrate_interval_seconds, 12.0)
        self.assertEqual(policy.follow_up_min_logprob, -1.20)

    def test_mic_policy_legacy_every_capture(self) -> None:
        policy = mic_policy(Config(quiet_mic_mode=True, mic_recalibrate_seconds=0.0))
        self.assertTrue(policy.recalibrate_each_capture)

    def test_mic_policy_default_values(self) -> None:
        policy = mic_policy(Config(quiet_mic_mode=False))
        self.assertFalse(policy.quiet)
        self.assertEqual(policy.calibrate_multiplier, 2.15)
        self.assertFalse(policy.recalibrate_each_capture)


class QuietMicVoiceTests(unittest.TestCase):
    def test_boost_pcm_skips_already_loud_audio(self) -> None:
        quiet = Config(quiet_mic_mode=True)
        audio = np.full(1600, 0.20, dtype=np.float32)
        boosted = _boost_pcm(audio, quiet)
        np.testing.assert_allclose(np.max(np.abs(boosted)), 0.20, rtol=1e-5)

    def test_boost_pcm_quiet_respects_max_gain_cap(self) -> None:
        quiet = Config(quiet_mic_mode=True)
        normal = Config(quiet_mic_mode=False)
        audio = np.full(1600, 0.02, dtype=np.float32)
        boosted_quiet = _boost_pcm(audio, quiet)
        boosted_normal = _boost_pcm(audio, normal)
        # Quiet mode allows up to 12x so laptop-array whispers reach Whisper.
        np.testing.assert_allclose(np.max(np.abs(boosted_quiet)), 0.24, rtol=1e-5)
        np.testing.assert_allclose(np.max(np.abs(boosted_normal)), 0.13, rtol=1e-5)

    def test_calibrate_quiet_uses_lower_multiplier(self) -> None:
        from aspin.voice import MicSession

        session = MicSession()
        session._device_key = (0, "Microphone Array (Intel Smart Sound)")
        noise = np.full((8800, 1), 0.01, dtype=np.float32)
        with (
            patch("sounddevice.rec", return_value=noise),
            patch("sounddevice.wait"),
            patch("aspin.voice.log"),
        ):
            session._calibrate(Config(quiet_mic_mode=True), 0)
            quiet_threshold = session._threshold
            session._threshold = None
            session._calibrate(Config(quiet_mic_mode=False), 0)
            normal_threshold = session._threshold
        self.assertIsNotNone(quiet_threshold)
        self.assertIsNotNone(normal_threshold)
        self.assertLess(quiet_threshold, normal_threshold)

    def test_calibrate_usb_ignores_quiet_mic_caps(self) -> None:
        """quiet_mic_mode yaml must not put USB under 0.00075 — ambient becomes fake speech."""
        from aspin.voice import MicSession

        session = MicSession()
        session._device_key = (1, "Microphone (AB13X USB Audio)")
        noise = np.full((8800, 1), 0.002, dtype=np.float32)
        with (
            patch("sounddevice.rec", return_value=noise),
            patch("sounddevice.wait"),
            patch("aspin.voice.log"),
        ):
            session._calibrate(Config(quiet_mic_mode=True), 1)
        self.assertIsNotNone(session._threshold)
        self.assertGreaterEqual(session._threshold, 0.0045)

    def test_use_quiet_mic_tuning_skips_usb(self) -> None:
        from aspin.voice import _use_quiet_mic_tuning

        cfg = Config(quiet_mic_mode=True)
        self.assertTrue(_use_quiet_mic_tuning(cfg, "Microphone Array (Intel)"))
        self.assertFalse(_use_quiet_mic_tuning(cfg, "Microphone (AB13X USB Audio)"))
        self.assertFalse(_use_quiet_mic_tuning(Config(quiet_mic_mode=False), "Intel"))

    def test_transcribe_kwargs_disables_internal_vad(self) -> None:
        kwargs = _transcribe_kwargs(Config(quiet_mic_mode=True))
        self.assertFalse(kwargs["vad_filter"])
        self.assertNotIn("vad_parameters", kwargs)
        self.assertEqual(kwargs["no_speech_threshold"], 0.50)

    def test_transcribe_accepts_borderline_quiet_mic(self) -> None:
        config = Config(quiet_mic_mode=True)
        wav = Path("fake.wav")
        with (
            patch("aspin.voice._transcribe_faster_whisper", return_value=("open spotify please", -0.8, 0.55)),
            patch("aspin.voice.is_likely_garbage", return_value=True),
            patch("aspin.voice.log"),
        ):
            result = transcribe_wav(config, wav)
        self.assertIsInstance(result, Transcript)
        self.assertIn("spotify", result.cleaned)

    def test_transcribe_accepts_clear_command_when_garbage_flagged(self) -> None:
        config = Config(quiet_mic_mode=True)
        wav = Path("fake.wav")
        with (
            patch("aspin.voice._transcribe_faster_whisper", return_value=("cast open spotify", -1.2, 0.8)),
            patch("aspin.voice.is_likely_garbage", return_value=True),
            patch("aspin.voice.log"),
        ):
            result = transcribe_wav(config, wav)
        self.assertIn("spotify", result.cleaned)

    def test_transcribe_wake_only_passes_without_error(self) -> None:
        config = Config(quiet_mic_mode=True)
        wav = Path("fake.wav")
        with (
            patch("aspin.voice._transcribe_faster_whisper", return_value=("CAST", -0.3, 0.2)),
            patch("aspin.voice.log"),
        ):
            result = transcribe_wav(config, wav)
        self.assertEqual(result.raw, "CAST")
        self.assertEqual(result.cleaned, "")

    def test_gather_wake_keeps_recording_through_pause(self) -> None:
        from aspin.voice import MicSession

        session = MicSession()
        session._threshold = 0.04
        session._blocksize = 320
        session._block_seconds = 0.08
        session._device_key = (2, "test mic")
        session._use_rec = True

        high = np.full((320, 1), 0.08, dtype=np.float32)
        low = np.full((320, 1), 0.001, dtype=np.float32)
        # Brief mid-phrase dip (2 blocks < 0.28s silence) must not end the utterance.
        pattern = [low] * 5 + [high] * 4 + [low] * 2 + [high] * 12 + [low] * 30
        block_iter = iter(pattern)

        def fake_read(_device: int) -> np.ndarray:
            try:
                return next(block_iter)
            except StopIteration:
                return low

        config = Config(
            wake_silence_seconds=0.28,
            wake_idle_seconds=6.0,
            mic_block_seconds=0.08,
            max_record_seconds=20.0,
        )
        with (
            patch.object(session, "_read_block", side_effect=fake_read),
            patch("aspin.dbg.session_debug"),
        ):
            _frames, heard, speech_blocks, _max_rms = session._gather(
                config, wake=True, follow_up=False
            )
        self.assertTrue(heard)
        self.assertGreaterEqual(speech_blocks, 11)

    def test_gather_wake_only_stops_after_grace_not_max_blocks(self) -> None:
        from aspin.voice import MicSession

        session = MicSession()
        session._threshold = 0.04
        session._blocksize = 320
        session._block_seconds = 0.08
        session._device_key = (2, "test mic")
        session._use_rec = True

        high = np.full((320, 1), 0.08, dtype=np.float32)
        low = np.full((320, 1), 0.001, dtype=np.float32)
        pattern = [low] * 3 + [high] * 5 + [low] * 200

        block_iter = iter(pattern)

        def fake_read(_device: int) -> np.ndarray:
            try:
                return next(block_iter)
            except StopIteration:
                return low

        config = Config(
            wake_silence_seconds=0.28,
            wake_idle_seconds=6.0,
            mic_block_seconds=0.08,
            max_record_seconds=20.0,
        )
        with (
            patch.object(session, "_read_block", side_effect=fake_read),
            patch("aspin.dbg.session_debug"),
        ):
            frames, heard, speech_blocks, _max_rms = session._gather(
                config, wake=True, follow_up=False
            )
        self.assertTrue(heard)
        self.assertLess(speech_blocks, 11)
        self.assertLess(len(frames), 30)

    def test_gather_waits_for_speech_on_quiet_live_floor(self) -> None:
        from aspin.voice import MicSession

        session = MicSession()
        session._threshold = 0.00075
        session._blocksize = 320
        session._block_seconds = 0.08
        session._device_key = (2, "intel array")
        session._use_rec = True

        floor = np.full((320, 1), 0.0008, dtype=np.float32)
        speech = np.full((320, 1), 0.04, dtype=np.float32)
        # 3 rec-prime discards, then 12 quiet blocks (old dead-mic abort was 8), then speech.
        pattern = [floor] * 15 + [speech] * 10 + [floor] * 20
        block_iter = iter(pattern)

        def fake_read(_device: int) -> np.ndarray:
            try:
                return next(block_iter)
            except StopIteration:
                return floor

        config = Config(
            wake_silence_seconds=0.55,
            wake_idle_seconds=6.0,
            mic_block_seconds=0.08,
            max_record_seconds=20.0,
        )
        with (
            patch.object(session, "_read_block", side_effect=fake_read),
            patch("aspin.dbg.session_debug"),
        ):
            _frames, heard, speech_blocks, max_rms = session._gather(
                config, wake=True, follow_up=False
            )
        self.assertTrue(heard)
        self.assertGreaterEqual(speech_blocks, 5)
        self.assertGreater(max_rms, 0.01)

    def test_transcribe_skips_beam_retry_for_clear_command(self) -> None:
        """Clear CAST open … must not pay a second Whisper pass."""
        config = Config(quiet_mic_mode=True, whisper_beam_size=1)
        wav = Path("fake.wav")
        with (
            patch(
                "aspin.voice._transcribe_faster_whisper",
                return_value=("CAST open Spotify", -0.9, 0.79),
            ),
            patch(
                "aspin.voice._transcribe_faster_whisper_retry",
                return_value=("CAST open Spotify", -0.5, 0.75),
            ) as beam_retry,
            patch("aspin.voice.log"),
        ):
            result = transcribe_wav(config, wav)
        beam_retry.assert_not_called()
        self.assertIn("spotify", result.cleaned.lower())

    def test_transcribe_beam_retry_for_weak_non_command(self) -> None:
        config = Config(quiet_mic_mode=True, whisper_beam_size=1, action_fast_mode=False)
        wav = Path("fake.wav")
        with (
            patch(
                "aspin.voice._transcribe_faster_whisper",
                return_value=("mmm hmm yeah", -0.9, 0.4),
            ),
            patch(
                "aspin.voice._transcribe_faster_whisper_retry",
                return_value=("mmm hmm yeah", -0.5, 0.35),
            ) as beam_retry,
            patch("aspin.voice.is_likely_garbage", return_value=False),
            patch("aspin.voice.log"),
        ):
            result = transcribe_wav(config, wav)
        beam_retry.assert_called_once()
        self.assertIn("yeah", result.cleaned)

    def test_gather_ends_fast_after_user_stops(self) -> None:
        """After speech, ~0.28s silence must end — no 0.75s min-wake pad."""
        from aspin.voice import MicSession

        session = MicSession()
        session._threshold = 0.04
        session._blocksize = 320
        session._block_seconds = 0.08
        session._device_key = (2, "test mic")
        session._use_rec = True

        high = np.full((320, 1), 0.08, dtype=np.float32)
        low = np.full((320, 1), 0.001, dtype=np.float32)
        # Enough speech after 3 rec-prime discards; silence ends in ~0.28s.
        pattern = [low] * 2 + [high] * 9 + [low] * 40
        block_iter = iter(pattern)

        def fake_read(_device: int) -> np.ndarray:
            try:
                return next(block_iter)
            except StopIteration:
                return low

        config = Config(
            wake_silence_seconds=0.28,
            wake_idle_seconds=6.0,
            mic_block_seconds=0.08,
            max_record_seconds=20.0,
        )
        with (
            patch.object(session, "_read_block", side_effect=fake_read),
            patch("aspin.dbg.session_debug"),
        ):
            frames, heard, speech_blocks, _max_rms = session._gather(
                config, wake=True, follow_up=False
            )
        self.assertTrue(heard)
        self.assertGreaterEqual(speech_blocks, 5)
        # After stop: ~4 silence blocks — not the old grace pad.
        self.assertLessEqual(len(frames), 20)

    def test_usb_mic_ends_despite_ambient_floor(self) -> None:
        """USB noise floor used to keep resetting silence — looked like 3s+ thinking."""
        from aspin.voice import MicSession

        session = MicSession()
        session._threshold = 0.00075
        session._blocksize = 320
        session._block_seconds = 0.08
        session._device_key = (1, "Microphone (AB13X USB Audio)")
        session._use_rec = True

        speech = np.full((320, 1), 0.05, dtype=np.float32)
        # Above old speech_off (0.00024) but below new plug-in / peak-relative off.
        ambient = np.full((320, 1), 0.002, dtype=np.float32)
        pattern = [ambient] * 2 + [speech] * 8 + [ambient] * 40
        block_iter = iter(pattern)

        def fake_read(_device: int) -> np.ndarray:
            try:
                return next(block_iter)
            except StopIteration:
                return ambient

        config = Config(
            wake_silence_seconds=0.28,
            wake_idle_seconds=6.0,
            mic_block_seconds=0.08,
            max_record_seconds=20.0,
        )
        with (
            patch.object(session, "_read_block", side_effect=fake_read),
            patch("aspin.dbg.session_debug"),
        ):
            frames, heard, speech_blocks, max_rms = session._gather(
                config, wake=True, follow_up=False
            )
        self.assertTrue(heard)
        self.assertGreater(max_rms, 0.04)
        self.assertLess(len(frames), 30)
        self.assertLess(len(frames) * 0.08, 3.0)
        self.assertGreaterEqual(session._threshold, 0.008)

    def test_quiet_array_hears_soft_speech(self) -> None:
        """Built-in array: speech below hard threshold still counts via soft_voice."""
        from aspin.voice import MicSession

        session = MicSession()
        session._threshold = 0.00075
        session._blocksize = 320
        session._block_seconds = 0.08
        session._device_key = (6, "Microphone Array (Intel Smart Sound Technology)")
        session._use_rec = True

        soft = np.full((320, 1), 0.00028, dtype=np.float32)
        low = np.full((320, 1), 0.00005, dtype=np.float32)
        pattern = [low] * 3 + [soft] * 8 + [low] * 40
        block_iter = iter(pattern)

        def fake_read(_device: int) -> np.ndarray:
            try:
                return next(block_iter)
            except StopIteration:
                return low

        config = Config(
            quiet_mic_mode=True,
            wake_silence_seconds=0.28,
            wake_idle_seconds=6.0,
            mic_block_seconds=0.08,
            max_record_seconds=20.0,
        )
        with (
            patch.object(session, "_read_block", side_effect=fake_read),
            patch("aspin.dbg.session_debug"),
        ):
            frames, heard, speech_blocks, max_rms = session._gather(
                config, wake=True, follow_up=False
            )
        self.assertTrue(heard)
        self.assertGreaterEqual(speech_blocks, 4)
        self.assertLess(len(frames), 30)

    def test_gather_wake_honors_024_silence(self) -> None:
        from aspin.voice import MicSession

        session = MicSession()
        session._threshold = 0.04
        session._blocksize = 320
        session._block_seconds = 0.08
        session._device_key = (2, "test mic")
        session._use_rec = True

        high = np.full((320, 1), 0.08, dtype=np.float32)
        low = np.full((320, 1), 0.001, dtype=np.float32)
        # 3 idle + 6 speech + plenty of silence; with 0.28s / 0.08 = 3 silence blocks.
        pattern = [low] * 3 + [high] * 6 + [low] * 40
        block_iter = iter(pattern)

        def fake_read(_device: int) -> np.ndarray:
            try:
                return next(block_iter)
            except StopIteration:
                return low

        config = Config(
            wake_silence_seconds=0.28,
            wake_idle_seconds=6.0,
            mic_block_seconds=0.08,
            max_record_seconds=20.0,
        )
        with (
            patch.object(session, "_read_block", side_effect=fake_read),
            patch("aspin.dbg.session_debug"),
        ):
            frames, heard, speech_blocks, _max_rms = session._gather(
                config, wake=True, follow_up=False
            )
        self.assertTrue(heard)
        self.assertLess(speech_blocks, 11)
        self.assertLessEqual(len(frames), 18)

    def test_transcribe_accepts_mild_borderline_else_branch(self) -> None:
        config = Config(quiet_mic_mode=True)
        wav = Path("fake.wav")
        with (
            patch(
                "aspin.voice._transcribe_faster_whisper",
                return_value=("ambient chatter noise", -1.0, 0.65),
            ),
            patch("aspin.voice.is_likely_garbage", return_value=True),
            patch("aspin.voice.log"),
        ):
            result = transcribe_wav(config, wav)
        self.assertIsInstance(result, Transcript)
        self.assertIn("ambient", result.cleaned)

    def test_transcribe_retries_on_empty_first_pass(self) -> None:
        config = Config(quiet_mic_mode=True, action_fast_mode=False)
        wav = Path("fake.wav")
        with (
            patch(
                "aspin.voice._transcribe_faster_whisper",
                return_value=("", 0.0, 0.5),
            ),
            patch(
                "aspin.voice._transcribe_faster_whisper_empty_retry",
                return_value=("cast open spotify", -0.4, 0.3),
            ) as empty_retry,
            patch("aspin.voice.log"),
        ):
            result = transcribe_wav(config, wav)
        empty_retry.assert_called_once()
        self.assertIn("spotify", result.cleaned)

    def test_transcribe_skips_empty_retry_on_true_silence(self) -> None:
        config = Config(quiet_mic_mode=True, action_fast_mode=True)
        wav = Path("fake.wav")
        with (
            patch(
                "aspin.voice._transcribe_faster_whisper",
                return_value=("", 0.0, 0.96),
            ),
            patch(
                "aspin.voice._transcribe_faster_whisper_empty_retry",
                return_value=("cast open spotify", -0.4, 0.3),
            ) as empty_retry,
            patch("aspin.voice.log"),
        ):
            with self.assertRaises(VoiceError):
                transcribe_wav(config, wav)
        empty_retry.assert_not_called()

    def test_transcribe_still_rejects_bad_quiet_mic(self) -> None:
        config = Config(quiet_mic_mode=True)
        wav = Path("fake.wav")
        with (
            patch("aspin.voice._transcribe_faster_whisper", return_value=("um ah", -1.4, 0.9)),
            patch("aspin.voice.is_likely_garbage", return_value=True),
        ):
            with self.assertRaises(VoiceError):
                transcribe_wav(config, wav)

    def test_capture_recalibrates_when_stale(self) -> None:
        from aspin.voice import MicSession

        session = MicSession()
        session._stream = MagicMock()
        session._blocksize = 320
        session._block_seconds = 0.15
        session._threshold = 0.04
        session._last_calibrate_at = 0.0
        frames = [np.full((320, 1), 0.05, dtype=np.float32) for _ in range(6)]
        session._stream.read.side_effect = frames
        noise = np.full((8800, 1), 0.002, dtype=np.float32)

        with (
            patch.object(session, "_ensure"),
            patch.object(session, "_wait_mic_cooldown"),
            patch.object(session, "_flush_after_tts"),
            patch.object(session, "_gather", return_value=(frames, True, 3, 0.05)),
            patch("sounddevice.rec", return_value=noise) as rec,
            patch("sounddevice.wait"),
            patch("aspin.voice.resolve_input_device", return_value=(2, "Microphone Array")),
            patch("aspin.voice.log"),
            patch("wave.open"),
            patch("aspin.voice.touch_artifact"),
        ):
            session.capture(Config(quiet_mic_mode=True, mic_recalibrate_seconds=12.0), wake=True)
        rec.assert_called()

    def test_capture_skips_recalibrate_within_interval(self) -> None:
        from aspin.voice import MicSession
        import time

        session = MicSession()
        session._stream = MagicMock()
        session._blocksize = 320
        session._block_seconds = 0.15
        session._threshold = 0.04
        session._last_calibrate_at = time.monotonic()
        session._calibrate_device = 2
        frames = [np.full((320, 1), 0.05, dtype=np.float32) for _ in range(6)]

        with (
            patch.object(session, "_ensure"),
            patch.object(session, "_wait_mic_cooldown"),
            patch.object(session, "_flush_after_tts"),
            patch.object(session, "_gather", return_value=(frames, True, 3, 0.05)),
            patch.object(session, "_calibrate") as calibrate,
            patch("aspin.voice.resolve_input_device", return_value=(2, "Microphone Array")),
            patch("aspin.voice.log"),
            patch("wave.open"),
            patch("aspin.voice.touch_artifact"),
        ):
            session.capture(Config(quiet_mic_mode=True, mic_recalibrate_seconds=12.0), wake=True)
        calibrate.assert_not_called()

    def test_active_mic_label(self) -> None:
        with patch("aspin.voice.resolve_input_device", return_value=(2, "Microphone Array")):
            self.assertEqual(active_mic_label(Config()), "Microphone Array (2)")


class FollowUpConfidenceTests(unittest.TestCase):
    def test_quiet_mic_allows_lower_logprob(self) -> None:
        self.assertFalse(follow_up_confidence_ok(-1.0))
        self.assertTrue(follow_up_confidence_ok(-1.0, min_logprob=-1.05))


class ListMicsCliTests(unittest.TestCase):
    def test_list_mics_prints_devices(self) -> None:
        from aspin.__main__ import main

        devices = [{"index": -1, "name": "System default"}, {"index": 2, "name": "Microphone Array"}]
        buffer = io.StringIO()
        with (
            patch("aspin.voice.list_input_devices", return_value=devices),
            patch("aspin.voice.default_input_key", return_value=(2, "Microphone Array")),
            patch("aspin.voice.bootstrap_input_device", return_value=(2, "Microphone Array")),
            patch("aspin.voice.active_mic_label", return_value="Microphone Array (2)"),
            patch.object(sys, "argv", ["aspin", "--list-mics"]),
        ):
            with patch("sys.stdout", buffer):
                code = main(["--list-mics"])
        self.assertEqual(code, 0)
        out = buffer.getvalue()
        self.assertIn("2: Microphone Array", out)
        self.assertIn("-1: System default", out)
        self.assertIn("CAST will capture from:", out)
        self.assertIn("earphone/headset", out)


    def test_resolve_prefers_microphone_array_when_quiet_mic(self) -> None:
        from aspin.voice import reset_input_device_state, resolve_input_device

        reset_input_device_state()
        devices = [
            {"index": -1, "name": "System default"},
            {"index": 1, "name": "Headset Microphone"},
            {"index": 2, "name": "Microphone Array (Realtek)"},
        ]
        with (
            patch("sys.platform", "linux"),
            patch("aspin.voice.list_input_devices", return_value=devices),
        ):
            index, name = resolve_input_device(Config(quiet_mic_mode=True, mic_device=-1))
        self.assertEqual(index, 2)
        self.assertIn("Microphone Array", name)


class BilingualErrorTests(unittest.TestCase):
    def test_emit_bilingual_error_uses_reply_lang(self) -> None:
        from aspin.bus import emit_bilingual_error

        with (
            patch("aspin.loop.reply_lang", return_value="tl"),
            patch("aspin.bus.emit_error") as emit_error,
        ):
            emit_bilingual_error("English fail", "Tagalog fail", command="notepad")
        emit_error.assert_called_once()
        self.assertEqual(emit_error.call_args.args[0], "Tagalog fail")
        self.assertEqual(emit_error.call_args.kwargs.get("lang"), "tl")


if __name__ == "__main__":
    unittest.main()
