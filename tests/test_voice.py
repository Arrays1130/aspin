from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from aspin.config import Config
from aspin.voice import MicSession, default_input_key, min_speech_blocks, reset_input_device_state


class MicDeviceTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_input_device_state()

    def tearDown(self) -> None:
        reset_input_device_state()

    def test_default_input_key_reads_sounddevice(self) -> None:
        fake = MagicMock()
        fake.query_devices.return_value = {"name": "Headset Mic", "index": 3}
        fake.default.device = [3, 4]
        with patch.dict("sys.modules", {"sounddevice": fake}):
            self.assertEqual(default_input_key(), (3, "Headset Mic"))

    def test_default_input_key_picks_realtek_when_unnamed(self) -> None:
        from aspin.voice import default_input_key, reset_input_device_state

        reset_input_device_state()
        fake = MagicMock()
        fake.query_devices.side_effect = RuntimeError("no default")
        devices = [
            {"index": -1, "name": "System default"},
            {"index": 6, "name": "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"},
            {"index": 23, "name": "Microphone (Realtek HD Audio Mic input)"},
        ]
        with (
            patch.dict("sys.modules", {"sounddevice": fake}),
            patch("aspin.voice.list_input_devices", return_value=devices),
            patch("aspin.voice._probe_input_device", return_value=True),
            patch("aspin.voice._hostapi_bonus", return_value=0),
        ):
            self.assertEqual(default_input_key()[0], 6)

    def test_pick_skips_device_that_cannot_open(self) -> None:
        from aspin.voice import _pick_capture_device, reset_input_device_state

        reset_input_device_state()
        devices = [
            {"index": -1, "name": "System default"},
            {"index": 4, "name": "Microphone (AB13X USB Audio)"},
            {"index": 6, "name": "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"},
        ]

        def probe(device: int, **_kwargs: object) -> bool:
            return device != 4

        with (
            patch("aspin.voice.list_input_devices", return_value=devices),
            patch("aspin.voice._probe_input_device", side_effect=probe),
            patch("aspin.voice._hostapi_bonus", return_value=0),
            patch("aspin.voice.log"),
        ):
            picked = _pick_capture_device()
        self.assertIsNotNone(picked)
        assert picked is not None
        self.assertEqual(picked[0], 6)

    def test_invalid_device_error_detected(self) -> None:
        from aspin.voice import _is_invalid_device_error

        self.assertTrue(
            _is_invalid_device_error(RuntimeError("Error opening InputStream: Invalid device [PaErrorCode -9996]"))
        )
        self.assertFalse(_is_invalid_device_error(RuntimeError("timeout")))

    def test_skips_wasapi_split_array_endpoints(self) -> None:
        from aspin.voice import _capture_device_score, _is_unusable_mic_name

        self.assertTrue(_is_unusable_mic_name("Microphone Array 3 ()"))
        self.assertTrue(_is_unusable_mic_name("Input ()"))
        self.assertFalse(_is_unusable_mic_name("Microphone Array (Intel Smart Sound Technology for Digital Microphones)"))
        self.assertLess(_capture_device_score("Microphone Array 3 ()"), 0)

    def test_pcm_picks_loudest_array_channel(self) -> None:
        from aspin.voice import _pcm_float

        frames = np.zeros((200, 2), dtype=np.float32)
        frames[:, 0] = 0.00001
        frames[:, 1] = 0.2
        mixed = _pcm_float(frames)
        self.assertEqual(mixed.ndim, 1)
        self.assertGreater(float(np.max(np.abs(mixed))), 0.15)

    def test_block_rms_handles_int16_and_inf(self) -> None:
        from aspin.voice import _block_rms

        loud_int = np.full(64, 30000, dtype=np.int16)
        rms = _block_rms(loud_int)
        self.assertTrue(np.isfinite(rms))
        self.assertGreater(rms, 0)
        inf = np.array([np.inf, -np.inf, np.nan, 0.1], dtype=np.float32)
        self.assertTrue(np.isfinite(_block_rms(inf)))

    def test_capture_score_prefers_intel_array_over_analog_jack(self) -> None:
        from aspin.voice import _capture_device_score

        realtek = _capture_device_score("Microphone (Realtek HD Audio Mic input)")
        intel = _capture_device_score("Microphone Array (Intel Smart Sound Technology)")
        mapper = _capture_device_score("Microsoft Sound Mapper - Input")
        mix = _capture_device_score("Stereo Mix (Realtek HD Audio Stereo input)")
        self.assertGreater(intel, realtek)
        self.assertGreater(intel, mapper)
        self.assertLess(mapper, 0)
        self.assertLess(mix, 0)
        usb = _capture_device_score("Microphone (AB13X USB Audio)")
        self.assertGreater(usb, intel)

    def test_picker_hides_aliases_and_dedupes_host_apis(self) -> None:
        from aspin.voice import list_picker_devices

        devices = [
            {"index": -1, "name": "System default"},
            {"index": 0, "name": "Microsoft Sound Mapper - Input"},
            {"index": 1, "name": "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"},
            {"index": 5, "name": "Primary Sound Capture Driver"},
            {"index": 7, "name": "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"},
            {"index": 13, "name": "Microphone Array 1 ()"},
            {"index": 16, "name": "Stereo Mix (Realtek HD Audio Stereo input)"},
            {"index": 19, "name": "PC Speaker (Realtek HD Audio 2nd output)"},
            {"index": 23, "name": "Microphone (Realtek HD Audio Mic input)"},
            {"index": 24, "name": "Input ()"},
        ]
        with (
            patch("aspin.voice.list_input_devices", return_value=devices),
            patch("aspin.voice._hostapi_bonus", return_value=0),
        ):
            picker = list_picker_devices()
        names = [str(row["name"]) for row in picker]
        self.assertEqual(len(picker), 1)
        self.assertIn("Microphone Array", names[0])
        self.assertNotIn("Sound Mapper", " ".join(names))
        self.assertNotIn("Stereo Mix", " ".join(names))

    def test_signal_looks_live_rejects_dead_intel_floor(self) -> None:
        from aspin.voice import _signal_looks_live

        dead = np.zeros(1600, dtype=np.float32)
        floor = np.full(1600, 1.4e-05, dtype=np.float32)
        live = np.full(1600, 0.002, dtype=np.float32)
        self.assertFalse(_signal_looks_live(dead))
        self.assertTrue(_signal_looks_live(floor))
        self.assertTrue(_signal_looks_live(live))

    def test_dead_intel_index_does_not_ban_family(self) -> None:
        from aspin.voice import _is_dead_device, mark_input_device_dead, reset_input_device_state

        reset_input_device_state()
        name = "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"
        mark_input_device_dead(2, name)
        self.assertTrue(_is_dead_device(2, name))
        self.assertFalse(_is_dead_device(6, name))
        reset_input_device_state()

    def test_prefer_builtin_skips_empty_array_endpoint(self) -> None:
        from aspin.voice import _prefer_builtin_array, reset_input_device_state

        reset_input_device_state()
        devices = [
            {"index": -1, "name": "System default"},
            {"index": 15, "name": "Microphone Array 3 ()"},
            {"index": 6, "name": "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"},
        ]
        with patch("aspin.voice.list_input_devices", return_value=devices):
            picked = _prefer_builtin_array()
        self.assertIsNotNone(picked)
        assert picked is not None
        self.assertEqual(picked[0], 6)

    def test_input_rec_kwargs_adds_wasapi_auto_convert(self) -> None:
        from aspin.voice import _input_rec_kwargs

        fake = MagicMock()
        fake.query_devices.return_value = {"hostapi": 2, "name": "Intel Array"}
        fake.query_hostapis.return_value = {"name": "Windows WASAPI"}
        fake.WasapiSettings.return_value = "wasapi-settings"
        with patch.dict("sys.modules", {"sounddevice": fake}):
            kwargs = _input_rec_kwargs(16000, 6)
        self.assertEqual(kwargs["device"], 6)
        self.assertEqual(kwargs["extra_settings"], "wasapi-settings")
        fake.WasapiSettings.assert_called_once_with(auto_convert=True)

    def test_input_rec_kwargs_skips_extra_settings_on_mme(self) -> None:
        from aspin.voice import _input_rec_kwargs

        fake = MagicMock()
        fake.query_devices.return_value = {"hostapi": 0, "name": "Intel Array"}
        fake.query_hostapis.return_value = {"name": "MME"}
        with patch.dict("sys.modules", {"sounddevice": fake}):
            kwargs = _input_rec_kwargs(16000, 6)
        self.assertNotIn("extra_settings", kwargs)

    def test_input_rec_kwargs_intel_sst_uses_native_channels_on_mme(self) -> None:
        from aspin.voice import _input_rec_kwargs

        fake = MagicMock()
        fake.query_devices.return_value = {
            "hostapi": 0,
            "name": "Microphone Array (Intel Smart Sound Technology)",
            "max_input_channels": 4,
        }
        fake.query_hostapis.return_value = {"name": "MME"}
        with patch.dict("sys.modules", {"sounddevice": fake}):
            kwargs = _input_rec_kwargs(16000, 1)
        self.assertEqual(kwargs["channels"], 4)
        self.assertNotIn("extra_settings", kwargs)

    def test_input_rec_kwargs_usb_stays_mono_on_wasapi(self) -> None:
        from aspin.voice import _input_rec_kwargs

        fake = MagicMock()
        fake.query_devices.return_value = {
            "hostapi": 2,
            "name": "Microphone (AB13X USB Audio)",
            "max_input_channels": 2,
        }
        fake.query_hostapis.return_value = {"name": "Windows WASAPI"}
        fake.WasapiSettings.return_value = "wasapi-settings"
        with patch.dict("sys.modules", {"sounddevice": fake}):
            kwargs = _input_rec_kwargs(16000, 0)
        self.assertEqual(kwargs["channels"], 1)
        self.assertEqual(kwargs["extra_settings"], "wasapi-settings")

    def test_usb_prefers_stream_backend(self) -> None:
        from aspin.voice import _prefer_rec_backend

        with patch("sys.platform", "win32"):
            self.assertFalse(_prefer_rec_backend("Microphone (AB13X USB Audio)"))
            self.assertTrue(
                _prefer_rec_backend(
                    "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"
                )
            )

    def test_call_with_timeout_returns_value(self) -> None:
        from aspin.voice import _call_with_timeout

        self.assertEqual(_call_with_timeout(1.0, lambda: 7), 7)

    def test_hostapi_bonus_usb_prefers_mme(self) -> None:
        from aspin.voice import _hostapi_bonus

        usb = "Microphone (AB13X USB Audio)"
        intel = "Microphone Array (Intel Smart Sound Technology)"
        with patch("aspin.voice._hostapi_name", return_value="MME"):
            usb_mme = _hostapi_bonus(1, usb)
        with patch("aspin.voice._hostapi_name", return_value="Windows WASAPI"):
            usb_wasapi = _hostapi_bonus(0, usb)
            intel_wasapi = _hostapi_bonus(7, intel)
        self.assertGreater(usb_mme, usb_wasapi)
        self.assertGreater(intel_wasapi, usb_wasapi)

    def test_best_host_twin_prefers_wasapi(self) -> None:
        from aspin.voice import _best_host_twin

        name = "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"
        devices = [
            {"index": 1, "name": name},
            {"index": 7, "name": name},
        ]

        def bonus(index: int, _name: str = "") -> int:
            return 16 if index == 7 else -8

        with (
            patch("aspin.voice.list_input_devices", return_value=devices),
            patch("aspin.voice._hostapi_bonus", side_effect=bonus),
        ):
            twin = _best_host_twin(1, name)
        self.assertEqual(twin, (7, name))

    def test_bootstrap_remaps_explicit_mic_to_wasapi_twin(self) -> None:
        from aspin.voice import bootstrap_input_device, reset_input_device_state

        reset_input_device_state()
        fake = MagicMock()
        name = "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"
        fake.query_devices.return_value = {"name": name, "max_input_channels": 2}
        with (
            patch.dict("sys.modules", {"sounddevice": fake}),
            patch("aspin.voice._promote_usb_over_intel", return_value=None),
            patch("aspin.voice._best_host_twin", return_value=(7, name)),
            patch("aspin.voice._measure_input_rms", return_value=0.05),
            patch("aspin.voice.log"),
        ):
            key = bootstrap_input_device(Config(mic_device=1))
        self.assertEqual(key, (7, name))

    def test_ensure_live_pin_scans_when_chosen_is_silent(self) -> None:
        from aspin.voice import _ensure_live_pin, reset_input_device_state

        reset_input_device_state()
        with (
            patch("aspin.voice.list_input_devices", return_value=[{"index": 1, "name": "MME Array"}]),
            patch("aspin.voice._measure_input_rms", return_value=0.0),
            patch("aspin.voice._scan_live_capture_device", return_value=(7, "WASAPI Array")),
            patch("aspin.voice.log"),
        ):
            key = _ensure_live_pin((1, "MME Array"))
        self.assertEqual(key, (7, "WASAPI Array"))

    def test_ensure_live_pin_picks_louder_usb_twin(self) -> None:
        from aspin.voice import _ensure_live_pin, reset_input_device_state

        reset_input_device_state()
        name = "Microphone (AB13X USB Audio)"
        devices = [{"index": 0, "name": name}, {"index": 1, "name": name}]

        def rms(index: int, **_kwargs: object) -> float:
            return 0.00002 if index == 0 else 0.03

        with (
            patch("aspin.voice.list_input_devices", return_value=devices),
            patch("aspin.voice._measure_input_rms", side_effect=rms),
            patch("aspin.voice.log"),
        ):
            key = _ensure_live_pin((0, name))
        self.assertEqual(key, (1, name))

    def test_bootstrap_falls_back_to_pick_when_builtin_probe_fails(self) -> None:
        from aspin.voice import bootstrap_input_device, reset_input_device_state

        reset_input_device_state()
        with (
            patch("sys.platform", "win32"),
            patch("aspin.voice._find_plug_in_mic", return_value=None),
            patch("aspin.voice.default_input_key", return_value=(-1, "default")),
            patch("aspin.voice._prefer_builtin_array", return_value=(15, "Microphone Array 3 ()")),
            patch("aspin.voice._probe_input_device", return_value=False),
            patch("aspin.voice._pick_capture_device", return_value=(6, "Intel Array")),
            patch("aspin.voice._measure_input_rms", return_value=0.05),
            patch("aspin.voice.log"),
        ):
            key = bootstrap_input_device(Config(mic_device=-1))
        self.assertEqual(key, (6, "Intel Array"))

    def test_bootstrap_pins_pick_when_no_usb(self) -> None:
        from aspin.voice import bootstrap_input_device, reset_input_device_state

        reset_input_device_state()
        with (
            patch("sys.platform", "win32"),
            patch("aspin.voice._find_plug_in_mic", return_value=None),
            patch("aspin.voice.default_input_key", return_value=(-1, "default")),
            patch("aspin.voice._prefer_builtin_array", return_value=(6, "Intel Array")),
            patch("aspin.voice._probe_input_device", return_value=True),
            patch("aspin.voice._pick_capture_device", return_value=(6, "Intel Array")) as pick,
            patch("aspin.voice._measure_input_rms", return_value=0.05),
            patch("aspin.voice.log"),
        ):
            key = bootstrap_input_device(Config(mic_device=-1))
        self.assertEqual(key, (6, "Intel Array"))
        pick.assert_called()

    def test_bootstrap_follows_windows_usb_default(self) -> None:
        from aspin.voice import bootstrap_input_device, reset_input_device_state

        reset_input_device_state()
        usb = (11, "Microphone (AB13X USB Audio)")
        with (
            patch("sys.platform", "win32"),
            patch("aspin.voice._find_plug_in_mic", return_value=usb),
            patch("aspin.voice.default_input_key", return_value=usb),
            patch("aspin.voice._probe_input_device", return_value=True),
            patch("aspin.voice._prefer_builtin_array") as builtin,
            patch("aspin.voice._measure_input_rms", return_value=0.05),
            patch("aspin.voice.log"),
        ):
            key = bootstrap_input_device(Config(mic_device=-1))
        self.assertEqual(key, usb)
        builtin.assert_not_called()

    def test_bootstrap_prefers_usb_over_intel_windows_default(self) -> None:
        from aspin.voice import bootstrap_input_device, reset_input_device_state

        reset_input_device_state()
        usb = (11, "Microphone (AB13X USB Audio)")
        intel = (6, "Microphone Array (Intel Smart Sound Technology for Digital Microphones)")
        with (
            patch("sys.platform", "win32"),
            patch("aspin.voice._find_plug_in_mic", return_value=usb),
            patch("aspin.voice.default_input_key", return_value=intel),
            patch("aspin.voice._prefer_builtin_array") as builtin,
            patch("aspin.voice._pick_capture_device") as pick,
            patch("aspin.voice._measure_input_rms", return_value=0.05),
            patch("aspin.voice.log"),
        ):
            key = bootstrap_input_device(Config(mic_device=-1))
        self.assertEqual(key, usb)
        builtin.assert_not_called()
        pick.assert_not_called()

    def test_find_plug_in_mic_prefers_mme_over_wasapi(self) -> None:
        from aspin.voice import _find_plug_in_mic, reset_input_device_state

        reset_input_device_state()
        name = "Microphone (AB13X USB Audio)"
        devices = [
            {"index": 0, "name": name},
            {"index": 1, "name": name},
        ]

        def bonus(index: int, _name: str = "") -> int:
            return -8 if index == 0 else 16

        with (
            patch("aspin.voice.list_input_devices", return_value=devices),
            patch("aspin.voice._hostapi_bonus", side_effect=bonus),
            patch("aspin.voice._probe_input_device", return_value=True),
        ):
            picked = _find_plug_in_mic()
        self.assertEqual(picked, (1, name))

    def test_looks_like_user_mic_rejects_intel_sst(self) -> None:
        from aspin.voice import _looks_like_user_mic

        self.assertFalse(
            _looks_like_user_mic(
                "Microphone Array (Intel Smart Sound Technology for Digital Microphones)"
            )
        )
        self.assertTrue(_looks_like_user_mic("Microphone (AB13X USB Audio)"))

    def test_usb_scores_above_intel_array(self) -> None:
        from aspin.voice import _capture_device_score

        usb = _capture_device_score("Microphone (AB13X USB Audio)")
        intel = _capture_device_score("Microphone Array (Intel Smart Sound Technology)")
        self.assertGreater(usb, intel)

    def test_ensure_recalibrates_when_mic_changes(self) -> None:
        session = MicSession()
        session._use_rec = False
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
        InputStream.assert_not_called()
        self.assertTrue(session._use_rec)
        self.assertEqual(session._device_key, (1, "Microphone Array"))
        self.assertIsNotNone(session._threshold)
        self.assertNotEqual(session._threshold, 0.05)

    def test_ensure_falls_back_when_calibrate_invalid(self) -> None:
        from aspin.voice import MicSession, pin_input_device, reset_input_device_state

        reset_input_device_state()
        pin_input_device((23, "Microphone (Realtek HD Audio Mic input)"))
        session = MicSession()
        session._use_rec = True
        noise = np.full((8800, 1), 0.01, dtype=np.float32)

        def calibrate(_config: Config, device: int) -> None:
            if device == 23:
                raise RuntimeError("Error opening InputStream: Invalid device [PaErrorCode -9996]")
            session._threshold = 0.01
            session._sample_rate = 16000
            session._blocksize = 320
            session._block_seconds = 0.08
            session._calibrate_device = device

        with (
            patch.object(session, "_calibrate", side_effect=calibrate),
            patch("aspin.voice._pick_capture_device", return_value=(0, "Microsoft Sound Mapper - Input")),
            patch("aspin.voice.emit_mic"),
            patch("aspin.voice.log"),
            patch("aspin.voice.resolve_input_device", return_value=(23, "Microphone (Realtek HD Audio Mic input)")),
        ):
            session._ensure(Config())
        self.assertEqual(session._device_key[0], 0)
        self.assertIsNotNone(session._threshold)
        reset_input_device_state()

    def test_ensure_keeps_calibration_for_same_mic(self) -> None:
        session = MicSession()
        session._use_rec = False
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


class InputDevicePinTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_input_device_state()

    def tearDown(self) -> None:
        reset_input_device_state()

    def test_dead_device_skipped_for_builtin_prefer(self) -> None:
        from aspin.voice import mark_input_device_dead, resolve_input_device

        mark_input_device_dead(2)
        with (
            patch("aspin.voice._prefer_builtin_array", return_value=(2, "Intel Array")),
            patch("aspin.voice.default_input_key", return_value=(-1, "default")),
        ):
            key = resolve_input_device(Config(quiet_mic_mode=True, mic_device=-1))
        self.assertEqual(key, (-1, "default"))

    def test_pinned_device_sticks_across_resolve(self) -> None:
        from aspin.voice import pin_input_device, resolve_input_device

        pin_input_device((-1, "Working Mic"))
        with patch("aspin.voice._prefer_builtin_array", return_value=(2, "Dead Intel")):
            key = resolve_input_device(Config(quiet_mic_mode=True))
        self.assertEqual(key, (-1, "Working Mic"))

    def test_pinned_device_survives_ensure_without_recalibrate(self) -> None:
        from aspin.voice import pin_input_device

        pin_input_device((-1, "Working Mic"))
        session = MicSession()
        session._device_key = (-1, "Working Mic")
        session._threshold = 0.02
        session._sample_rate = 16000
        session._blocksize = 1280
        with (
            patch("aspin.voice._prefer_builtin_array", return_value=(2, "Intel Array")),
            patch("sounddevice.rec") as rec,
        ):
            session._ensure(Config(quiet_mic_mode=True))
        rec.assert_not_called()
        self.assertEqual(session._device_key, (-1, "Working Mic"))

    def test_windows_skips_intel_array_for_system_default(self) -> None:
        from aspin.voice import resolve_input_device

        with patch("sys.platform", "win32"):
            with patch("aspin.voice._prefer_builtin_array", return_value=(2, "Intel Array")):
                with patch("aspin.voice.default_input_key", return_value=(-1, "default")):
                    key = resolve_input_device(Config(quiet_mic_mode=True, mic_device=-1))
        self.assertEqual(key, (-1, "default"))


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

        kwargs = _transcribe_kwargs(Config(whisper_beam_size=2, action_fast_mode=False))
        self.assertEqual(kwargs["beam_size"], 2)
        self.assertEqual(kwargs["best_of"], 1)
        fast = _transcribe_kwargs(Config(whisper_beam_size=2, action_fast_mode=True))
        self.assertEqual(fast["beam_size"], 2)
        capped = _transcribe_kwargs(Config(whisper_beam_size=5, action_fast_mode=True))
        self.assertEqual(capped["beam_size"], 2)
        self.assertEqual(kwargs["temperature"], 0.0)
        self.assertFalse(kwargs["vad_filter"])
        self.assertIn("Spotify", kwargs["hotwords"])
        self.assertNotIn("hello world", kwargs["initial_prompt"].lower())
        self.assertIn("taglish", kwargs["initial_prompt"].lower())
        self.assertIn("no invented", kwargs["initial_prompt"].lower())
        self.assertIn("black hole", kwargs["initial_prompt"].lower())
        self.assertIn("ano ang", kwargs["initial_prompt"].lower())
        self.assertIn("spotify", kwargs["initial_prompt"].lower())
        from aspin.config import _apply_presentation_mode

        config = _apply_presentation_mode(Config(presentation_mode=True))
        self.assertEqual(config.mic_block_seconds, 0.12)


if __name__ == "__main__":
    unittest.main()
