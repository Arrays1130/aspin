from __future__ import annotations

from typing import Any

import yaml

from aspin.config import Config, _config_path

_EDITABLE_KEYS = frozenset(
    {
        "model",
        "whisper_model",
        "whisper_device",
        "mic_device",
        "quiet_mic_mode",
        "always_listen",
        "confirm_ambiguous",
        "confirm_ttl_seconds",
        "presentation_mode",
        "speak_replies",
        "key_sounds",
        "save_audio_artifacts",
        "save_frame_artifacts",
    }
)


def load_raw_config() -> dict[str, Any]:
    path = _config_path()
    if not path.exists():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return loaded if isinstance(loaded, dict) else {}


def editable_snapshot() -> dict[str, Any]:
    config = Config.model_validate(load_raw_config())
    return {key: getattr(config, key) for key in sorted(_EDITABLE_KEYS)}


def apply_config_updates(updates: dict[str, Any]) -> Config:
    """Merge allowed settings into aspin.yaml after Pydantic validation."""
    data = load_raw_config()
    for key, value in updates.items():
        if key not in _EDITABLE_KEYS:
            raise ValueError(f"Unsupported config key: {key}")
        data[key] = value
    if "cloud_fallback" in data:
        data.pop("cloud_fallback", None)
    config = Config.model_validate(data)
    path = _config_path()
    # Persist merged raw data (validated) so unrelated keys stay.
    for key in _EDITABLE_KEYS:
        data[key] = getattr(config, key)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return config
