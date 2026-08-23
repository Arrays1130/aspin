from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aspin.config import Config
from aspin.types import Action

_MAX_LOG_BYTES = 2_000_000
_MAX_FIELD_CHARS = 400
_LOG_SCHEMA_VERSION = 1
_REDACT_PATTERNS = (
    re.compile(r"(?i)(password|passwd|pwd|secret|api[_-]?key|token|bearer)\s*[:=]\s*\S+"),
    re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"),
    re.compile(r"(?i)\b(?:sk|pk|ghp|glpat)[-_][A-Za-z0-9]{16,}\b"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _truncate(value: str, limit: int = _MAX_FIELD_CHARS) -> str:
    text = value.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _redact_text(value: str) -> str:
    redacted = value
    for pattern in _REDACT_PATTERNS:
        redacted = pattern.sub("[redacted]", redacted)
    return _truncate(redacted)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {str(key): _sanitize_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    return value


def _rotate_if_needed(path: Path) -> None:
    try:
        if not path.exists() or path.stat().st_size < _MAX_LOG_BYTES:
            return
        archive = path.with_suffix(path.suffix + ".1")
        if archive.exists():
            archive.unlink()
        path.replace(archive)
    except OSError:
        return


def log_event(
    config: Config,
    *,
    command: str,
    actions: list[Action],
    result: str,
    planner_source: str,
    extra: dict[str, Any] | None = None,
) -> Path:
    path = config.log_dir / "actions.jsonl"
    _rotate_if_needed(path)
    record = {
        "schema_version": _LOG_SCHEMA_VERSION,
        "timestamp": _now(),
        "command": _redact_text(command),
        "planner_source": planner_source,
        "actions": _sanitize_value([action.model_dump() for action in actions]),
        "result": result,
    }
    if extra:
        record["extra"] = _sanitize_value(extra)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path
