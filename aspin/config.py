from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator

from aspin.url_guard import require_loopback_url


class Config(BaseModel):
    ollama_url: str = "http://127.0.0.1:11434"
    allow_remote_llm: bool = False
    model: str = Field(default="llama3.1:8b", min_length=1, max_length=120)
    mouse_duration: float = Field(default=0.12, ge=0.01, le=5.0)
    action_pause: float = Field(default=0.02, ge=0.0, le=2.0)
    open_wait: float = Field(default=0.35, ge=0.0, le=10.0)
    type_interval: float = Field(default=0.02, ge=0.0, le=1.0)
    whisper_model: str = Field(default="base", min_length=1, max_length=40)
    whisper_beam_size: int = Field(default=3, ge=1, le=10)
    whisper_device: str = Field(default="auto", min_length=1, max_length=20)
    whisper_language: str | None = Field(default=None, max_length=10)
    confirm_ambiguous: bool = True
    drag_steps: int = Field(default=8, ge=1, le=64)
    qa_use_ollama: bool = True
    qa_timeout: float = Field(default=40.0, ge=1.0, le=300.0)
    qa_num_predict: int = Field(default=220, ge=32, le=4096)
    sample_rate: int = Field(default=16000, ge=8000, le=48000)
    max_record_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    silence_seconds: float = Field(default=0.28, ge=0.05, le=5.0)
    wake_idle_seconds: float = Field(default=5.0, ge=0.5, le=60.0)
    wake_silence_seconds: float = Field(default=0.28, ge=0.05, le=5.0)
    mic_block_seconds: float = Field(default=0.15, ge=0.0, le=2.0)
    speak_replies: bool = True
    always_listen: bool = True
    key_sounds: bool = True
    presentation_mode: bool = False
    session_hold_seconds: float = Field(default=60.0, ge=10.0, le=600.0)
    confirm_ttl_seconds: float = Field(default=45.0, ge=5.0, le=300.0)
    save_audio_artifacts: bool = True
    save_frame_artifacts: bool = True
    log_dir: Path = Field(default_factory=lambda: Path.cwd() / "logs")

    model_config = {"extra": "ignore"}

    @model_validator(mode="after")
    def _validate_ollama_url(self) -> Config:
        self.ollama_url = require_loopback_url(
            self.ollama_url,
            label="ollama_url",
            allow_remote=self.allow_remote_llm,
        )
        return self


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
            "qa_timeout": min(max(float(config.qa_timeout), 20.0), 25.0),
            "qa_num_predict": min(max(int(config.qa_num_predict), 120), 160),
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
    config = _apply_presentation_mode(config)
    config.log_dir.mkdir(parents=True, exist_ok=True)
    return config
