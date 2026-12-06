"""Load local secrets from a gitignored .env (no third-party dotenv required)."""

from __future__ import annotations

import os
from pathlib import Path

_LOADED = False


def _env_paths() -> list[Path]:
    root = Path(__file__).resolve().parent.parent
    return [root / ".env", Path.cwd() / ".env"]


def load_dotenv(*, force: bool = False) -> None:
    """Parse KEY=VALUE lines from .env into os.environ (does not override existing)."""
    global _LOADED
    if _LOADED and not force:
        return
    _LOADED = True
    for path in _env_paths():
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if not key:
                continue
            # Never override a key already set in the real environment.
            if os.environ.get(key):
                continue
            os.environ[key] = value
        break
