from __future__ import annotations

import threading
import time

from aspin.bus import log
from aspin.config import Config

_engine = None
_last_speech_end: float = 0.0
_speaking = False
_speak_lock = threading.Lock()


def _pick_voice(engine) -> None:
    """Prefer Filipino, else a clear English voice so Taglish still sounds OK."""
    try:
        voices = list(engine.getProperty("voices") or [])
    except Exception:
        return
    ranked: list[tuple[int, object]] = []
    for voice in voices:
        blob = f"{getattr(voice, 'name', '')} {getattr(voice, 'id', '')}".lower()
        score = 0
        if any(token in blob for token in ("filipino", "philippines", "tagalog", "fil-ph", "tl-ph")):
            score += 20
        if any(token in blob for token in ("zira", "jenny", "aria", "sara")):
            score += 4
        if "english" in blob:
            score += 2
        if "david" in blob or "guy" in blob:
            score += 1
        ranked.append((score, voice))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if ranked:
        try:
            engine.setProperty("voice", ranked[0][1].id)
        except Exception:
            pass


def _tts():
    global _engine
    if _engine is not None:
        return _engine
    try:
        import pyttsx3
    except ImportError:
        return None
    engine = pyttsx3.init()
    _pick_voice(engine)
    engine.setProperty("rate", 178)
    engine.setProperty("volume", 0.55)
    _engine = engine
    return engine


def stop_speech() -> None:
    global _engine, _last_speech_end, _speaking
    with _speak_lock:
        _speaking = False
        if _engine is None:
            return
        try:
            _engine.stop()
        except Exception:
            _engine = None
        _last_speech_end = time.monotonic()


def is_speaking() -> bool:
    return _speaking


def seconds_since_speech() -> float:
    if _last_speech_end <= 0:
        return float("inf")
    return time.monotonic() - _last_speech_end


def speak(config: Config, text: str) -> None:
    """Blocking TTS — use for stops, errors, and Q&A answers."""
    global _last_speech_end, _speaking
    if not config.speak_replies or not text.strip():
        return
    with _speak_lock:
        _speaking = True
        engine = _tts()
        if engine is None:
            log(f"(TTS) {text}")
            _last_speech_end = time.monotonic()
            _speaking = False
            return
        try:
            engine.setProperty("volume", float(getattr(config, "tts_volume", 0.55)))
            engine.say(text)
            engine.runAndWait()
            engine.stop()
        except Exception:
            global _engine
            _engine = None
            log(f"(TTS) {text}")
        finally:
            _last_speech_end = time.monotonic()
            _speaking = False


def speak_async(config: Config, text: str) -> None:
    """Fire-and-forget TTS so command execution does not wait on voice ack."""
    if not config.speak_replies or not text.strip():
        return
    threading.Thread(target=speak, args=(config, text), daemon=True).start()
