from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import threading
import time
import uuid
import wave
from pathlib import Path

import numpy as np

from aspin.artifacts import touch_artifact
from aspin.bus import log
from aspin.config import Config
from aspin.normalize import cleanup_transcript, is_likely_garbage
from aspin.transcript import Transcript

_WHISPER_MODEL = None
_WHISPER_NAME: str | None = None
_WHISPER_RUNTIME: tuple[str, str] | None = None
_CUDA_DISABLED = False
_CUDA_DLL_DIRS: list[Path] | None = None
_MIC = None
_DEAD_MIC_RMS = 0.0003
_TRANSCRIBE_LOCK = threading.Lock()
_listen_cancel = threading.Event()


def cancel_listen() -> None:
    _listen_cancel.set()


def reset_listen_cancel() -> None:
    _listen_cancel.clear()


def listen_cancelled() -> bool:
    return _listen_cancel.is_set()


class VoiceError(RuntimeError):
    pass


class IdleListen(VoiceError):
    """Wake-mode idle: no speech in the short window. Silent ignore."""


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


def default_input_key() -> tuple[int, str]:
    import sounddevice as sd

    try:
        info = sd.query_devices(kind="input")
        name = str(info.get("name") or "default")
        raw = sd.default.device
        index = raw[0] if isinstance(raw, (list, tuple)) else raw
        if index in (None, -1):
            index = info.get("index", -1)
        return int(index), name
    except Exception:
        return -1, "default"


def _block_rms(block: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(block))))


def _boost_pcm(audio: np.ndarray) -> np.ndarray:
    """Raise quiet speech to a Whisper-friendly peak without clipping."""
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak < 1e-4:
        return audio
    gain = min(0.38 / peak, 6.5)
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
            if "WASAPI" in str(api):
                kwargs["extra_settings"] = sd.WasapiSettings(auto_convert=True)
        except Exception:
            pass
        return kwargs

    def _calibrate(self, config: Config, device: int) -> None:
        import sounddevice as sd

        sample_rate = config.sample_rate
        rec_kwargs = {
            "samplerate": sample_rate,
            "channels": 1,
            "dtype": "float32",
        }
        if device >= 0:
            rec_kwargs["device"] = device
        log("Calibrating mic...")
        noise = sd.rec(int(sample_rate * 0.55), **rec_kwargs)
        sd.wait()
        floor = float(np.sqrt(np.mean(np.square(noise))))
        # Lower multiplier so quiet Taglish onsets are not clipped.
        self._threshold = min(max(floor * 2.15, 0.0055), 0.045)
        self._sample_rate = sample_rate
        self._block_seconds = max(config.mic_block_seconds, 0.08)
        self._blocksize = max(int(sample_rate * self._block_seconds), 1)

    def _ensure(self, config: Config, *, force_host: bool = False) -> None:
        import sounddevice as sd

        if force_host:
            self.close()
            refresh_audio_host()
            self._last_host_refresh = time.monotonic()
            self._device_key = None
            self._threshold = None

        key = default_input_key()
        sample_rate = config.sample_rate
        block_seconds = max(config.mic_block_seconds, 0.08)
        switched = (
            key != self._device_key
            or self._sample_rate != sample_rate
            or abs(self._block_seconds - block_seconds) > 1e-6
        )
        if switched:
            self.close()
            if self._device_key is not None and key != self._device_key:
                log(f"Mic switched to {key[1]}")
                refresh_audio_host()
                key = default_input_key()
            self._device_key = key
            self._threshold = None

        if self._threshold is None:
            self._calibrate(config, key[0])

        if self._stream is None:
            kwargs = self._open_kwargs(sample_rate, self._blocksize, key[0])
            self._stream = sd.InputStream(**kwargs)
            self._stream.start()

    def _gather(
        self, config: Config, *, wake: bool, follow_up: bool = False
    ) -> tuple[list[np.ndarray], bool, int, float]:
        from aspin.hotkeys import is_stopped

        assert self._stream is not None
        assert self._threshold is not None
        idle_seconds = config.wake_idle_seconds if (wake or follow_up) else config.max_record_seconds
        if follow_up:
            end_silence = min(config.silence_seconds, config.wake_silence_seconds)
        elif wake:
            end_silence = config.wake_silence_seconds
        else:
            end_silence = config.silence_seconds
        block_seconds = max(config.mic_block_seconds, 0.08)
        max_blocks = max(int(config.max_record_seconds / block_seconds), 4)
        idle_blocks = max(int(idle_seconds / block_seconds), 2)
        silence_needed = max(int(end_silence / block_seconds), 1)
        min_speech = min_speech_blocks(wake=wake, follow_up=follow_up)
        threshold = self._threshold
        speech_off = threshold * 0.55
        flush_blocks = 0 if follow_up else (1 if config.presentation_mode else 2)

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

        for _ in range(max_blocks):
            if is_stopped() or listen_cancelled():
                if listen_cancelled():
                    raise IdleListen("cancelled")
                raise VoiceError("Stopped.")
            try:
                block, _overflowed = self._stream.read(self._blocksize)
            except Exception:
                self.close()
                self._ensure(config, force_host=True)
                assert self._stream is not None
                block, _overflowed = self._stream.read(self._blocksize)
            frames.append(block.copy())
            if len(frames) > max_blocks:
                frames.pop(0)
            level = _block_rms(block)
            max_rms = max(max_rms, level)
            if level >= threshold:
                heard_voice = True
                speech_blocks += 1
                silent_blocks = 0
                idle_ticks = 0
            elif heard_voice:
                if level >= speech_off:
                    silent_blocks = 0
                else:
                    silent_blocks += 1
                    if silent_blocks >= silence_needed and speech_blocks >= min_speech:
                        break
            else:
                idle_ticks += 1
                if idle_ticks >= idle_blocks:
                    break
        return frames, heard_voice, speech_blocks, max_rms

    def capture(self, config: Config, *, wake: bool, follow_up: bool = False) -> Path:
        self._ensure(config)
        if not wake and not follow_up:
            log("Go ahead — English or Tagalog, okay lang. Tatahimik ako kapag tumigil ka.")

        frames, heard_voice, speech_blocks, max_rms = self._gather(
            config, wake=wake, follow_up=follow_up
        )
        if max_rms < _DEAD_MIC_RMS:
            log("Mic silent — switching to the current Windows microphone...")
            self.close()
            self._threshold = None
            self._device_key = None
            self._ensure(config, force_host=True)
            frames, heard_voice, speech_blocks, max_rms = self._gather(
                config, wake=wake, follow_up=follow_up
            )

        min_speech = min_speech_blocks(wake=wake, follow_up=follow_up)
        if not heard_voice or speech_blocks < min_speech:
            if wake or follow_up:
                raise IdleListen("idle")
            raise VoiceError("Wala akong narinig. Try again, closer to the mic.")

        assert self._threshold is not None
        start = 0
        for index, block in enumerate(frames):
            if _block_rms(block) >= self._threshold:
                start = max(index - 4, 0)
                break
        end = len(frames)
        trailing = 0
        pad = max(int(0.18 / max(self._block_seconds, 0.08)), 1)
        for index in range(len(frames) - 1, start, -1):
            if _block_rms(frames[index]) >= self._threshold * 0.55:
                end = min(index + 1 + pad, len(frames))
                break
            trailing += 1
            if trailing > 12:
                break
        audio = np.concatenate(frames[start:end], axis=0)
        pcm = _boost_pcm(np.clip(audio, -1.0, 1.0))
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
        return path


def cleanup_utterance_wav(config: Config, wav_path: Path | None) -> None:
    """Delete ephemeral utterance WAV files when artifact saving is off."""
    if wav_path is None or config.save_audio_artifacts:
        return
    try:
        wav_path.unlink(missing_ok=True)
    except OSError:
        pass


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


def record_utterance(config: Config, *, wake: bool = False, follow_up: bool = False) -> Path:
    try:
        import sounddevice as sd  # noqa: F401
    except ImportError as exc:
        raise VoiceError(
            "Need sounddevice for the mic. Run: py -m pip install sounddevice numpy"
        ) from exc
    return _mic().capture(config, wake=wake, follow_up=follow_up)


def transcribe_wav(config: Config, wav_path: Path) -> Transcript:
    with _TRANSCRIBE_LOCK:
        packed = _transcribe_faster_whisper(config, wav_path)
        if packed is None:
            fallback = _transcribe_openai_whisper(config, wav_path)
            packed = (fallback, 0.0, 0.0) if fallback else None
        if packed is None:
            raise VoiceError(
                "No local STT. Install: py -m pip install faster-whisper. Offline only."
            )
        text, avg_logprob, no_speech = packed
    raw = (text or "").strip()
    cleaned = cleanup_transcript(raw)
    if not raw or not cleaned:
        raise VoiceError("Hindi ko na-catch. Ulitin mo.")
    command_like = not is_likely_garbage(raw)
    if not command_like and (no_speech >= 0.72 or avg_logprob <= -1.15):
        raise VoiceError("Hindi ko na-catch. Ulitin mo.")
    if not command_like:
        raise VoiceError("Hindi ko na-catch. Ulitin mo.")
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


def _transcribe_kwargs(config: Config) -> dict:
    prompt = (
        "CAST. Open Spotify. Open terminal. Open notepad. Buksan ang notepad. "
        "Type hello world. I-type hello world. Ilipat mo yung terminal sa cursor. "
        "Patugtog Back in Black. Die With A Smile. Espresso. "
        "Hanapin photos of dogs. Click dito. Ano ang RAM. "
        "Sino ang president ng Pilipinas. English and Tagalog."
    )
    hotwords = (
        "CAST Spotify terminal notepad browser Chrome YouTube "
        "buksan patugtog hanapin ilipat click dito hello world "
        "Back in Black Espresso"
    )
    beam = max(int(config.whisper_beam_size), 1)
    kwargs: dict = {
        "beam_size": beam,
        "temperature": 0.0,
        "vad_filter": True,
        "vad_parameters": {
            "threshold": 0.38,
            "min_silence_duration_ms": 420,
            "speech_pad_ms": 320,
        },
        "task": "transcribe",
        "condition_on_previous_text": False,
        "initial_prompt": prompt,
        "hotwords": hotwords,
        "no_speech_threshold": 0.52,
        "compression_ratio_threshold": 2.6,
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
        if "vad" in str(exc).lower():
            fallback["vad_filter"] = False
        try:
            segments, _info = model.transcribe(str(wav_path), without_timestamps=True, **fallback)
        except TypeError:
            fallback.pop("vad_filter", None)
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
    avg_logprob = sum(logprobs) / len(logprobs) if logprobs else 0.0
    no_speech = max(speech_probs) if speech_probs else 1.0
    return text, avg_logprob, no_speech


def _transcribe_faster_whisper(config: Config, wav_path: Path) -> tuple[str, float, float] | None:
    global _CUDA_DISABLED
    model = _get_whisper(config)
    if model is None:
        return None
    kwargs = _transcribe_kwargs(config)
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


def _transcribe_openai_whisper(config: Config, wav_path: Path) -> str | None:
    try:
        import whisper
    except ImportError:
        return None
    model = whisper.load_model(config.whisper_model)
    result = model.transcribe(str(wav_path), fp16=False)
    return str(result.get("text") or "").strip()
