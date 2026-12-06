from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from aspin.url_guard import require_loopback_url

QaProvider = Literal["auto", "gemini", "ollama"]
QaQuality = Literal["fast", "balanced", "high"]
PlannerArbitration = Literal["auto", "always", "never"]


class Config(BaseModel):
    ollama_url: str = "http://127.0.0.1:11434"
    allow_remote_llm: bool = False
    model: str = Field(default="qwen2.5:7b", min_length=1, max_length=120)
    mouse_duration: float = Field(default=0.12, ge=0.01, le=5.0)
    action_pause: float = Field(default=0.02, ge=0.0, le=2.0)
    open_wait: float = Field(default=0.25, ge=0.0, le=10.0)
    action_fast_mode: bool = True
    type_interval: float = Field(default=0.02, ge=0.0, le=1.0)
    whisper_model: str = Field(default="base", min_length=1, max_length=40)
    whisper_beam_size: int = Field(default=3, ge=1, le=10)
    whisper_device: str = Field(default="auto", min_length=1, max_length=20)
    whisper_language: str | None = Field(default=None, max_length=10)
    confirm_ambiguous: bool = True
    drag_steps: int = Field(default=8, ge=1, le=64)
    qa_use_ollama: bool = True
    # Q&A knowledge: auto prefers Gemini when GEMINI_API_KEY is set, else Ollama.
    qa_provider: QaProvider = "auto"
    gemini_model: str = Field(default="gemini-3.5-flash-lite", min_length=1, max_length=120)
    qa_quality: QaQuality = "balanced"
    qa_fast_stt: bool = True
    qa_timeout: float = Field(default=28.0, ge=1.0, le=300.0)
    qa_num_predict: int = Field(default=360, ge=32, le=4096)
    sample_rate: int = Field(default=16000, ge=8000, le=48000)
    max_record_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    silence_seconds: float = Field(default=0.28, ge=0.05, le=5.0)
    wake_idle_seconds: float = Field(default=5.0, ge=0.5, le=60.0)
    wake_silence_seconds: float = Field(default=0.28, ge=0.05, le=5.0)
    mic_block_seconds: float = Field(default=0.15, ge=0.0, le=2.0)
    mic_device: int = Field(default=-1, ge=-1, le=256)
    mic_cooldown_seconds: float = Field(default=0.35, ge=0.0, le=3.0)
    quiet_mic_mode: bool = False
    # Seconds between quiet-mic noise recalibrations (0 = every capture).
    mic_recalibrate_seconds: float = Field(default=12.0, ge=0.0, le=120.0)
    # auto = skip Ollama when heuristic is high-confidence; always/never force.
    planner_arbitration: PlannerArbitration = "auto"
    planner_timeout_seconds: float = Field(default=10.0, ge=3.0, le=60.0)
    speak_replies: bool = True
    tts_volume: float = Field(default=0.55, ge=0.0, le=1.0)
    always_listen: bool = True
    key_sounds: bool = True
    presentation_mode: bool = False
    # LAN phone controller (QR + browser). No internet required — same Wi‑Fi only.
    phone_remote: bool = False
    phone_remote_port: int = Field(default=8765, ge=1024, le=65535)
    session_hold_seconds: float = Field(default=60.0, ge=10.0, le=600.0)
    confirm_ttl_seconds: float = Field(default=45.0, ge=5.0, le=300.0)
    save_audio_artifacts: bool = True
    save_frame_artifacts: bool = True
    # Whisper mishear → canonical song title (demo). Keys lowercased at use.
    demo_song_aliases: dict[str, str] = Field(default_factory=dict)
    log_dir: Path = Field(default_factory=lambda: Path.cwd() / "logs")

    model_config = {"extra": "ignore"}

    @model_validator(mode="after")
    def _validate_ollama_url(self) -> Config:
        self.ollama_url = require_loopback_url(
            self.ollama_url,
            label="ollama_url",
            allow_remote=self.allow_remote_llm,
        )
        provider = (self.qa_provider or "auto").strip().lower()
        if provider not in {"auto", "gemini", "ollama"}:
            self.qa_provider = "auto"
        else:
            self.qa_provider = provider  # type: ignore[assignment]
        quality = (self.qa_quality or "balanced").strip().lower()
        if quality not in {"fast", "balanced", "high"}:
            self.qa_quality = "balanced"
        else:
            self.qa_quality = quality  # type: ignore[assignment]
        arb = (self.planner_arbitration or "auto").strip().lower()
        if arb not in {"auto", "always", "never"}:
            self.planner_arbitration = "auto"
        else:
            self.planner_arbitration = arb  # type: ignore[assignment]
        return self


@dataclass(frozen=True)
class RuntimePolicy:
    """Derived speed/accuracy flags — single source for voice, executor, loop."""

    action_fast: bool
    qa_fast_stt: bool
    presentation: bool
    open_wait_scale: float
    caption_duration: float


def runtime_policy(config: Config) -> RuntimePolicy:
    fast = bool(config.action_fast_mode)
    presentation = bool(config.presentation_mode)
    return RuntimePolicy(
        action_fast=fast and not presentation,
        qa_fast_stt=bool(config.qa_fast_stt),
        presentation=presentation,
        open_wait_scale=0.72 if fast and not presentation else (0.85 if presentation else 1.0),
        caption_duration=0.28 if fast else 0.5,
    )


def async_pipeline(config: Config) -> bool:
    """Overlap next listen with STT/execute — always-listen must not stop-start."""
    return bool(config.presentation_mode or config.always_listen)


@dataclass(frozen=True)
class MicPolicy:
    """Derived mic/STT tuning for built-in laptop microphones."""

    quiet: bool
    calibrate_multiplier: float
    boost_peak: float
    boost_max_gain: float
    vad_threshold: float
    no_speech_threshold: float
    recalibrate_each_capture: bool
    recalibrate_interval_seconds: float
    follow_up_min_logprob: float
    mic_cooldown_seconds: float


def mic_policy(config: Config) -> MicPolicy:
    quiet = bool(config.quiet_mic_mode)
    interval = float(config.mic_recalibrate_seconds)
    cooldown = float(config.mic_cooldown_seconds)
    if config.action_fast_mode and not config.presentation_mode:
        cooldown = min(cooldown, 0.12)
    return MicPolicy(
        quiet=quiet,
        calibrate_multiplier=1.38 if quiet else 2.15,
        boost_peak=0.55 if quiet else 0.38,
        boost_max_gain=12.0 if quiet else 6.5,
        vad_threshold=0.30 if quiet else 0.38,
        no_speech_threshold=0.50 if quiet else 0.52,
        # Legacy flag: True means quiet mode wants periodic recalibration.
        recalibrate_each_capture=quiet and interval <= 0.0,
        recalibrate_interval_seconds=interval if quiet else 0.0,
        follow_up_min_logprob=-1.20 if quiet else -1.00,
        mic_cooldown_seconds=cooldown,
    )


def _apply_quiet_mic_mode(config: Config) -> Config:
    if not config.quiet_mic_mode:
        return config
    beam = int(config.whisper_beam_size)
    # Fast mode keeps beam 1; accuracy mode bumps to at least 2.
    floor = 1 if config.action_fast_mode else 2
    return config.model_copy(
        update={
            "whisper_beam_size": max(beam, floor),
        }
    )


def _apply_presentation_mode(config: Config) -> Config:
    if not config.presentation_mode:
        return config
    # Cap follow-up hold so demo rooms are not open-mic for 10 minutes.
    hold = min(max(float(config.session_hold_seconds), 45.0), 90.0)
    silence = max(float(config.silence_seconds), 0.40)
    # Do not disable confirm_ambiguous — risky actions still need voice confirm.
    return config.model_copy(
        update={
            "whisper_beam_size": max(int(config.whisper_beam_size), 2),
            "silence_seconds": silence,
            "wake_silence_seconds": max(float(config.wake_silence_seconds), 0.40),
            "wake_idle_seconds": min(float(config.wake_idle_seconds), 2.5),
            "mic_block_seconds": min(max(float(config.mic_block_seconds), 0.08), 0.12),
            "qa_timeout": min(max(float(config.qa_timeout), 16.0), 32.0),
            "qa_num_predict": min(max(int(config.qa_num_predict), 160), 420),
            "session_hold_seconds": hold,
        }
    )


def _config_path() -> Path:
    cwd = Path.cwd() / "aspin.yaml"
    if cwd.exists():
        return cwd
    return Path(__file__).resolve().parent.parent / "aspin.yaml"


def load_config() -> Config:
    path = _config_path()
    data: dict[str, Any] = {}
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
        if "cloud_fallback" in data:
            data.pop("cloud_fallback", None)
    config = Config.model_validate(data)
    if config.quiet_mic_mode and "speak_replies" not in data:
        config = config.model_copy(update={"speak_replies": False})
    config = _apply_quiet_mic_mode(config)
    config = _apply_presentation_mode(config)
    config.log_dir.mkdir(parents=True, exist_ok=True)
    return config
