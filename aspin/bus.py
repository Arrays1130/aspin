from __future__ import annotations



import json

import sys



from aspin.ui_events import CaptionDelta, EngineError, UiEvent, ui_event_payload



_json_mode = False





def set_json_mode(enabled: bool) -> None:

    global _json_mode

    _json_mode = enabled





def emit(kind: str, **fields: object) -> None:

    payload = {"type": kind, **fields}

    _write_payload(payload)





def emit_ui(event: UiEvent) -> None:

    """Emit a typed HUD event (same JSON wire format as emit)."""

    _write_payload(ui_event_payload(event))





def _write_payload(payload: dict[str, object]) -> None:

    if _json_mode:

        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")

        sys.stdout.flush()

        return

    kind = str(payload.get("type", ""))

    if kind == "log":

        print(str(payload.get("text", "")), flush=True)

    elif kind == "status":

        print(f"[CAST] {payload.get('value')}", flush=True)

    elif kind == "heard":

        raw = payload.get("raw")

        text = payload.get("text")

        if raw and raw != text:

            print(f"[CAST] Heard: {raw} -> {text}", flush=True)

        else:

            print(f"[CAST] Narining: {text}", flush=True)

    elif kind == "error":

        message = payload.get("text") or payload.get("message") or ""

        hint = payload.get("hint")

        if hint:

            print(f"[CAST] {message} ({hint})", flush=True)

        else:

            print(f"[CAST] {message}", flush=True)

    elif kind == "will_do":

        print(f"[CAST] Will: {payload.get('text')}", flush=True)

    elif kind == "ready":

        print("[CAST] READY", flush=True)

    elif kind == "caption":

        print(f"[CAST] {payload.get('text')}", flush=True)

    elif kind == "caption_delta":

        print(f"[CAST] {payload.get('text')}", flush=True)

    elif kind == "overlay":

        title = payload.get("title") or "CAST"

        print(f"[CAST] {title}: {payload.get('message')}", flush=True)





def emit_error(

    message: str,

    *,

    code: str = "error",

    hint: str = "",

    lang: str | None = None,

) -> None:

    """User-facing error with optional recovery hint (HUD maps code/message/hint)."""

    emit_ui(EngineError(text=message, code=code, hint=hint, lang=lang or ""))





def emit_bilingual_error(
    message_en: str,
    message_tl: str,
    *,
    command: str = "",
    code: str = "error",
    hint_en: str = "",
    hint_tl: str = "",
) -> None:
    """Pick EN/TL message and hint from the user's wording."""
    from aspin.qa import detect_reply_lang

    sample = (command or "").strip()
    lang: str
    if sample and detect_reply_lang(sample) == "tl":
        lang = "tl"
    else:
        try:
            from aspin.loop import reply_lang

            hinted = reply_lang()
            lang = hinted if hinted in {"en", "tl"} else detect_reply_lang(message_tl or message_en)
        except Exception:
            lang = detect_reply_lang(message_tl or message_en)
    if lang == "tl":
        emit_error(message_tl, code=code, hint=hint_tl or hint_en, lang="tl")
    else:
        emit_error(message_en, code=code, hint=hint_en, lang="en")


def emit_will_do(text_en: str, text_tl: str, *, command: str = "", sticky: bool = True) -> None:
    from aspin.qa import detect_reply_lang

    sample = (command or text_tl or text_en).strip()
    lang = detect_reply_lang(sample)
    emit("will_do", text=text_tl if lang == "tl" else text_en, sticky=sticky)





def log(text: str) -> None:

    emit("log", text=text)





def emit_caption_delta(text: str, *, done: bool = False) -> None:

    emit_ui(CaptionDelta(text=text, done=done))


