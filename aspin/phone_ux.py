"""Phone / HUD UX helpers — Taglish copy, prompts, humanized results."""

from __future__ import annotations

import re


def listening_hint(*, in_session: bool) -> str:
    if in_session:
        return "Follow-up OK — pwede nang walang CAST"
    return "Sabihin: CAST + utos · tip: open Spotify"


def humanize_result(raw: str, *, error: bool = False) -> str:
    text = (raw or "").strip()
    if not text:
        return "May problema." if error else "Tapos na."
    lower = text.lower()

    if error or lower.startswith("error") or "verify-fail" in lower or "refused" in lower:
        if "queue" in lower or "puno" in lower:
            return "Puno ang pila — hintayin o STOP."
        if "busy" in lower:
            return "Busy pa — tapusin muna."
        if "stopped" in lower or "tumigil" in lower:
            return "Tumigil / STOP."
        if "verify" in lower or "play_miss" in lower:
            return "Hindi sure kung tapos — tingnan ang PC."
        if "refused" in lower or "destructive" in lower:
            return "Hindi pwede — masyadong risky."
        if "empty" in lower or "catch" in lower:
            return "Hindi ko na-catch — ulitin mo."
        # Strip technical prefixes for a shorter line.
        cleaned = re.sub(r"^(error|partial|verify_failed|timeout)\s*:\s*", "", text, flags=re.I)
        return cleaned[:120] if cleaned else "May problema."

    if lower in {"ok", "ok: ok"} or lower.startswith("ok:"):
        detail = text.split(":", 1)[-1].strip() if ":" in text else ""
        if not detail or detail.lower() == "ok":
            return "Tapos na."
        return _friendly_action(detail)

    if lower.startswith("partial"):
        detail = text.split(":", 1)[-1].strip() if ":" in text else text
        return f"Bahagyang tapos: {_friendly_action(detail)}"

    return _friendly_action(text)[:140]


def _friendly_action(detail: str) -> str:
    d = detail.strip()
    low = d.lower()
    patterns = (
        (r"opened?\s+(\w+)", r"Binuksan ang \1"),
        (r"focused?\s+(\w+)", r"Na-focus ang \1"),
        (r"spotify playing\s+(.+)", r"Tumutugtog: \1"),
        (r"closed?\s+(\w+)", r"Isinara ang \1"),
        (r"typed?\s+(.+)", r"Nai-type: \1"),
        (r"search(?:ed)?\s+(.+)", r"Naghahanap: \1"),
        (r"caption\s+(.+)", r"\1"),
        (r"overlay ask", "Sagot sa PC overlay"),
    )
    for pattern, repl in patterns:
        m = re.search(pattern, low, re.I)
        if m:
            # Preserve original casing lightly via group from low — use match groups.
            return re.sub(pattern, repl, d, count=1, flags=re.I)[:120]
    return d[:120]


def prompt_snapshot() -> dict[str, object]:
    """Confirm / clarify prompt for phone UI."""
    try:
        from aspin.confirm import get_pending
        from aspin.session import get_session

        pending = get_pending()
        session = get_session()
        if pending is not None:
            return {
                "kind": "confirm",
                "message": pending.message,
                "choices": [
                    {"label": "Oo", "text": "oo"},
                    {"label": "Hindi", "text": "hindi"},
                ],
            }
        if session.pending_clarify:
            choices: list[dict[str, str]] = []
            for item in session.last_choices[:6]:
                choices.append({"label": item[:28], "text": item})
            if not choices:
                msg = (session.pending_clarify or "").lower()
                if "app" in msg or "buksan" in msg or "open" in msg or "alin" in msg:
                    for app in ("Spotify", "Notepad", "Chrome", "Terminal", "Explorer"):
                        choices.append({"label": app, "text": app})
            return {
                "kind": "clarify",
                "message": session.pending_clarify,
                "choices": choices,
            }
    except Exception:  # noqa: BLE001
        pass
    return {"kind": "", "message": "", "choices": []}


def recovery_ctas(*, agent_status: str, last_error: str, busy: bool) -> list[dict[str, str]]:
    """Suggested one-tap recoveries for the phone UI."""
    ctas: list[dict[str, str]] = []
    err = (last_error or "").lower()
    if agent_status == "DEGRADED":
        ctas.append({"id": "rewarm", "label": "Retry voice"})
    if agent_status == "STOPPED" or "stopped" in err:
        ctas.append({"id": "hint", "label": "Send ulit"})
    if busy or "busy" in err or "queue" in err or "puno" in err:
        ctas.append({"id": "stop", "label": "STOP"})
    if "catch" in err or "empty" in err or "na-catch" in err:
        ctas.append({"id": "help", "label": "Help"})
    if not ctas and last_error:
        ctas.append({"id": "help", "label": "Help"})
        ctas.append({"id": "stop", "label": "STOP"})
    return ctas[:3]
