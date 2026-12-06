from __future__ import annotations

import json
import time
from typing import Any

import httpx

from aspin.config import Config

_KEEP_ALIVE = "30m"
_NUM_CTX = 2048
_available = False
_available_until = 0.0


def reset_ollama_cache() -> None:
    global _available, _available_until
    _available = False
    _available_until = 0.0


def _model_matches(wanted: str, available: str) -> bool:
    w = (wanted or "").strip().lower()
    a = (available or "").strip().lower()
    if not w or not a:
        return False
    if w == a:
        return True
    if a.startswith(w + ":") or w.startswith(a + ":"):
        return True
    return False


def ollama_available(config: Config, timeout: float = 1.5) -> bool:
    global _available, _available_until
    now = time.monotonic()
    if now < _available_until:
        return _available
    ok = False
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(f"{config.ollama_url.rstrip('/')}/api/tags")
            if response.status_code == 200:
                models = response.json().get("models") or []
                ok = any(
                    isinstance(item, dict) and _model_matches(config.model, str(item.get("name") or ""))
                    for item in models
                )
    except (httpx.HTTPError, ValueError, TypeError):
        ok = False
    _available = ok
    _available_until = now + (20.0 if ok else 3.0)
    return ok


def ollama_status(config: Config, timeout: float = 2.0) -> tuple[bool, str]:
    """Return (ok, message) after checking daemon + configured model."""
    reset_ollama_cache()
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(f"{config.ollama_url.rstrip('/')}/api/tags")
            if response.status_code != 200:
                return False, "Ollama not reachable"
            models = response.json().get("models") or []
            names = [
                str(item.get("name") or "")
                for item in models
                if isinstance(item, dict) and item.get("name")
            ]
            if any(_model_matches(config.model, name) for name in names):
                _mark_available(True)
                return True, f"Ollama ready: {config.model}"
            _mark_available(False)
            return False, f"Model missing: {config.model} (run ollama pull)"
    except httpx.HTTPError:
        _mark_available(False)
        return False, "Ollama not reachable"


def parse_llm_json(content: str) -> dict[str, Any] | None:
    text = (content or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    candidates = [text]
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start : end + 1])
    bracket = text.find("[")
    close = text.rfind("]")
    if bracket >= 0 and close > bracket:
        candidates.append(text[bracket : close + 1])
    for blob in candidates:
        try:
            parsed = json.loads(blob)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"actions": parsed}
    return None


def warmup_ollama(config: Config, timeout: float = 25.0) -> bool:
    """Load the local model into memory so the first real request is fast."""
    payload = {
        "model": config.model,
        "messages": [
            {"role": "user", "content": "Reply with ok."},
        ],
        "stream": False,
        "keep_alive": _KEEP_ALIVE,
        "options": {"temperature": 0, "num_predict": 4, "num_ctx": 512},
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"{config.ollama_url.rstrip('/')}/api/chat",
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPError:
        reset_ollama_cache()
        return False
    reset_ollama_cache()
    _mark_available(True)
    return True


def _mark_available(ok: bool) -> None:
    global _available, _available_until
    _available = ok
    _available_until = time.monotonic() + (20.0 if ok else 3.0)


def chat_json(
    config: Config,
    system: str,
    user: str,
    timeout: float = 45.0,
    *,
    num_predict: int = 220,
) -> dict[str, Any] | None:
    """Call a local Ollama model. Fail closed — never hit a cloud API."""
    payload = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "format": "json",
        "keep_alive": _KEEP_ALIVE,
        "options": {
            "temperature": 0.1,
            "num_predict": int(num_predict),
            "num_ctx": _NUM_CTX,
        },
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"{config.ollama_url.rstrip('/')}/api/chat",
                json=payload,
            )
            response.raise_for_status()
            body = response.json()
    except httpx.HTTPError:
        return None

    content = (body.get("message") or {}).get("content") or ""
    return parse_llm_json(str(content))


def chat_text(
    config: Config,
    system: str,
    user: str,
    timeout: float = 30.0,
    *,
    temperature: float = 0.2,
    num_predict: int | None = None,
    num_ctx: int | None = None,
) -> str | None:
    options: dict[str, float | int] = {
        "temperature": temperature,
        "num_ctx": int(num_ctx) if num_ctx is not None else _NUM_CTX,
    }
    if num_predict is not None:
        options["num_predict"] = num_predict
    payload = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "keep_alive": _KEEP_ALIVE,
        "options": options,
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"{config.ollama_url.rstrip('/')}/api/chat",
                json=payload,
            )
            response.raise_for_status()
            body = response.json()
    except httpx.HTTPError:
        return None
    content = (body.get("message") or {}).get("content") or ""
    text = str(content).strip()
    return text or None
