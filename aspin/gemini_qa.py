"""Gemini cloud Q&A client — knowledge questions only, never desktop plans."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

from aspin.config import Config

_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_GEMINI_STREAM_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent"
)
_CLIENT: httpx.Client | None = None
_CLIENT_LOCK = threading.Lock()
_STREAM_THROTTLE_MS = 100


def gemini_api_key() -> str | None:
    """API key from environment / local .env only — never from yaml/repo."""
    from aspin.dotenv_local import load_dotenv

    load_dotenv()
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_API_KEY"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return None


def gemini_available(config: Config | None = None) -> bool:
    _ = config
    return bool(gemini_api_key())


def _http_client() -> httpx.Client:
    """Reuse one keep-alive client — cuts TLS handshake latency on follow-ups."""
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None or _CLIENT.is_closed:
            _CLIENT = httpx.Client(
                timeout=httpx.Timeout(18.0, connect=4.0),
                headers={"Content-Type": "application/json"},
            )
        return _CLIENT


def _cap_tokens(num_predict: int | None, config: Config) -> int:
    max_tokens = int(num_predict if num_predict is not None else config.qa_num_predict)
    # Allow fuller conversational answers (spoken-friendly paragraphs).
    return max(64, min(max_tokens, 640))


def _build_payload(
    config: Config,
    system: str,
    user: str,
    *,
    temperature: float,
    num_predict: int | None,
) -> dict[str, Any]:
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "temperature": float(temperature),
            "maxOutputTokens": _cap_tokens(num_predict, config),
            "candidateCount": 1,
        },
    }


def _clean_answer(text: str) -> str:
    joined = text.strip()
    joined = re.sub(r"^[\*\-]\s+", "", joined, flags=re.M)
    return joined.strip()


def _extract_delta(body: object) -> str:
    """Raw streamed token text (preserve spaces between chunks)."""
    if not isinstance(body, dict):
        return ""
    candidates = body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    first = candidates[0]
    if not isinstance(first, dict):
        return ""
    content = first.get("content")
    if not isinstance(content, dict):
        return ""
    parts = content.get("parts")
    if not isinstance(parts, list):
        return ""
    chunks: list[str] = []
    for part in parts:
        if isinstance(part, dict):
            text = part.get("text")
            if isinstance(text, str) and text:
                chunks.append(text)
    return "".join(chunks)


def _extract_text(body: object) -> str | None:
    if not isinstance(body, dict):
        return None
    candidates = body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return None
    first = candidates[0]
    if not isinstance(first, dict):
        return None
    content = first.get("content")
    if not isinstance(content, dict):
        return None
    parts = content.get("parts")
    if not isinstance(parts, list):
        return None
    chunks: list[str] = []
    for part in parts:
        if isinstance(part, dict):
            text = part.get("text")
            if isinstance(text, str) and text:
                chunks.append(text)
    if not chunks:
        return None
    return _clean_answer("".join(chunks))


def chat_text_gemini(
    config: Config,
    system: str,
    user: str,
    timeout: float | None = None,
    *,
    temperature: float = 0.2,
    num_predict: int | None = None,
    model: str | None = None,
) -> str | None:
    """Call Gemini generateContent for Q&A text. Returns None on any failure."""
    key = gemini_api_key()
    if not key:
        return None
    chosen = (model or config.gemini_model or "gemini-3.5-flash-lite").strip()
    if not chosen:
        return None
    url = _GEMINI_URL.format(model=chosen)
    payload = _build_payload(
        config,
        system,
        user,
        temperature=temperature,
        num_predict=num_predict,
    )
    wait = float(timeout if timeout is not None else config.qa_timeout)
    try:
        client = _http_client()
        response = client.post(
            url,
            params={"key": key},
            json=payload,
            timeout=wait,
        )
        if response.status_code >= 400:
            return None
        body = response.json()
    except (httpx.HTTPError, ValueError, TypeError):
        return None
    return _extract_text(body)


def stream_text_gemini(
    config: Config,
    system: str,
    user: str,
    on_chunk: Callable[[str, bool], None],
    timeout: float | None = None,
    *,
    temperature: float = 0.2,
    num_predict: int | None = None,
    model: str | None = None,
    throttle_ms: int = _STREAM_THROTTLE_MS,
) -> str | None:
    """Stream Gemini tokens via SSE; on_chunk(text, done). Returns final text or None."""
    key = gemini_api_key()
    if not key:
        return None
    chosen = (model or config.gemini_model or "gemini-3.5-flash-lite").strip()
    if not chosen:
        return None
    url = _GEMINI_STREAM_URL.format(model=chosen)
    payload = _build_payload(
        config,
        system,
        user,
        temperature=temperature,
        num_predict=num_predict,
    )
    wait = float(timeout if timeout is not None else config.qa_timeout)
    buffer = ""
    last_emit = 0.0

    def emit_partial(*, done: bool) -> None:
        nonlocal last_emit
        text = _clean_answer(buffer)
        if not text:
            return
        now = time.monotonic()
        if done or (now - last_emit) * 1000.0 >= throttle_ms:
            on_chunk(text, done)
            last_emit = now

    try:
        client = _http_client()
        with client.stream(
            "POST",
            url,
            params={"key": key, "alt": "sse"},
            json=payload,
            timeout=wait,
        ) as response:
            if response.status_code >= 400:
                return None
            for raw_line in response.iter_lines():
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else raw_line
                if not line.startswith("data:"):
                    continue
                data_text = line[5:].strip()
                if not data_text or data_text == "[DONE]":
                    continue
                try:
                    body = json.loads(data_text)
                except json.JSONDecodeError:
                    continue
                piece = _extract_delta(body)
                if piece:
                    buffer += piece
                    emit_partial(done=False)
    except (httpx.HTTPError, ValueError, TypeError):
        return None

    final = _clean_answer(buffer)
    if not final:
        return None
    emit_partial(done=True)
    return final


def warmup_gemini(config: Config) -> bool:
    """Tiny ping to warm TLS + connection pool before first user question."""
    if not gemini_available(config):
        return False
    answer = chat_text_gemini(
        config,
        "Reply with the single word ok.",
        "ping",
        timeout=4.0,
        num_predict=8,
        temperature=0.0,
    )
    return bool(answer)
