from __future__ import annotations

import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

from aspin.dbg import agent_log

_PATHS: dict[str, Path] = {}
_PLAY_N = 0
_SAMPLE_RATE = 44100
_mixer = None
_mixer_lock = threading.Lock()


class _ClickMixer:
    def __init__(self) -> None:
        self._buf = np.zeros(0, dtype=np.float32)
        self._lock = threading.Lock()
        self._stream = None
        self.device_name = "default-out"

    def start(self) -> None:
        import sounddevice as sd

        device = None
        try:
            raw = sd.default.device
            if isinstance(raw, (list, tuple)) and len(raw) > 1 and raw[1] not in (None, -1):
                device = int(raw[1])
        except Exception:
            device = None
        kwargs: dict = {
            "samplerate": _SAMPLE_RATE,
            "channels": 1,
            "dtype": "float32",
            "blocksize": 256,
            "callback": self._callback,
        }
        if device is not None:
            kwargs["device"] = device
        try:
            info = sd.query_devices(device if device is not None else None, "output")
            api = sd.query_hostapis(int(info["hostapi"]))["name"]
            if "WASAPI" in str(api):
                kwargs["extra_settings"] = sd.WasapiSettings(auto_convert=True)
        except Exception:
            pass
        try:
            self._stream = sd.OutputStream(**kwargs)
            self._stream.start()
        except Exception:
            kwargs.pop("device", None)
            kwargs.pop("extra_settings", None)
            self._stream = sd.OutputStream(**kwargs)
            self._stream.start()
        if device is not None:
            try:
                self.device_name = str(sd.query_devices(device).get("name") or self.device_name)
            except Exception:
                self.device_name = f"out:{device}"

    def _callback(self, outdata, frames, _time_info, _status) -> None:  # noqa: ANN001
        with self._lock:
            have = len(self._buf)
            if have >= frames:
                outdata[:, 0] = self._buf[:frames]
                self._buf = self._buf[frames:]
            elif have > 0:
                outdata[:have, 0] = self._buf
                outdata[have:] = 0
                self._buf = self._buf[:0]
            else:
                outdata.fill(0)

    def queue(self, samples: np.ndarray) -> None:
        chunk = np.asarray(samples, dtype=np.float32).reshape(-1) * 1.35
        np.clip(chunk, -1.0, 1.0, out=chunk)
        with self._lock:
            self._buf = np.concatenate([self._buf, chunk]) if len(self._buf) else chunk


def _mixer_out() -> _ClickMixer:
    global _mixer
    with _mixer_lock:
        if _mixer is None:
            mixer = _ClickMixer()
            mixer.start()
            _mixer = mixer
        return _mixer


def _bandlimited(noise: np.ndarray, sample_rate: int, low_hz: float, high_hz: float) -> np.ndarray:
    spec = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(noise.size, 1.0 / sample_rate)
    spec[(freqs < low_hz) | (freqs > high_hz)] *= 0.04
    return np.fft.irfft(spec, n=noise.size)


def _decay(freq: float, t: np.ndarray, rate: float, amp: float) -> np.ndarray:
    return amp * np.sin(2 * np.pi * freq * t) * np.exp(-t * rate)


def _click_samples(kind: str) -> np.ndarray:
    """Audible mechanical keyboard: tactile thock plus a gaming-switch clack."""
    enter = kind == "enter"
    dur = 0.11 if enter else 0.068
    n = int(_SAMPLE_RATE * dur)
    t = np.arange(n) / _SAMPLE_RATE
    rng = np.random.default_rng(int(time.time_ns() % 1_000_000) + _PLAY_N + (17 if enter else 0))
    jitter = 1.0 + float(rng.uniform(-0.04, 0.04))

    body = _bandlimited(rng.normal(0.0, 1.0, n), _SAMPLE_RATE, 120.0, 4200.0)
    body *= np.exp(-t * (26.0 if enter else 38.0))

    thock = _decay((180.0 if enter else 240.0) * jitter, t, 20.0 if enter else 28.0, 0.85 if enter else 0.7)
    cream = _decay((780.0 if enter else 920.0) * jitter, t, 32.0 if enter else 40.0, 0.62)
    clack = _decay((2450.0 if enter else 3100.0) * jitter, t, 70.0 if enter else 95.0, 0.55)
    plate = _decay((1350.0 if enter else 1650.0) * jitter, t, 52.0 if enter else 68.0, 0.34)
    bump_n = min(int(_SAMPLE_RATE * 0.01), n)
    bump = np.zeros(n)
    bt = t[:bump_n]
    bump[:bump_n] = np.sin(2 * np.pi * (2100.0 * jitter) * bt) * np.exp(-bt * 320.0) * 0.5

    mix = body * (0.38 if enter else 0.3) + thock + cream + plate + clack + bump
    if enter:
        stab = _decay(110.0, t, 16.0, 0.5) + _decay(380.0 * jitter, t, 28.0, 0.24)
        mix += stab
    peak = float(np.max(np.abs(mix))) or 1.0
    mix = np.clip(mix / peak * 0.98, -1.0, 1.0)
    return mix.astype(np.float32)


def _click_pcm(kind: str) -> bytes:
    return (_click_samples(kind) * 32767.0).astype(np.int16).tobytes()


def _wav_path(kind: str) -> Path:
    cached = _PATHS.get(kind)
    if cached is not None and cached.exists():
        return cached
    path = Path(tempfile.gettempdir()) / f"aspin-key-hp-{kind}.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(_SAMPLE_RATE)
        handle.writeframes(_click_pcm(kind))
    _PATHS[kind] = path
    return path


def _play_sounddevice(samples: np.ndarray) -> str:
    mixer = _mixer_out()
    mixer.queue(samples)
    return mixer.device_name


def warmup() -> None:
    """Open the speaker stream so the first typed key already has audio."""
    try:
        _mixer_out()
    except Exception:
        pass


def play_key_click(kind: str = "key") -> None:
    global _PLAY_N
    _PLAY_N += 1
    n = _PLAY_N
    sample = "enter" if kind == "enter" else "key"
    path = str(_wav_path(sample))
    t0 = time.perf_counter()
    mode = "none"
    ok = False
    err = ""
    device = ""
    try:
        device = _play_sounddevice(_click_samples(sample))
        mode = "sounddevice"
        ok = True
    except Exception as exc:
        err = type(exc).__name__
        try:
            import winsound
        except ImportError:
            mode = "fail"
            err = "winsound-missing"
        else:
            flags = (
                winsound.SND_FILENAME
                | winsound.SND_ASYNC
                | getattr(winsound, "SND_NODEFAULT", 0x2)
            )
            try:
                winsound.PlaySound(path, flags)
                mode = "winsound-async"
                ok = True
            except Exception as exc2:
                mode = "fail"
                err = f"{err},{type(exc2).__name__}"
    if n <= 2 or sample == "enter":
        # #region agent log
        agent_log(
            "A",
            "aspin/keysound.py:play_key_click",
            "played click",
            {
                "n": n,
                "kind": sample,
                "mode": mode,
                "ok": ok,
                "stopped_ms": 0,
                "stop_err": "skipped-per-key",
                "err": err,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                "path_ok": Path(path).exists(),
                "device": device,
                "runId": "post-fix-sd",
                "voice": "mech-gaming",
            },
        )
        # #endregion
