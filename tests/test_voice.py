from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from aspin.config import Config
from aspin.voice import MicSession, default_input_key, min_speech_blocks


class MicDeviceTests(unittest.TestCase):
    def test_default_input_key_reads_sounddevice(self) -> None:
        fake = MagicMock()
        fake.query_devices.return_value = {"name": "Headset Mic", "index": 3}
        fake.default.device = [3, 4]
        with patch.dict("sys.modules", {"sounddevice": fake}):
            self.assertEqual(default_input_key(), (3, "Headset Mic"))

    def test_ensure_recalibrates_when_mic_changes(self) -> None:
        session = MicSession()
        session._device_key = (0, "Headset")
        session._threshold = 0.05
        session._sample_rate = 16000
        session._blocksize = 3200
        session._last_host_refresh = time.monotonic()
        old_stream = MagicMock()
        session._stream = old_stream
        noise = np.full((7200, 1), 0.002, dtype=np.float32)
        new_stream = MagicMock()

        with (
            patch("aspin.voice.default_input_key", return_value=(1, "Microphone Array")),
            patch("aspin.voice.refresh_audio_host"),
            patch("aspin.voice.log"),
            patch("sounddevice.rec", return_value=noise) as rec,
            patch("sounddevice.wait"),
            patch("sounddevice.InputStream", return_value=new_stream) as InputStream,
            patch("sounddevice.query_devices", return_value={"name": "Microphone Array", "hostapi": 0}),
            patch("sounddevice.query_hostapis", return_value={"name": "MME"}),
        ):
            session._ensure(Config())

        old_stream.close.assert_called()
        rec.assert_called()
        InputStream.assert_called()
        new_stream.start.assert_called()
        self.assertEqual(session._device_key, (1, "Microphone Array"))
        self.assertIsNotNone(session._threshold)
        self.assertNotEqual(session._threshold, 0.05)

    def test_ensure_keeps_calibration_for_same_mic(self) -> None:
        session = MicSession()
        session._device_key = (0, "Headset")
        session._threshold = 0.05
        session._sample_rate = 16000
        session._blocksize = 3200
        session._last_host_refresh = time.monotonic()
        session._stream = MagicMock()

        with (
            patch("aspin.voice.default_input_key", return_value=(0, "Headset")),
            patch("aspin.voice.refresh_audio_host") as refresh,
            patch("sounddevice.rec") as rec,
            patch("sounddevice.InputStream") as InputStream,
        ):
            session._ensure(Config())

        refresh.assert_not_called()
        rec.assert_not_called()
        InputStream.assert_not_called()
        self.assertEqual(session._threshold, 0.05)


class MinSpeechTests(unittest.TestCase):
    def test_wake_mode_needs_one_block(self) -> None:
        self.assertEqual(min_speech_blocks(wake=True, follow_up=False), 1)
        self.assertEqual(min_speech_blocks(wake=False, follow_up=True), 2)

    def test_direct_mode_needs_two_blocks(self) -> None:
        self.assertEqual(min_speech_blocks(wake=False, follow_up=False), 2)


class WhisperRuntimeTests(unittest.TestCase):
    def test_auto_skips_cuda_when_cublas_missing(self) -> None:
        from aspin.voice import _reset_whisper_cache, _resolve_whisper_runtime

        _reset_whisper_cache()
        with (
            patch("aspin.voice._cuda_usable", return_value=False),
            patch("aspin.voice.log"),
        ):
            device, compute = _resolve_whisper_runtime(Config(whisper_device="auto"))
        self.assertEqual(device, "cpu")
        self.assertEqual(compute, "int8")

    def test_auto_uses_cuda_when_usable(self) -> None:
        from aspin.voice import _reset_whisper_cache, _resolve_whisper_runtime

        _reset_whisper_cache()
        with patch("aspin.voice._cuda_usable", return_value=True):
            device, compute = _resolve_whisper_runtime(Config(whisper_device="auto"))
        self.assertEqual(device, "cuda")
        self.assertEqual(compute, "float16")

    def test_cuda_bin_dirs_finds_cublas_wheel(self) -> None:
        import importlib.util

        from aspin.voice import _cuda_bin_dirs

        if importlib.util.find_spec("nvidia.cublas") is None:
            self.skipTest("nvidia-cublas-cu12 not installed")
        dirs = _cuda_bin_dirs()
        self.assertTrue(any("cublas" in str(path).lower() for path in dirs))

    def test_transcribe_kwargs_prefer_accuracy(self) -> None:
        from aspin.voice import _transcribe_kwargs

        kwargs = _transcribe_kwargs(Config(whisper_beam_size=2))
        self.assertEqual(kwargs["beam_size"], 2)
        self.assertEqual(kwargs["temperature"], 0.0)
        self.assertTrue(kwargs["vad_filter"])
        self.assertIn("Spotify", kwargs["hotwords"])
        from aspin.config import _apply_presentation_mode

        config = _apply_presentation_mode(Config(presentation_mode=True))
        self.assertEqual(config.mic_block_seconds, 0.12)


if __name__ == "__main__":
    unittest.main()
