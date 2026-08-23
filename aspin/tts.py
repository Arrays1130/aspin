from __future__ import annotations

from aspin.bus import log
from aspin.config import Config

_engine = None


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
    engine.setProperty("rate", 168)
    engine.setProperty("volume", 1.0)
    _engine = engine
    return engine


def stop_speech() -> None:
    global _engine
    if _engine is None:
        return
    try:
        _engine.stop()
    except Exception:
        _engine = None


def speak(config: Config, text: str) -> None:
    if not config.speak_replies or not text.strip():
        return
    engine = _tts()
    if engine is None:
        log(f"(TTS) {text}")
        return
    try:
        engine.say(text)
        engine.runAndWait()
        engine.stop()
    except Exception:
        global _engine
        _engine = None
        log(f"(TTS) {text}")
