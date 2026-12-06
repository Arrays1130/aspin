from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import threading
import time
import uuid
import wave
import re
from pathlib import Path

import numpy as np

from aspin.artifacts import touch_artifact
from aspin.bus import emit, log
from aspin.config import Config, mic_policy
from aspin.normalize import cleanup_transcript, has_clear_command, has_wake_word, is_likely_garbage
from aspin.timing import log_ms
from aspin.transcript import Transcript

_WHISPER_MODEL = None
_WHISPER_NAME: str | None = None
_WHISPER_RUNTIME: tuple[str, str] | None = None
_CUDA_DISABLED = False
_CUDA_DLL_DIRS: list[Path] | None = None
_MIC = None
_SILENT_ADC_RMS = 1e-5
_DEAD_MIC_RMS = _SILENT_ADC_RMS
_DEAD_DEVICE_INDICES: set[int] = set()
_DEAD_NAME_NEEDLES: set[str] = set()
_PINNED_DEVICE: tuple[int, str] | None = None
_LAST_USB_HOST_REFRESH = 0.0
_TRANSCRIBE_LOCK = threading.Lock()
_listen_cancel = threading.Event()


def cancel_listen() -> None:
    _listen_cancel.set()


def reset_listen_cancel() -> None:
    _listen_cancel.clear()


def listen_cancelled() -> bool:
    return _listen_cancel.is_set()


class VoiceError(RuntimeError):
    def __init__(self, message: str, *, partial: str = "") -> None:
        super().__init__(message)
        self.partial = partial


class IdleListen(VoiceError):
    """Wake-mode idle: no speech in the short window. Silent ignore."""

    def __init__(self, message: str = "idle", *, partial: str = "", max_rms: float = 0.0) -> None:
        super().__init__(message, partial=partial)
        self.max_rms = max_rms


def refresh_audio_host() -> None:
    """Reload PortAudio so Windows picks up plug/unplug of earphones."""
    import sounddevice as sd

    try:
        sd._terminate()
    except Exception:
        pass
    try:
        sd._initialize()
    except Exception:
        pass


_EMPTY_ARRAY_ENDPOINT = re.compile(r"microphone array\s+\d+\s*\(\s*\)\s*$", re.I)


def _is_unusable_mic_name(name: str) -> bool:
    """WASAPI split endpoints like 'Microphone Array 3 ()' return inf/NaN audio."""
    stripped = (name or "").strip()
    if not stripped:
        return True
    if stripped.endswith("()"):
        return True
    return bool(_EMPTY_ARRAY_ENDPOINT.search(stripped))


def _pcm_float(block: np.ndarray) -> np.ndarray:
    audio = np.asarray(block)
    if audio.size == 0:
        return np.zeros(1, dtype=np.float32)
    if np.issubdtype(audio.dtype, np.integer):
        audio = audio.astype(np.float32) / 32768.0
    else:
        audio = audio.astype(np.float32, copy=False)
    audio = np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0)
    audio = _mix_mono(audio)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 1.5:
        audio = audio / max(peak, 1.0)
    return audio


def _mix_mono(audio: np.ndarray) -> np.ndarray:
    """Intel arrays often put speech on channel 1+ while channel 0 is near silence."""
    if audio.ndim <= 1:
        return audio.reshape(-1)
    if audio.shape[-1] <= 1:
        return audio.reshape(-1)
    if audio.ndim != 2:
        return audio.reshape(-1)
    ch_rms = np.sqrt(np.mean(np.square(audio.astype(np.float64)), axis=0))
    if not np.any(np.isfinite(ch_rms)):
        return audio.mean(axis=1).astype(np.float32, copy=False)
    return audio[:, int(np.argmax(ch_rms))].reshape(-1)


def _capture_device_score(name: str) -> int:
    """Higher is better. Skip WASAPI split endpoints; prefer named Intel array."""
    if _is_unusable_mic_name(name):
        return -1
    lower = name.lower()
    if any(
        token in lower
        for token in (
            "stereo mix",
            "virtual",
            "wave out",
            "pc speaker",
            "loopback",
            "what u hear",
            "hands-free",
        )
    ):
        return -1
    if "output" in lower and "mic" not in lower:
        return -1
    score = 0
    if "usb" in lower:
        score += 65
    if "headset" in lower or "headphone" in lower:
        score += 45
    if "microphone array" in lower:
        score += 42
    if "intel" in lower and "smart sound" in lower:
        score += 20
    if "realtek" in lower and "mic" in lower and "array" not in lower:
        score += 6
    if "sound mapper" in lower or "primary sound capture" in lower:
        return -1
    if "microphone" in lower:
        score += 12
    if "mic input" in lower and "array" not in lower:
        score -= 20
    return score


def _is_invalid_device_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "invalid device" in text or "paerrorcode" in text or "nan floor" in text


def _input_rec_kwargs(sample_rate: int, device: int, *, channels: int | None = None) -> dict:
    """sd.rec kwargs — WASAPI needs auto_convert or Intel SST returns NaN."""
    import sounddevice as sd

    kwargs: dict = {
        "samplerate": sample_rate,
        "channels": 1,
        "dtype": "float32",
    }
    if device >= 0:
        kwargs["device"] = device
    try:
        info = sd.query_devices(device if device >= 0 else None, "input")
        api = str(sd.query_hostapis(int(info["hostapi"]))["name"])
        native = int(info.get("max_input_channels") or 1)
        name = str(info.get("name") or "")
        if channels is not None:
            kwargs["channels"] = min(max(int(channels), 1), 8)
        elif _is_plug_in_mic(name):
            # Headset/USB mics are mono. WASAPI multi-ch on AB13X is often zeros.
            kwargs["channels"] = 1
        elif "WASAPI" in api or _is_intel_sst(name):
            # Intel SST speech is often on ch1+; MME 1ch is the silent path.
            kwargs["channels"] = min(max(native, 1), 4)
        else:
            kwargs["channels"] = 1
        if "WASAPI" in api:
            kwargs["extra_settings"] = sd.WasapiSettings(auto_convert=True)
    except Exception:
        if channels is not None:
            kwargs["channels"] = min(max(int(channels), 1), 8)
    return kwargs


def _hostapi_name(index: int) -> str:
    try:
        import sounddevice as sd

        info = sd.query_devices(index)
        return str(sd.query_hostapis(int(info["hostapi"]))["name"])
    except Exception:
        return ""


def _hostapi_bonus(index: int, name: str = "") -> int:
    """Intel arrays want WASAPI; USB/headset mics want MME (WASAPI is often silent)."""
    api = _hostapi_name(index).lower()
    if not name:
        try:
            import sounddevice as sd

            name = str(sd.query_devices(index).get("name") or "")
        except Exception:
            name = ""
    if _is_plug_in_mic(name):
        if "mme" in api:
            return 16
        if "directsound" in api or "dsound" in api:
            return 10
        if "wasapi" in api:
            return -8
        return 0
    if "wasapi" in api:
        return 16
    if "directsound" in api or "dsound" in api:
        return 4
    if "mme" in api:
        return -8
    return 0


def _signal_looks_live(audio: np.ndarray) -> bool:
    """True when the ADC is actually producing samples (quiet room still counts)."""
    rms = _block_rms(audio)
    return bool(np.isfinite(rms) and rms >= _SILENT_ADC_RMS)


def _dead_name_needle(name: str) -> str:
    lower = (name or "").lower()
    if "intel" in lower and "smart sound" in lower:
        return "intel-smart-sound"
    if _is_unusable_mic_name(name):
        return "empty-array"
    return ""


def _is_dead_device(index: int, name: str = "") -> bool:
    if index in _DEAD_DEVICE_INDICES:
        return True
    needle = _dead_name_needle(name)
    return bool(needle and needle in _DEAD_NAME_NEEDLES)


def _probe_input_device(device: int, *, sample_rate: int = 16000) -> bool:
    """True when PortAudio can actually open this input (empty analog jacks fail)."""
    try:
        import sounddevice as sd

        frames = sd.rec(
            max(int(sample_rate * 0.12), 256),
            **_input_rec_kwargs(sample_rate, device),
        )
        sd.wait()
        audio = _pcm_float(frames)
        if audio.size == 0:
            return False
        return _signal_looks_live(audio)
    except Exception:
        return False


def _pick_capture_device(*, exclude: set[int] | None = None) -> tuple[int, str] | None:
    """Pick a real capture device that PortAudio can open."""
    skip = set(_DEAD_DEVICE_INDICES)
    if exclude:
        skip |= exclude
    ranked: list[tuple[int, int, str]] = []
    for device in list_input_devices():
        index = int(device.get("index", -1))
        if index < 0 or index in skip:
            continue
        name = str(device.get("name") or "")
        if _is_unusable_mic_name(name) or _is_dead_device(index, name):
            continue
        score = _capture_device_score(name)
        if score >= 0:
            ranked.append((score + _hostapi_bonus(index, name), index, name))
    ranked.sort(reverse=True)
    for _score, index, name in ranked[:8]:
        if not _probe_input_device(index):
            mark_input_device_dead(index, name)
            continue
        return index, name
    if -1 not in skip and _probe_input_device(-1):
        return -1, "System default"
    return None


def default_input_key() -> tuple[int, str]:
    import sounddevice as sd

    try:
        info = sd.query_devices(kind="input")
        name = str(info.get("name") or "default")
        raw = sd.default.device
        index = raw[0] if isinstance(raw, (list, tuple)) else raw
        if index in (None, -1):
            index = info.get("index", -1)
        index = int(index)
        # -1 + "default" means PortAudio did not identify an input.
        if index < 0 and name.lower() in {"default", "system default"}:
            picked = _pick_capture_device()
            if picked is not None:
                return picked
        return index, name
    except Exception:
        picked = _pick_capture_device()
        return picked if picked is not None else (-1, "default")


def _is_intel_sst(name: str) -> bool:
    lower = (name or "").lower()
    return "intel" in lower and "smart sound" in lower


def _is_plug_in_mic(name: str) -> bool:
    """USB / headset — the mic Sound Recorder uses, not the laptop Intel array."""
    lower = (name or "").lower()
    return any(token in lower for token in ("usb", "headset", "headphone", "ab13x"))


def _use_quiet_mic_tuning(config: Config, device_name: str = "") -> bool:
    """quiet_mic_mode is for laptop arrays — never apply micro-thresholds to USB/headset."""
    if not config.quiet_mic_mode:
        return False
    return not _is_plug_in_mic(device_name)


def _device_name_for(session_key: tuple[int, str] | None, device: int | None = None) -> str:
    if session_key and session_key[1]:
        return session_key[1]
    if device is None:
        return ""
    try:
        import sounddevice as sd

        return str(sd.query_devices(device).get("name") or "")
    except Exception:
        return ""


def _looks_like_user_mic(name: str) -> bool:
    """True for a real chosen input — USB or headset — not Intel SST or analog jacks."""
    if _is_unusable_mic_name(name) or _is_intel_sst(name):
        return False
    lower = (name or "").lower()
    if any(
        token in lower
        for token in ("stereo mix", "virtual", "loopback", "wave out", "what u hear")
    ):
        return False
    if "sound mapper" in lower or lower in {"default", "system default"}:
        return False
    if "realtek" in lower and "mic input" in lower and "array" not in lower:
        return False
    if _is_plug_in_mic(name):
        return True
    return any(token in lower for token in ("mic", "headset", "capture")) and "array" not in lower


def _find_plug_in_mic() -> tuple[int, str] | None:
    ranked: list[tuple[int, int, str]] = []
    for device in list_input_devices():
        index = int(device.get("index", -1))
        if index < 0:
            continue
        name = str(device.get("name") or "")
        if _is_unusable_mic_name(name) or _is_dead_device(index, name):
            continue
        if not _is_plug_in_mic(name):
            continue
        ranked.append((_capture_device_score(name) + _hostapi_bonus(index, name), index, name))
    ranked.sort(reverse=True)
    for _score, index, name in ranked[:6]:
        if _probe_input_device(index):
            return index, name
        mark_input_device_dead(index, name)
    return None


def _promote_usb_over_intel(*, refresh: bool = False) -> tuple[int, str] | None:
    """Prefer a USB/headset mic, including a better host-API twin of one already pinned."""
    current = _PINNED_DEVICE
    if (
        current is not None
        and not _is_plug_in_mic(current[1])
        and not _is_intel_sst(current[1])
        and current[0] >= 0
    ):
        return None
    if refresh:
        refresh_audio_host()
    usb = _find_plug_in_mic()
    if usb is None:
        return None
    if current is not None and usb[0] == current[0]:
        return None
    pin_input_device(usb)
    log(f"Mic pinned (USB): {usb[1]} ({usb[0]})")
    return usb


def list_input_devices() -> list[dict[str, int | str]]:
    """Return input devices for Settings picker: [{index, name}, ...]."""
    import sounddevice as sd

    devices: list[dict[str, int | str]] = [{"index": -1, "name": "System default"}]
    try:
        for index, info in enumerate(sd.query_devices()):
            if int(info.get("max_input_channels") or 0) <= 0:
                continue
            name = str(info.get("name") or f"Device {index}")
            devices.append({"index": int(index), "name": name})
    except Exception:
        pass
    return devices


def _picker_family_key(name: str) -> str:
    lower = (name or "").lower().replace("®", "").replace("(r)", "")
    return re.sub(r"\s+", " ", lower).strip()


def _is_analog_jack(name: str) -> bool:
    lower = (name or "").lower()
    return "mic input" in lower and "array" not in lower


def list_picker_devices() -> list[dict[str, int | str]]:
    """HUD list: real mics only, one row per physical device (skip mapper/mix/loopback)."""
    best: dict[str, tuple[int, dict[str, int | str]]] = {}
    for device in list_input_devices():
        index = int(device.get("index", -1))
        name = str(device.get("name") or "")
        if index < 0 or _is_unusable_mic_name(name) or _capture_device_score(name) < 0:
            continue
        key = _picker_family_key(name)
        score = _capture_device_score(name) + _hostapi_bonus(index, name)
        prev = best.get(key)
        if prev is None or score > prev[0]:
            best[key] = (score, {"index": index, "name": name})
    chosen = [item[1] for item in sorted(best.values(), key=lambda row: row[0], reverse=True)]
    if any("microphone array" in str(row["name"]).lower() for row in chosen):
        chosen = [row for row in chosen if not _is_analog_jack(str(row["name"]))]
    return chosen or [row for row in list_input_devices() if int(row.get("index", -1)) >= 0]


def _best_host_twin(index: int, name: str) -> tuple[int, str] | None:
    """Same physical mic on a better host API (WASAPI over MME)."""
    family = _picker_family_key(name)
    if not family or index < 0:
        return None
    best: tuple[int, str] | None = None
    best_score = _hostapi_bonus(index, name)
    for device in list_input_devices():
        other = int(device.get("index", -1))
        other_name = str(device.get("name") or "")
        if other < 0 or other == index:
            continue
        if _picker_family_key(other_name) != family:
            continue
        if _is_unusable_mic_name(other_name) or _is_dead_device(other, other_name):
            continue
        score = _hostapi_bonus(other, other_name)
        if score > best_score:
            best_score = score
            best = (other, other_name)
    return best


def pin_input_device(key: tuple[int, str]) -> None:
    global _PINNED_DEVICE
    _PINNED_DEVICE = key


def _measure_input_rms(device: int, *, seconds: float = 0.28, sample_rate: int = 16000) -> float:
    try:
        import sounddevice as sd

        frames = sd.rec(
            max(int(sample_rate * seconds), 256),
            **_input_rec_kwargs(sample_rate, device),
        )
        sd.wait()
        return _block_rms(_pcm_float(frames))
    except Exception:
        return 0.0


def _scan_live_capture_device(*, exclude: set[int] | None = None) -> tuple[int, str] | None:
    skip = set(_DEAD_DEVICE_INDICES)
    if exclude:
        skip |= exclude
    ranked: list[tuple[float, float, int, str]] = []
    for device in list_picker_devices():
        index = int(device.get("index", -1))
        name = str(device.get("name") or "")
        if index < 0 or index in skip or _is_unusable_mic_name(name):
            continue
        twin = _best_host_twin(index, name)
        use = twin or (index, name)
        if use[0] in skip:
            continue
        rms = _measure_input_rms(use[0])
        log(f"Mic probe {use[1]} ({use[0]}): rms={rms:.5f}")
        if rms >= _SILENT_ADC_RMS:
            ranked.append((rms, _capture_device_score(use[1]) + _hostapi_bonus(use[0], use[1]), use[0], use[1]))
    ranked.sort(reverse=True)
    if ranked:
        return ranked[0][2], ranked[0][3]
    return None


def _ensure_live_pin(key: tuple[int, str]) -> tuple[int, str]:
    """Prefer the loudest host-API twin; if all silent, scan other physical mics."""
    family = _picker_family_key(key[1])
    best = key
    best_rms = -1.0
    seen: set[int] = set()
    candidates = [key]
    for device in list_input_devices():
        index = int(device.get("index", -1))
        name = str(device.get("name") or "")
        if index < 0 or index == key[0]:
            continue
        if _picker_family_key(name) != family:
            continue
        if _is_unusable_mic_name(name) or _is_dead_device(index, name):
            continue
        candidates.append((index, name))
    for index, name in candidates:
        if index in seen:
            continue
        seen.add(index)
        rms = _measure_input_rms(index)
        if rms > best_rms:
            best_rms = rms
            best = (index, name)
    if best_rms >= _SILENT_ADC_RMS:
        if best[0] != key[0]:
            log(
                f"Mic louder twin: {key[1]} ({key[0]}) -> {best[1]} ({best[0]}) "
                f"rms={best_rms:.5f}"
            )
        pin_input_device(best)
        return best
    log(f"Mic silent on {key[1]} ({key[0]}) rms={max(best_rms, 0.0):.5f} — scanning live inputs")
    live = _scan_live_capture_device(exclude={int(key[0])})
    if live is not None:
        pin_input_device(live)
        log(f"Mic pinned (live ADC): {live[1]} ({live[0]})")
        return live
    pin_input_device(key)
    return key


def mark_input_device_dead(index: int, name: str = "") -> None:
    if index >= 0:
        _DEAD_DEVICE_INDICES.add(index)
    needle = _dead_name_needle(name)
    # Do not ban the whole Intel SST family — MME can be silent while WASAPI works.
    if needle and needle != "intel-smart-sound":
        _DEAD_NAME_NEEDLES.add(needle)


def reset_input_device_state() -> None:
    global _PINNED_DEVICE, _LAST_USB_HOST_REFRESH
    _PINNED_DEVICE = None
    _LAST_USB_HOST_REFRESH = 0.0
    _DEAD_DEVICE_INDICES.clear()
    _DEAD_NAME_NEEDLES.clear()


def bootstrap_input_device(config: Config) -> tuple[int, str]:
    """Pick a mic at startup. USB/headset beats the laptop Intel array."""
    promoted = _promote_usb_over_intel(refresh=False)
    if promoted is not None:
        return _ensure_live_pin(promoted)
    if _PINNED_DEVICE is not None and not _is_dead_device(_PINNED_DEVICE[0], _PINNED_DEVICE[1]):
        return _ensure_live_pin(_PINNED_DEVICE)
    if config.mic_device is not None and int(config.mic_device) >= 0:
        try:
            import sounddevice as sd

            info = sd.query_devices(int(config.mic_device))
            if int(info.get("max_input_channels") or 0) > 0:
                key = (
                    int(config.mic_device),
                    str(info.get("name") or f"device-{config.mic_device}"),
                )
                twin = _best_host_twin(key[0], key[1])
                if twin is not None:
                    log(f"Mic host remap: {key[1]} ({key[0]}) -> {twin[1]} ({twin[0]})")
                    key = twin
                return _ensure_live_pin(key)
        except Exception:
            pass
    # Follow the mic the user actually talks into (USB / Windows Sound default).
    if sys.platform == "win32" and int(config.mic_device) < 0:
        usb = _find_plug_in_mic()
        if usb is not None:
            log(f"Mic pinned (USB): {usb[1]} ({usb[0]})")
            return _ensure_live_pin(usb)
        win_default = default_input_key()
        if (
            win_default[0] >= 0
            and _looks_like_user_mic(win_default[1])
            and not _is_dead_device(win_default[0], win_default[1])
            and _probe_input_device(win_default[0])
        ):
            log(f"Mic pinned (Windows default): {win_default[1]} ({win_default[0]})")
            return _ensure_live_pin(win_default)
        picked = _pick_capture_device()
        if picked is not None:
            log(f"Mic pinned: {picked[1]} ({picked[0]})")
            return _ensure_live_pin(picked)
        key = default_input_key()
        log(f"Mic pinned: {key[1]} ({key[0]})")
        return _ensure_live_pin(key)
    key = resolve_input_device(config)
    return _ensure_live_pin(key)


def resolve_input_device(config: Config) -> tuple[int, str]:
    """Prefer pinned working mic, then config, then Windows default."""
    if _PINNED_DEVICE is not None and not _is_dead_device(_PINNED_DEVICE[0], _PINNED_DEVICE[1]):
        return _PINNED_DEVICE
    if config.mic_device is not None and int(config.mic_device) >= 0:
        try:
            import sounddevice as sd

            info = sd.query_devices(int(config.mic_device))
            if int(info.get("max_input_channels") or 0) > 0:
                return int(config.mic_device), str(info.get("name") or f"device-{config.mic_device}")
        except Exception:
            pass
    if sys.platform == "win32" and int(config.mic_device) < 0:
        return default_input_key()
    if config.quiet_mic_mode:
        preferred = _prefer_builtin_array()
        if preferred is not None and not _is_dead_device(preferred[0], preferred[1]):
            return preferred
    return default_input_key()


def _prefer_builtin_array() -> tuple[int, str] | None:
    """When quiet_mic_mode is on, prefer laptop built-in mic over headset/virtual inputs."""
    skip_tokens = (
        "stereo mix",
        "virtual",
        "wave out",
        "output",
        "headset",
        "hands-free",
        "bluetooth",
        "line in",
    )
    prefer_tokens = (
        "microphone array",
        "mic array",
        "internal",
        "smart sound",
    )
    fallback: tuple[int, str] | None = None
    best: tuple[int, str] | None = None
    best_score = -1
    for device in list_input_devices():
        index = int(device.get("index", -1))
        if index < 0:
            continue
        name = str(device.get("name") or "")
        lower = name.lower()
        if any(token in lower for token in skip_tokens):
            continue
        if _is_unusable_mic_name(name) or _is_dead_device(index, name):
            continue
        if any(token in lower for token in prefer_tokens) or (
            "microphone" in lower and "array" in lower
        ):
            score = _capture_device_score(name) + _hostapi_bonus(index, name)
            if score > best_score:
                best_score = score
                best = (index, name)
            continue
        if fallback is None and "microphone" in lower and "mic input" not in lower:
            fallback = (index, name)
    return best or fallback


def active_mic_label(config: Config) -> str:
    index, name = resolve_input_device(config)
    return f"{name} ({index})"


def emit_mic(config: Config) -> None:
    index, name = resolve_input_device(config)
    emit("mic", index=index, name=name)
    log(f"Mic active: {name} ({index})")


def _prefer_rec_backend(name: str) -> bool:
    """True when short sd.rec bursts are safer than a held InputStream."""
    if sys.platform != "win32":
        return False
    return not _is_plug_in_mic(name)


def _call_with_timeout(timeout: float, fn, *args, **kwargs):
    box: list = []
    err: list[BaseException] = []

    def worker() -> None:
        try:
            box.append(fn(*args, **kwargs))
        except BaseException as exc:
            err.append(exc)

    thread = threading.Thread(target=worker, daemon=True, name="cast-audio")
    thread.start()
    thread.join(max(float(timeout), 0.2))
    if thread.is_alive():
        raise TimeoutError("audio read timed out")
    if err:
        raise err[0]
    return box[0] if box else None


def _block_rms(block: np.ndarray) -> float:
    audio = _pcm_float(block)
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


def _boost_pcm(audio: np.ndarray, config: Config) -> np.ndarray:
    """Raise quiet speech to a Whisper-friendly peak without clipping."""
    policy = mic_policy(config)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak < 2e-5:
        return audio
    # Already loud enough — boosting distorts Silero/Whisper on trimmed clips.
    if peak > 0.15:
        return audio
    gain = min(policy.boost_peak / peak, policy.boost_max_gain)
    if gain <= 1.05:
        return audio
    return np.clip(audio * gain, -1.0, 1.0).astype(np.float32)


def min_speech_blocks(*, wake: bool, follow_up: bool) -> int:
    """Minimum voiced blocks before we treat an utterance as real speech."""
    if wake and not follow_up:
        return 1
    return 2


class MicSession:
    """Keep a mic stream, but follow the current Windows default input."""

    def __init__(self) -> None:
        self._threshold: float | None = None
        self._stream = None
        self._blocksize = 0
        self._block_seconds = 0.15
        self._sample_rate = 0
        self._device_key: tuple[int, str] | None = None
        self._last_host_refresh = 0.0
        self._last_calibrate_at = 0.0
        self._calibrate_device: int | None = None
        self._channel_override: int | None = None
        # Intel/WASAPI InputStream often reads zeros; sd.rec works there.
        # USB headsets hang or go silent if we start a new sd.rec every block.
        self._use_rec = sys.platform == "win32"

    def precalibrate(self, config: Config) -> None:
        """Set threshold once at startup so the first listen is not blocked by live calibrate."""
        key = bootstrap_input_device(config)
        self._device_key = key
        self._ensure(config)
        if self._threshold is None or self._calibrate_device != key[0]:
            self._calibrate(config, key[0])

    def close(self) -> None:
        if self._stream is None:
            return
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            pass
        self._stream = None

    def _open_kwargs(self, sample_rate: int, blocksize: int, device: int) -> dict:
        import sounddevice as sd

        kwargs: dict = {
            "samplerate": sample_rate,
            "channels": 1,
            "dtype": "float32",
            "blocksize": blocksize,
        }
        if device >= 0:
            kwargs["device"] = device
        try:
            info = sd.query_devices(device if device >= 0 else None, "input")
            api = sd.query_hostapis(int(info["hostapi"]))["name"]
            native = int(info.get("max_input_channels") or 1)
            kwargs["channels"] = min(max(native, 1), 4) if "WASAPI" in str(api) else 1
            if "WASAPI" in str(api):
                kwargs["extra_settings"] = sd.WasapiSettings(auto_convert=True)
        except Exception:
            pass
        return kwargs

    def _calibrate(self, config: Config, device: int) -> None:
        import sounddevice as sd

        sample_rate = config.sample_rate
        rec_kwargs = _input_rec_kwargs(sample_rate, device)
        try:
            noise = sd.rec(int(sample_rate * 0.22), **rec_kwargs)
            sd.wait()
        except Exception as exc:
            if _is_invalid_device_error(exc):
                mark_input_device_dead(device, self._device_key[1] if self._device_key else "")
            raise
        floor = _block_rms(noise)
        if not np.isfinite(floor):
            mark_input_device_dead(device)
            raise RuntimeError(f"Error opening InputStream: Invalid device (NaN floor on {device})")
        name = _device_name_for(self._device_key, device)
        quiet = _use_quiet_mic_tuning(config, name)
        plug = _is_plug_in_mic(name)
        if quiet:
            # Laptop array / Realtek built-in — very low ADC floors.
            multiplier = 1.15
            min_floor = 0.00025
            effective_floor = min(floor, 0.0007)
            max_cap = 0.00075
        elif plug:
            # USB/headset even when quiet_mic_mode=True in yaml.
            multiplier = 1.85
            min_floor = 0.0045
            effective_floor = min(floor, 0.01)
            max_cap = 0.014
        else:
            multiplier = mic_policy(config).calibrate_multiplier
            min_floor = 0.0028
            effective_floor = min(floor, 0.0045)
            max_cap = 0.0070
        self._threshold = min(max(effective_floor * multiplier, min_floor), max_cap)
        if not np.isfinite(self._threshold):
            mark_input_device_dead(device)
            raise RuntimeError(f"Error opening InputStream: Invalid device (NaN floor on {device})")
        self._sample_rate = sample_rate
        self._block_seconds = max(config.mic_block_seconds, 0.08)
        self._blocksize = max(int(sample_rate * self._block_seconds), 1)
        self._last_calibrate_at = time.monotonic()
        self._calibrate_device = device
        # #region agent log
        from aspin.dbg import session_debug

        session_debug(
            "H1",
            "aspin/voice.py:_calibrate",
            "mic calibrated",
            {
                "device": device,
                "device_name": name,
                "floor": round(floor, 6),
                "threshold": round(float(self._threshold), 6),
                "multiplier": multiplier,
                "quiet": quiet,
                "plug": plug,
            },
        )
        # #endregion

    def _ensure(self, config: Config, *, force_host: bool = False) -> None:
        import sounddevice as sd

        if force_host:
            self.close()
            refresh_audio_host()
            self._last_host_refresh = time.monotonic()
            self._device_key = None
            self._threshold = None

        key = resolve_input_device(config)
        sample_rate = config.sample_rate
        block_seconds = max(config.mic_block_seconds, 0.08)
        want_rec = _prefer_rec_backend(key[1])
        backend_changed = want_rec != self._use_rec
        if backend_changed:
            self.close()
            self._use_rec = want_rec
        switched = (
            backend_changed
            or key != self._device_key
            or self._sample_rate != sample_rate
            or abs(self._block_seconds - block_seconds) > 1e-6
        )
        if switched:
            self.close()
            if self._device_key is not None and key != self._device_key:
                log(f"Mic switched to {key[1]}")
                if int(config.mic_device) < 0 and _PINNED_DEVICE is None:
                    refresh_audio_host()
                    key = resolve_input_device(config)
            self._device_key = key
            self._threshold = None

        if self._threshold is None:
            try:
                self._calibrate(config, key[0])
            except Exception as exc:
                if not _is_invalid_device_error(exc):
                    raise
                fallback = _pick_capture_device(exclude={int(key[0])})
                if fallback is None:
                    raise VoiceError(
                        "Walang valid na mic. Check Windows sound input, tapos retry."
                    ) from exc
                log(f"Mic invalid ({key[1]}) — switching to {fallback[1]} ({fallback[0]})")
                pin_input_device(fallback)
                self._device_key = fallback
                emit_mic(config)
                self._calibrate(config, fallback[0])
                key = fallback

        if self._use_rec:
            return

        if self._stream is None:
            kwargs = self._open_kwargs(sample_rate, self._blocksize, key[0])
            try:
                self._stream = sd.InputStream(**kwargs)
                self._stream.start()
            except Exception as exc:
                if not _is_invalid_device_error(exc):
                    raise
                fallback = _pick_capture_device(exclude={int(key[0])})
                if fallback is None:
                    raise VoiceError(
                        "Walang valid na mic. Check Windows sound input, tapos retry."
                    ) from exc
                log(f"Mic invalid ({key[1]}) — switching to {fallback[1]}")
                pin_input_device(fallback)
                self._device_key = fallback
                emit_mic(config)
                self._calibrate(config, fallback[0])
                kwargs = self._open_kwargs(sample_rate, self._blocksize, fallback[0])
                self._stream = sd.InputStream(**kwargs)
                self._stream.start()
            self._prime_stream(blocks=8)

    def _read_block(self, device: int) -> np.ndarray:
        """Read one audio block — sd.rec on Windows, InputStream elsewhere."""
        timeout = max(self._block_seconds, 0.08) + 1.2
        silence = np.zeros((max(self._blocksize, 1), 1), dtype=np.float32)
        if self._use_rec:
            rec_kwargs = _input_rec_kwargs(
                self._sample_rate, device, channels=self._channel_override
            )

            def _do_rec() -> np.ndarray:
                import sounddevice as sd

                block = sd.rec(self._blocksize, **rec_kwargs)
                sd.wait()
                return block

            try:
                block = _call_with_timeout(timeout, _do_rec)
            except TimeoutError:
                log("Mic read timed out — USB rec hung")
                try:
                    import sounddevice as sd

                    sd.stop()
                except Exception:
                    pass
                return silence
            if block is None:
                return silence
            if block.ndim == 1:
                return block.reshape(-1, 1)
            return block
        assert self._stream is not None

        def _do_read() -> np.ndarray:
            block, _overflowed = self._stream.read(self._blocksize)
            return block

        try:
            block = _call_with_timeout(timeout, _do_read)
        except TimeoutError:
            log("Mic stream timed out")
            return silence
        return silence if block is None else block

    def _prime_stream(self, *, blocks: int = 8) -> float:
        """Discard cold-start blocks — Intel/WASAPI streams often read near-zero at first."""
        if self._stream is None:
            return 0.0
        peak = 0.0
        for _ in range(max(blocks, 1)):
            try:
                block, _overflowed = self._stream.read(self._blocksize)
                peak = max(peak, _block_rms(block))
            except Exception:
                break
        return peak

    def _gather(
        self, config: Config, *, wake: bool, follow_up: bool = False
    ) -> tuple[list[np.ndarray], bool, int, float]:
        from aspin.hotkeys import is_stopped

        assert self._threshold is not None
        assert self._device_key is not None
        device = self._device_key[0]
        idle_seconds = config.wake_idle_seconds if (wake or follow_up) else config.max_record_seconds
        if wake:
            end_silence = max(config.wake_silence_seconds, 0.22)
        elif follow_up:
            end_silence = max(config.silence_seconds, 0.22)
        else:
            end_silence = config.silence_seconds
        block_seconds = max(config.mic_block_seconds, 0.08)
        max_blocks = max(int(config.max_record_seconds / block_seconds), 4)
        idle_blocks = max(int(idle_seconds / block_seconds), 2)
        silence_needed = max(int(end_silence / block_seconds), 1)
        min_speech = min_speech_blocks(wake=wake, follow_up=follow_up)
        # Don't cut mid-Taglish — need a bit of speech before early end is allowed.
        min_wake_blocks = (
            max(int(0.28 / block_seconds), min_speech) if (wake or follow_up) else 0
        )
        threshold = float(self._threshold)
        name = self._device_key[1] if self._device_key else ""
        quiet = _use_quiet_mic_tuning(config, name)
        plug = _is_plug_in_mic(name)
        if plug:
            # USB/headset: ambient must not count as endless speech (max_record 20s).
            threshold = max(threshold, 0.008)
            speech_off = max(threshold * 0.55, 0.004)
            soft_voice = min(max(threshold * 0.4, 0.003), speech_off * 0.85)
            self._threshold = threshold
        elif quiet:
            # Built-in array: hear soft speech; end when peak falls, not ambient hiss.
            speech_off = max(threshold * 0.26, 0.00012)
            soft_voice = max(threshold * 0.30, 0.0001)
        else:
            speech_off = threshold * 0.32
            soft_voice = threshold * 0.45
        flush_blocks = 0 if (wake or follow_up or self._use_rec) else (1 if config.presentation_mode else 2)

        if self._use_rec:
            for _ in range(3):
                try:
                    self._read_block(device)
                except Exception:
                    break
        elif flush_blocks:
            for _ in range(flush_blocks):
                try:
                    self._stream.read(self._blocksize)
                except Exception:
                    self.close()
                    self._ensure(config, force_host=True)
                    break

        frames: list[np.ndarray] = []
        heard_voice = False
        silent_blocks = 0
        speech_blocks = 0
        idle_ticks = 0
        max_rms = 0.0
        wake_extend_grace = 0

        for _ in range(max_blocks):
            if is_stopped() or listen_cancelled():
                if listen_cancelled():
                    raise IdleListen("cancelled")
                raise VoiceError("Stopped.")
            try:
                block = self._read_block(device)
            except Exception:
                if self._use_rec:
                    raise
                self.close()
                self._ensure(config, force_host=True)
                assert self._stream is not None
                block, _overflowed = self._stream.read(self._blocksize)
            frames.append(block.copy())
            if len(frames) > max_blocks:
                frames.pop(0)
            level = _block_rms(block)
            max_rms = max(max_rms, level)
            # After a real peak, ambient must not count as more speech.
            speak_gate = threshold
            peak_ready = max(threshold * (3.0 if quiet else 4.0), 0.008 if quiet else 0.015)
            if heard_voice and max_rms >= peak_ready:
                speak_gate = max(threshold, max_rms * (0.16 if quiet else 0.22))
            if level >= speak_gate:
                if not heard_voice:
                    silent_blocks = 0
                elif silent_blocks > 0:
                    wake_extend_grace = 0
                heard_voice = True
                speech_blocks += 1
                silent_blocks = 0
                idle_ticks = 0
            elif heard_voice:
                # End relative to how loud this utterance was — ambient must not
                # keep resetting the silence counter after the user stops.
                off = speech_off
                if max_rms > threshold:
                    off = max(speech_off, max_rms * (0.09 if quiet else 0.12))
                if quiet and level >= soft_voice and level >= off:
                    # Soft array speech continues below the hard speak_gate.
                    speech_blocks += 1
                    silent_blocks = 0
                    idle_ticks = 0
                elif level >= off:
                    silent_blocks = 0
                else:
                    silent_blocks += 1
                    if silent_blocks >= silence_needed and speech_blocks >= min_speech:
                        # Brief mid-phrase dips only — not a long pad after stop.
                        if min_wake_blocks and speech_blocks < min_wake_blocks:
                            if wake_extend_grace < 2:
                                wake_extend_grace += 1
                                silent_blocks = max(0, silence_needed - 1)
                            else:
                                break
                        else:
                            break
            else:
                idle_ticks += 1
                # Laptop mics often sit below threshold but above noise — still count as speech.
                if level >= soft_voice:
                    idle_ticks = max(0, idle_ticks - 2)
                    heard_voice = True
                    speech_blocks += 1
                    silent_blocks = 0
                elif level >= threshold * 0.55:
                    idle_ticks = max(0, idle_ticks - 1)
                if not heard_voice and idle_ticks > 0 and idle_ticks % 8 == 0:
                    emit(
                        "will_do",
                        text=f"listening  rms {max_rms:.4f}",
                        sticky=False,
                    )
                if not heard_voice and idle_ticks >= 8 and max_rms < _DEAD_MIC_RMS:
                    break
                if idle_ticks >= idle_blocks:
                    break
        # #region agent log
        from aspin.dbg import session_debug

        session_debug(
            "H3",
            "aspin/voice.py:_gather",
            "gather finished",
            {
                "wake": wake,
                "follow_up": follow_up,
                "heard_voice": heard_voice,
                "speech_blocks": speech_blocks,
                "min_speech": min_speech,
                "max_rms": round(max_rms, 6),
                "threshold": round(threshold, 6),
                "soft_voice": round(soft_voice, 6),
                "idle_ticks": idle_ticks,
                "idle_blocks": idle_blocks,
                "silent_blocks": silent_blocks,
                "silence_needed": silence_needed,
                "frame_count": len(frames),
            },
        )
        # #endregion
        return frames, heard_voice, speech_blocks, max_rms

    def _wait_mic_cooldown(self, config: Config) -> None:
        from aspin.tts import is_speaking, seconds_since_speech, stop_speech

        policy = mic_policy(config)
        # Always-listen: do not block the next command on TTS ack — talk over it.
        if config.always_listen:
            if is_speaking():
                stop_speech()
            wait = min(policy.mic_cooldown_seconds, 0.08) - seconds_since_speech()
            if wait > 0:
                time.sleep(wait)
            return
        while is_speaking():
            time.sleep(0.05)
        wait = policy.mic_cooldown_seconds - seconds_since_speech()
        if wait > 0:
            time.sleep(wait)

    def _flush_after_tts(self, config: Config) -> None:
        from aspin.tts import seconds_since_speech

        if self._use_rec:
            return
        policy = mic_policy(config)
        if self._stream is None or seconds_since_speech() > policy.mic_cooldown_seconds:
            return
        for _ in range(3):
            try:
                self._stream.read(self._blocksize)
            except Exception:
                break

    def capture(self, config: Config, *, wake: bool, follow_up: bool = False) -> Path:
        from aspin.tts import seconds_since_speech

        global _LAST_USB_HOST_REFRESH

        promoted = _promote_usb_over_intel(refresh=False)
        if promoted is None and _PINNED_DEVICE is not None and _is_intel_sst(_PINNED_DEVICE[1]):
            now = time.monotonic()
            if now - _LAST_USB_HOST_REFRESH >= 12.0:
                _LAST_USB_HOST_REFRESH = now
                promoted = _promote_usb_over_intel(refresh=True)
        if promoted is not None:
            emit_mic(config)

        self._ensure(config)
        self._wait_mic_cooldown(config)
        self._flush_after_tts(config)
        policy = mic_policy(config)
        recent_tts = seconds_since_speech() < 1.2
        key = resolve_input_device(config)
        device_changed = self._calibrate_device is not None and self._calibrate_device != key[0]
        interval = policy.recalibrate_interval_seconds
        stale = (
            policy.recalibrate_each_capture
            or (
                interval > 0
                and (
                    self._last_calibrate_at <= 0
                    or (time.monotonic() - self._last_calibrate_at) >= interval
                )
            )
        )
        if (stale or device_changed) and not recent_tts:
            self._threshold = None
            try:
                self._calibrate(config, key[0])
            except Exception as exc:
                if not _is_invalid_device_error(exc):
                    raise
                fallback = _pick_capture_device(exclude={int(key[0])})
                if fallback is None:
                    raise VoiceError(
                        "Walang valid na mic. Check Windows sound input, tapos retry."
                    ) from exc
                log(f"Mic invalid ({key[1]}) — switching to {fallback[1]}")
                pin_input_device(fallback)
                self._device_key = fallback
                emit_mic(config)
                self._calibrate(config, fallback[0])
                key = fallback
        elif self._threshold is None:
            self._calibrate(config, key[0])
        elif stale and recent_tts:
            # Skip noisy recalibrate right after TTS — it often desensitizes the mic.
            pass
        if not wake and not follow_up:
            log("Go ahead — English or Tagalog, okay lang. Tatahimik ako kapag tumigil ka.")

        # #region agent log
        from aspin.dbg import session_debug

        session_debug(
            "H4",
            "aspin/voice.py:capture",
            "capture start",
            {
                "wake": wake,
                "follow_up": follow_up,
                "device": key[1],
                "device_index": key[0],
                "threshold": round(float(self._threshold or 0), 6),
                "stale": stale,
                "recent_tts": recent_tts,
                "seconds_since_speech": round(seconds_since_speech(), 3),
                "wake_idle_seconds": config.wake_idle_seconds,
                "wake_silence_seconds": config.wake_silence_seconds,
                "capture_backend": "rec" if self._use_rec else "stream",
            },
        )
        # #endregion

        t0 = time.perf_counter()
        frames, heard_voice, speech_blocks, max_rms = self._gather(
            config, wake=wake, follow_up=follow_up
        )
        if (
            max_rms < 1e-6
            and self._use_rec
            and self._channel_override != 1
            and not _is_intel_sst((self._device_key or key)[1])
        ):
            log("Mic all-zero — retrying capture with 1 channel")
            self._channel_override = 1
            frames, heard_voice, speech_blocks, max_rms = self._gather(
                config, wake=wake, follow_up=follow_up
            )
        if max_rms < 1e-6:
            current = self._device_key or key
            twin = _best_host_twin(current[0], current[1])
            if twin is not None and int(twin[0]) != int(current[0]):
                log(f"Mic all-zero — retrying {twin[1]} ({twin[0]})")
                pin_input_device(twin)
                self._device_key = twin
                self._channel_override = None
                emit_mic(config)
                self._threshold = None
                try:
                    self._calibrate(config, twin[0])
                    frames, heard_voice, speech_blocks, max_rms = self._gather(
                        config, wake=wake, follow_up=follow_up
                    )
                except Exception:
                    pass
            elif int(config.mic_device) < 0:
                log("Mic all-zero — retrying Windows default input")
                fallback = (-1, "Windows default")
                if int(current[0]) != -1:
                    pin_input_device(fallback)
                    self._device_key = fallback
                    emit_mic(config)
                    self._threshold = None
                    try:
                        self._calibrate(config, -1)
                        frames, heard_voice, speech_blocks, max_rms = self._gather(
                            config, wake=wake, follow_up=follow_up
                        )
                    except Exception:
                        pass
        if max_rms < _DEAD_MIC_RMS and not heard_voice:
            dead_idx = self._device_key[0] if self._device_key else key[0]
            mark_input_device_dead(dead_idx)
            fallback = _pick_capture_device(exclude={int(dead_idx)}) or default_input_key()
            if fallback is not None and int(fallback[0]) != int(dead_idx):
                log(f"Mic quiet on {key[1]} — switching to {fallback[1]}...")
                # #region agent log
                from aspin.dbg import session_debug

                session_debug(
                    "H2",
                    "aspin/voice.py:capture",
                    "device fallback retry",
                    {
                        "max_rms": round(max_rms, 6),
                        "from_device": key[1],
                        "to_device": fallback[1],
                    },
                )
                # #endregion
                self._device_key = fallback
                pin_input_device(fallback)
                emit_mic(config)
                self._threshold = None
                self._calibrate(config, fallback[0])
                frames, heard_voice, speech_blocks, max_rms = self._gather(
                    config, wake=wake, follow_up=follow_up
                )
            elif not self._use_rec:
                log("Mic quiet — warming stream...")
                self.close()
                self._stream = None
                self._ensure(config)
                self._prime_stream(blocks=12)
                frames, heard_voice, speech_blocks, max_rms = self._gather(
                    config, wake=wake, follow_up=follow_up
                )

        min_speech = min_speech_blocks(wake=wake, follow_up=follow_up)
        if not heard_voice or speech_blocks < min_speech:
            # One retry with a softer gate — common on Intel array mics.
            mic_name = (self._device_key or key)[1]
            quiet = _use_quiet_mic_tuning(config, mic_name)
            soft_gate = 0.35 if quiet else 0.50
            soft_floor = 0.00005 if quiet else 0.00008
            if (wake or follow_up) and (
                max_rms >= (self._threshold or 0.01) * soft_gate or max_rms >= soft_floor
            ):
                old = self._threshold
                min_retry = 0.00018 if quiet else 0.0012
                self._threshold = max((self._threshold or 0.01) * 0.55, min_retry)
                log(
                    f"soft-mic retry: max_rms={max_rms:.4f} "
                    f"threshold {old:.4f} -> {self._threshold:.4f}"
                )
                frames, heard_voice, speech_blocks, max_rms = self._gather(
                    config, wake=wake, follow_up=follow_up
                )
                if not heard_voice or speech_blocks < min_speech:
                    self._threshold = old
            if not heard_voice or speech_blocks < min_speech:
                if wake or follow_up:
                    log(
                        f"idle: max_rms={max_rms:.4f} threshold={(self._threshold or 0):.4f} "
                        f"speech_blocks={speech_blocks}"
                    )
                    # #region agent log
                    from aspin.dbg import session_debug

                    session_debug(
                        "H1",
                        "aspin/voice.py:capture",
                        "raising IdleListen",
                        {
                            "heard_voice": heard_voice,
                            "speech_blocks": speech_blocks,
                            "min_speech": min_speech,
                            "max_rms": round(max_rms, 6),
                            "threshold": round(float(self._threshold or 0), 6),
                            "soft_retry_attempted": max_rms
                            >= (self._threshold or 0.01) * soft_gate,
                        },
                    )
                    # #endregion
                    raise IdleListen("idle", max_rms=max_rms)
                raise VoiceError("Wala akong narinig. Try again, closer to the mic.")

        assert self._threshold is not None
        quiet = _use_quiet_mic_tuning(config, (self._device_key or key)[1])
        start_gate = self._threshold * (0.42 if quiet else 1.0)
        end_gate = self._threshold * (0.38 if quiet else 0.55)
        start = 0
        for index, block in enumerate(frames):
            if _block_rms(block) >= start_gate:
                start = max(index - 4, 0)
                break
        end = len(frames)
        trailing = 0
        pad_seconds = 0.08 if (wake or follow_up) else 0.08
        pad = max(int(pad_seconds / max(self._block_seconds, 0.08)), 1)
        for index in range(len(frames) - 1, start, -1):
            if _block_rms(frames[index]) >= end_gate:
                end = min(index + 1 + pad, len(frames))
                break
            trailing += 1
            if trailing > 12:
                break
        audio = np.concatenate(frames[start:end], axis=0)
        pcm = _boost_pcm(np.clip(audio, -1.0, 1.0), config)
        pcm_i16 = (pcm * 32767).astype(np.int16)

        if config.save_audio_artifacts:
            audio_dir = config.log_dir / "audio"
            audio_dir.mkdir(parents=True, exist_ok=True)
            path = audio_dir / f"utterance-{time.time_ns()}-{uuid.uuid4().hex[:8]}.wav"
        else:
            handle, temp_name = tempfile.mkstemp(suffix=".wav", prefix="cast-utterance-")
            os.close(handle)
            path = Path(temp_name)
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(config.sample_rate)
            handle.writeframes(pcm_i16.tobytes())
        if config.save_audio_artifacts:
            touch_artifact(path)
        log_ms("capture", int((time.perf_counter() - t0) * 1000))
        if self._device_key is not None:
            pin_input_device(self._device_key)
        wav_seconds = len(pcm_i16) / float(config.sample_rate)
        if wav_seconds < 0.8 and (wake or follow_up):
            log(f"short clip {wav_seconds:.2f}s — speak a bit longer next time")
        # #region agent log
        from aspin.dbg import session_debug

        session_debug(
            "H5",
            "aspin/voice.py:capture",
            "capture success",
            {
                "wav_seconds": round(len(pcm_i16) / float(config.sample_rate), 3),
                "speech_blocks": speech_blocks,
                "max_rms": round(max_rms, 6),
                "threshold": round(float(self._threshold or 0), 6),
            },
        )
        # #endregion
        return path


def reset_mic_session() -> None:
    """Drop pinned device and mic stream after HUD mic switch."""
    global _MIC
    if _MIC is not None:
        _MIC.close()
        _MIC = None
    reset_input_device_state()
    refresh_audio_host()


def cleanup_utterance_wav(config: Config, wav_path: Path | None) -> None:
    if wav_path is None or config.save_audio_artifacts:
        return
    try:
        wav_path.unlink(missing_ok=True)
    except OSError:
        pass


def prepare_phone_wav(wav_path: Path) -> Path:
    """Peak-normalize a phone-uploaded WAV so quiet mics still hit Whisper cleanly."""
    try:
        import numpy as np
    except ImportError:
        return wav_path
    try:
        with wave.open(str(wav_path), "rb") as handle:
            channels = handle.getnchannels()
            sampwidth = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.readframes(handle.getnframes())
        if sampwidth != 2 or not frames:
            return wav_path
        pcm = np.frombuffer(frames, dtype=np.int16)
        if channels > 1:
            pcm = pcm.reshape(-1, channels).mean(axis=1).astype(np.int16)
        peak = int(np.max(np.abs(pcm))) if pcm.size else 0
        if peak < 200:
            return wav_path
        target = 28000
        if peak >= target:
            return wav_path
        gain = target / float(peak)
        boosted = np.clip(pcm.astype(np.float32) * gain, -32768, 32767).astype(np.int16)
        out = wav_path.with_name(wav_path.stem + "-norm.wav")
        with wave.open(str(out), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(boosted.tobytes())
        return out
    except Exception as exc:  # noqa: BLE001
        log(f"phone wav normalize skipped: {exc}")
        return wav_path


def warmup(config: Config) -> None:
    _get_whisper(config)


def warmup_transcribe(config: Config) -> None:
    """One dummy transcribe so the first live command is not a cold start."""
    warmup(config)
    sample_rate = config.sample_rate
    samples = np.zeros(int(sample_rate * 0.5), dtype=np.int16)
    samples[100:300] = 800
    audio_dir = config.log_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    path = audio_dir / "warmup.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(samples.tobytes())
    try:
        transcribe_wav(config, path)
    except VoiceError:
        pass


def _mic() -> MicSession:
    global _MIC
    if _MIC is None:
        _MIC = MicSession()
    return _MIC


def precalibrate_mic(config: Config) -> None:
    """Calibrate mic threshold before the first live listen."""
    _mic().precalibrate(config)


def record_utterance(config: Config, *, wake: bool = False, follow_up: bool = False) -> Path:
    try:
        import sounddevice as sd  # noqa: F401
    except ImportError as exc:
        raise VoiceError(
            "Need sounddevice for the mic. Run: py -m pip install sounddevice numpy"
        ) from exc
    return _mic().capture(config, wake=wake, follow_up=follow_up)


def transcribe_wav(
    config: Config, wav_path: Path, *, follow_up: bool = False, accurate: bool = False
) -> Transcript:
    t0 = time.perf_counter()
    with _TRANSCRIBE_LOCK:
        packed = _transcribe_faster_whisper(
            config, wav_path, follow_up=follow_up, accurate=accurate
        )
        if packed is None:
            fallback = _transcribe_openai_whisper(config, wav_path, follow_up=follow_up)
            packed = (fallback, 0.0, 0.0) if fallback else None
        if packed is None:
            raise VoiceError(
                "No local STT. Install: py -m pip install faster-whisper. Offline only."
            )
        text, avg_logprob, no_speech = packed

        if not (text or "").strip():
            log(
                f"STT empty pass-1: logprob={avg_logprob:.2f} "
                f"no_speech={no_speech:.2f} vad_filter=False"
            )
            # Weak/quiet speech — still try one empty retry (0.95 = near-true silence only).
            if no_speech < 0.95 or not config.action_fast_mode or accurate:
                retry_packed = _transcribe_faster_whisper_empty_retry(
                    config, wav_path, follow_up=follow_up, accurate=accurate
                )
                if retry_packed and (retry_packed[0] or "").strip():
                    text, avg_logprob, no_speech = retry_packed
                    log(f"STT empty retry recovered: {text!r}")

        # Retry with higher beam if first pass looks weak but not empty.
        # Skip when the first pass already has a clear command — beam 4–5
        # roughly doubles STT latency for "CAST open Spotify" on quiet mics.
        cleaned_preview = cleanup_transcript(text)
        command_shape = has_wake_word(text) or has_clear_command(cleaned_preview)
        no_speech_ceiling = 0.85 if command_shape else 0.6
        if (
            text
            and not command_shape
            and avg_logprob < -0.72
            and no_speech < no_speech_ceiling
            and int(config.whisper_beam_size) < 5
            and (not follow_up or accurate)
        ):
            retry_packed = _transcribe_faster_whisper_retry(config, wav_path)
            if retry_packed and retry_packed[1] > avg_logprob:
                text, avg_logprob, no_speech = retry_packed
                log(f"STT retry improved logprob to {avg_logprob:.2f}")

    log_ms("stt", int((time.perf_counter() - t0) * 1000))
    raw = (text or "").strip()
    log(f"STT heard: raw={raw!r} logprob={avg_logprob:.2f} no_speech={no_speech:.2f}")
    cleaned = cleanup_transcript(raw)
    if not raw:
        log(f"STT empty: logprob={avg_logprob:.2f} no_speech={no_speech:.2f}")
        raise VoiceError("Hindi ko na-catch. Ulitin mo.", partial=raw)
    if not cleaned:
        if has_wake_word(raw):
            log(f"STT wake-only: raw={raw!r}")
            return Transcript(
                raw=raw,
                cleaned="",
                avg_logprob=avg_logprob,
                no_speech=no_speech,
            )
        log(f"STT empty: logprob={avg_logprob:.2f} no_speech={no_speech:.2f}")
        raise VoiceError("Hindi ko na-catch. Ulitin mo.", partial=raw)
    policy = mic_policy(config)
    command_like = not is_likely_garbage(raw)
    if not command_like:
        if has_wake_word(raw) or has_clear_command(cleaned):
            log(
                f"accept command shape: logprob={avg_logprob:.2f} "
                f"no_speech={no_speech:.2f} text={raw!r}"
            )
            command_like = True
        elif policy.quiet and avg_logprob > -1.20 and len(cleaned) >= 3:
            log(
                f"quiet-mic accept borderline: logprob={avg_logprob:.2f} "
                f"no_speech={no_speech:.2f} text={raw!r}"
            )
            command_like = True
        elif no_speech >= min(0.94, policy.no_speech_threshold + 0.30) or avg_logprob <= -1.25:
            log(f"STT reject: raw={raw!r} logprob={avg_logprob:.2f} no_speech={no_speech:.2f}")
            raise VoiceError("Hindi ko na-catch. Ulitin mo.", partial=raw)
        else:
            log(
                f"STT accept borderline: logprob={avg_logprob:.2f} "
                f"no_speech={no_speech:.2f} text={raw!r}"
            )
            command_like = True
    return Transcript(raw=raw, cleaned=cleaned, avg_logprob=avg_logprob, no_speech=no_speech)


def _reset_whisper_cache() -> None:
    global _WHISPER_MODEL, _WHISPER_NAME, _WHISPER_RUNTIME
    _WHISPER_MODEL = None
    _WHISPER_NAME = None
    _WHISPER_RUNTIME = None


def _cuda_bin_dirs() -> list[Path]:
    dirs: list[Path] = []
    seen: set[str] = set()

    def _add(path: Path) -> None:
        resolved = path.resolve()
        key = str(resolved).lower()
        if key in seen or not resolved.is_dir():
            return
        seen.add(key)
        dirs.append(resolved)

    import importlib.util

    for pkg in ("nvidia.cublas", "nvidia.cuda_runtime", "nvidia.cuda_nvrtc", "nvidia.cudnn"):
        spec = importlib.util.find_spec(pkg)
        locations = getattr(spec, "submodule_search_locations", None) if spec else None
        if not locations:
            continue
        for loc in locations:
            _add(Path(loc) / "bin")
            _add(Path(loc))
    try:
        import ctranslate2

        _add(Path(ctranslate2.__file__).resolve().parent)
    except Exception:
        pass
    for key in ("CUDA_PATH", "CUDA_HOME"):
        raw = os.environ.get(key)
        if raw:
            _add(Path(raw) / "bin")
    toolkit = Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA")
    if toolkit.is_dir():
        for child in sorted(toolkit.glob("v*"), reverse=True):
            _add(child / "bin")
            break
    return dirs


def _prepare_cuda_dlls() -> list[Path]:
    global _CUDA_DLL_DIRS
    if _CUDA_DLL_DIRS is not None:
        return _CUDA_DLL_DIRS
    dirs = _cuda_bin_dirs()
    if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
        for folder in dirs:
            try:
                os.add_dll_directory(str(folder))
            except (FileNotFoundError, OSError):
                continue
    if dirs:
        prefix = os.pathsep.join(str(folder) for folder in dirs)
        os.environ["PATH"] = prefix + os.pathsep + os.environ.get("PATH", "")
    _CUDA_DLL_DIRS = dirs
    return dirs


def _cuda_libs_available() -> bool:
    _prepare_cuda_dlls()
    if sys.platform == "win32":
        import ctypes

        for name in ("cublas64_12.dll", "cublas64_11.dll", "cublas64_10.dll"):
            try:
                ctypes.WinDLL(name)
                return True
            except OSError:
                continue
        return False
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _cuda_usable() -> bool:
    global _CUDA_DISABLED
    if _CUDA_DISABLED:
        return False
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() <= 0:
            return False
    except Exception:
        return False
    if _cuda_libs_available():
        return True
    log(
        "GPU detected pero kulang ang CUDA/cuBLAS — i-install: "
        "py -m pip install nvidia-cublas-cu12 nvidia-cuda-runtime-cu12"
    )
    return False


def _resolve_whisper_runtime(config: Config) -> tuple[str, str]:
    device = (config.whisper_device or "auto").lower()
    if device == "cpu":
        return "cpu", "int8"
    if device == "cuda":
        if _cuda_usable():
            return "cuda", "float16"
        log("whisper_device=cuda pero hindi available ang CUDA — gagamit ang CPU.")
        return "cpu", "int8"
    if _cuda_usable():
        return "cuda", "float16"
    return "cpu", "int8"


def _load_whisper_model(config: Config, *, device: str, compute_type: str):
    from faster_whisper import WhisperModel

    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    with contextlib.redirect_stdout(sys.stderr):
        return WhisperModel(config.whisper_model, device=device, compute_type=compute_type)


def _get_whisper(config: Config):
    global _WHISPER_MODEL, _WHISPER_NAME, _WHISPER_RUNTIME, _CUDA_DISABLED
    runtime = _resolve_whisper_runtime(config)
    if (
        _WHISPER_MODEL is not None
        and _WHISPER_NAME == config.whisper_model
        and _WHISPER_RUNTIME == runtime
    ):
        return _WHISPER_MODEL
    try:
        from faster_whisper import WhisperModel  # noqa: F401
    except ImportError:
        return None

    _reset_whisper_cache()
    device, compute_type = runtime
    log(f"Loading local voice model '{config.whisper_model}' on {device} (first run may download)...")
    try:
        _WHISPER_MODEL = _load_whisper_model(config, device=device, compute_type=compute_type)
    except Exception as exc:
        if device != "cpu":
            log(f"GPU voice model failed ({exc}); falling back to CPU.")
            _CUDA_DISABLED = True
            device, compute_type = "cpu", "int8"
            _WHISPER_MODEL = _load_whisper_model(config, device=device, compute_type=compute_type)
        else:
            raise
    _WHISPER_NAME = config.whisper_model
    _WHISPER_RUNTIME = (device, compute_type)
    log(f"Voice model '{config.whisper_model}' ready on {device}/{compute_type}.")
    return _WHISPER_MODEL


def _is_cuda_runtime_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(token in text for token in ("cublas", "cuda", "cudnn", "gpu"))


def _transcribe_kwargs(config: Config, *, follow_up: bool = False, accurate: bool = False) -> dict:
    from aspin.config import runtime_policy

    runtime = runtime_policy(config)
    stt = mic_policy(config)
    # Include Q&A — "commands only" prompt made Whisper garble "ano ang black hole".
    prompt = (
        "Taglish CAST. Commands: open Spotify, buksan notepad, isara Chrome. "
        "Questions: ano ang black hole, what is RAM. Keep exact words. No invented repeats."
    )
    hotwords = (
        "CAST Aspin Spotify notepad terminal Chrome Edge calculator Explorer "
        "buksan isara open close quit play pause next "
        "ano ang black hole RAM wifi"
    )
    # Phone remote / accurate path: do not cap beam for speed (presentation/fast modes).
    if accurate:
        beam = max(int(config.whisper_beam_size), 3)
    elif runtime.action_fast or bool(runtime.qa_fast_stt and follow_up) or runtime.presentation:
        # Fast path: beam up to 2 — beam 1 was cutting Taglish accuracy too hard.
        beam = min(max(int(config.whisper_beam_size), 1), 2)
    else:
        beam = max(int(config.whisper_beam_size), 1)
    kwargs: dict = {
        "beam_size": beam,
        "best_of": 1,
        "temperature": 0.0,
        # Capture already RMS-trims utterances — Silero VAD often drops short clips.
        "vad_filter": False,
        "task": "transcribe",
        "condition_on_previous_text": False,
        "initial_prompt": prompt,
        "hotwords": hotwords,
        "no_speech_threshold": stt.no_speech_threshold,
        "compression_ratio_threshold": 2.4,
    }
    if config.whisper_language:
        kwargs["language"] = config.whisper_language
    return kwargs


def _run_transcribe(model, wav_path: Path, kwargs: dict):
    try:
        segments, _info = model.transcribe(str(wav_path), without_timestamps=True, **kwargs)
    except (TypeError, ValueError, RuntimeError) as exc:
        fallback = dict(kwargs)
        fallback.pop("hotwords", None)
        fallback.pop("vad_parameters", None)
        fallback.pop("best_of", None)
        if "vad" in str(exc).lower():
            fallback["vad_filter"] = False
        try:
            segments, _info = model.transcribe(str(wav_path), without_timestamps=True, **fallback)
        except TypeError:
            fallback.pop("vad_filter", None)
            fallback.pop("best_of", None)
            fallback.pop("temperature", None)
            segments, _info = model.transcribe(str(wav_path), **fallback)
    parts: list[str] = []
    logprobs: list[float] = []
    speech_probs: list[float] = []
    for segment in segments:
        piece = (segment.text or "").strip()
        if piece:
            parts.append(piece)
        logprobs.append(float(getattr(segment, "avg_logprob", 0.0) or 0.0))
        speech_probs.append(float(getattr(segment, "no_speech_prob", 0.0) or 0.0))
    text = " ".join(parts).strip()
    try:
        from aspin.normalize import _WHISPER_HALLUCINATIONS
        if _WHISPER_HALLUCINATIONS.search(text):
            text = ""
    except Exception:
        pass
    avg_logprob = sum(logprobs) / len(logprobs) if logprobs else 0.0
    no_speech = max(speech_probs) if speech_probs else 1.0
    return text, avg_logprob, no_speech


def _transcribe_faster_whisper(
    config: Config, wav_path: Path, *, follow_up: bool = False, accurate: bool = False
) -> tuple[str, float, float] | None:
    global _CUDA_DISABLED
    model = _get_whisper(config)
    if model is None:
        return None
    kwargs = _transcribe_kwargs(config, follow_up=follow_up, accurate=accurate)
    try:
        return _run_transcribe(model, wav_path, kwargs)
    except Exception as exc:
        if not _is_cuda_runtime_error(exc):
            raise
        log(f"GPU transcribe failed ({exc}); switching voice to CPU.")
        _CUDA_DISABLED = True
        _reset_whisper_cache()
        model = _get_whisper(config)
        if model is None:
            return None
        return _run_transcribe(model, wav_path, kwargs)


def _transcribe_faster_whisper_retry(
    config: Config, wav_path: Path
) -> tuple[str, float, float] | None:
    """Retry with a wider beam for borderline first-pass results."""
    model = _get_whisper(config)
    if model is None:
        return None
    kwargs = _transcribe_kwargs(config, follow_up=False, accurate=True)
    kwargs["beam_size"] = min(max(int(config.whisper_beam_size) + 2, 4), 5)
    try:
        return _run_transcribe(model, wav_path, kwargs)
    except Exception:
        return None


def _transcribe_faster_whisper_empty_retry(
    config: Config, wav_path: Path, *, follow_up: bool = False, accurate: bool = False
) -> tuple[str, float, float] | None:
    """One bounded retry when the fast pass returns no text."""
    global _CUDA_DISABLED
    model = _get_whisper(config)
    if model is None:
        return None
    kwargs = _transcribe_kwargs(config, follow_up=follow_up, accurate=accurate)
    kwargs["vad_filter"] = False
    kwargs.pop("vad_parameters", None)
    kwargs["no_speech_threshold"] = min(
        float(kwargs.get("no_speech_threshold", 0.5)) + 0.12,
        0.72,
    )
    if accurate:
        kwargs["beam_size"] = min(max(int(config.whisper_beam_size) + 1, 3), 4)
    else:
        kwargs["beam_size"] = (
            1 if config.action_fast_mode else min(max(int(config.whisper_beam_size) + 1, 2), 3)
        )
    try:
        return _run_transcribe(model, wav_path, kwargs)
    except Exception as exc:
        if not _is_cuda_runtime_error(exc):
            return None
        _CUDA_DISABLED = True
        _reset_whisper_cache()
        model = _get_whisper(config)
        if model is None:
            return None
        try:
            return _run_transcribe(model, wav_path, kwargs)
        except Exception:
            return None


def _transcribe_openai_whisper(
    config: Config, wav_path: Path, *, follow_up: bool = False
) -> str | None:
    _ = follow_up
    try:
        import whisper
    except ImportError:
        return None
    model = whisper.load_model(config.whisper_model)
    result = model.transcribe(str(wav_path), fp16=False)
    return str(result.get("text") or "").strip()
