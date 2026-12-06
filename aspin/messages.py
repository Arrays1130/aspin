"""Central bilingual HUD messages."""

from __future__ import annotations

from aspin.bus import emit_bilingual_error


def emit_bilingual(
    code: str,
    message_en: str,
    message_tl: str,
    *,
    command: str = "",
    hint_en: str = "",
    hint_tl: str = "",
) -> None:
    from aspin.loop import reply_lang

    sample = command or reply_lang() or message_tl
    emit_bilingual_error(
        message_en,
        message_tl,
        command=sample,
        code=code,
        hint_en=hint_en,
        hint_tl=hint_tl,
    )


def stt_fail(command: str = "", *, partial: str = "", pin_error: bool = True) -> None:
    hint_tl = "Sabihin ulit nang mas malinaw, tapos CAST."
    hint_en = "Speak closer to the mic, then say CAST again."
    if partial.strip():
        snippet = partial.strip()[:60]
        hint_tl = f"Narinig: '{snippet}' — subukan: CAST open Spotify"
        hint_en = f"Heard: '{snippet}' — try: CAST open Spotify"
    message_en = "I didn't catch that. Try again."
    message_tl = "Hindi ko na-catch. Ulitin mo."
    if pin_error:
        emit_bilingual(
            "stt_fail",
            message_en,
            message_tl,
            command=command or partial,
            hint_en=hint_en,
            hint_tl=hint_tl,
        )
        return
    from aspin.bus import emit_will_do

    sample = command or partial
    text_en = f"{message_en} — {hint_en}"
    text_tl = f"{message_tl} — {hint_tl}"
    emit_will_do(text_en, text_tl, command=sample, sticky=False)


def busy(command: str = "") -> None:
    emit_bilingual(
        "busy",
        "Still busy — wait for the last command.",
        "Busy pa — tapusin muna yung last command.",
        command=command,
        hint_en="Say CAST stop, or wait.",
        hint_tl="Sabihin: CAST stop, o maghintay.",
    )


def confirm_expired(command: str = "") -> None:
    emit_bilingual(
        "confirm_expired",
        "Confirm expired — repeat the command, then yes/no.",
        "Na-expire ang confirm — ulitin ang utos, tapos oo/hindi.",
        command=command,
        hint_en="Repeat the command, then say yes or no.",
        hint_tl="Ulitin ang utos, tapos sabihin oo o hindi.",
    )


def timeout_fail(command: str = "") -> None:
    emit_bilingual(
        "timeout",
        "Timeout — the last command did not finish.",
        "Timeout — hindi natapos ang last command.",
        command=command,
        hint_en="Say CAST stop, then retry.",
        hint_tl="Sabihin: CAST stop, tapos subukan ulit.",
    )


def focus_fail(action: str, command: str = "") -> None:
    emit_bilingual(
        "focus_fail",
        f"Couldn't finish: {action}.",
        f"Hindi natapos ang {action}.",
        command=command or action,
        hint_en="Focus the target window, then retry.",
        hint_tl="I-focus ang window, tapos subukan ulit.",
    )


def plan_fail(command: str = "") -> None:
    emit_bilingual(
        "plan_fail",
        "I didn't understand that command. Try rephrasing.",
        "Hindi ko naintindihan. Subukan mong sabihin sa ibang paraan.",
        command=command,
        hint_en="Say: CAST open Notepad, CAST play Espresso, CAST what is RAM.",
        hint_tl="Sabihin: CAST buksan Notepad, CAST play Espresso, CAST ano ang RAM.",
    )


def mic_disconnected(command: str = "") -> None:
    emit_bilingual(
        "mic_fail",
        "Mic not detected. Check your microphone connection.",
        "Walang mic na nadetect. Check ang microphone connection.",
        command=command,
        hint_en="Plug in or enable your microphone, then try again.",
        hint_tl="I-plug o i-enable ang mic, tapos subukan ulit.",
    )


def spotify_not_found(command: str = "") -> None:
    emit_bilingual(
        "spotify_missing",
        "Spotify doesn't seem to be installed.",
        "Mukhang wala pang Spotify na naka-install.",
        command=command,
        hint_en="Install Spotify from spotify.com, then say: CAST open Spotify.",
        hint_tl="I-install ang Spotify mula sa spotify.com, tapos sabihin: CAST buksan Spotify.",
    )
