from __future__ import annotations

from aspin.normalize import cleanup_transcript, is_stop_phrase
from aspin.session import PendingConfirm, get_session
from aspin.types import ClickUi, FocusApp, MoveWindow, OpenApp, Plan, QuitApp, TypeText

_YES = {
    "yes",
    "oo",
    "opo",
    "sige",
    "go",
    "go ahead",
    "confirm",
    "tama",
    "oo nga",
    "sige go",
}
_NO = {
    "no",
    "hindi",
    "wag",
    "huwag",
    "huwag na",
    "wag na",
    "cancel",
    "never mind",
    "tama na",
    "stop",
}

_RISKY_TYPES = frozenset(
    {
        "move_window",
        "close_window",
        "quit_app",
        "type_text",
        "press_keys",
        "click_at",
        "click_ui",
    }
)

_DANGEROUS_CLICK_UI = frozenset(
    {
        "delete",
        "send",
        "pay",
        "allow",
        "purchase",
        "buy",
        "uninstall",
        "format",
        "submit",
        "confirm",
        "yes",
    }
)

_SAFE_REPAIR_PHRASES = (
    "move terminal",
    "move notepad",
    "move spotify",
    "move chrome",
    "move browser",
    "open notepad",
    "open terminal",
    "open spotify",
    "open chrome",
    "open browser",
    "type hello world",
)

_DEFAULT_TTL = 45.0


def set_pending(
    plan: Plan,
    command: str,
    message: str,
    *,
    ttl_seconds: float = _DEFAULT_TTL,
) -> None:
    get_session().set_pending(plan, command, message, ttl_seconds=ttl_seconds)


def clear_pending() -> None:
    get_session().clear_pending()


def get_pending(*, ttl_seconds: float | None = None) -> PendingConfirm | None:
    return get_session().get_pending(ttl_seconds=ttl_seconds)


def expire_pending_if_stale(*, ttl_seconds: float | None = None) -> str | None:
    return get_session().expire_pending_if_stale(ttl_seconds=ttl_seconds)


def _phrase_candidates(text: str) -> set[str]:
    raw = (text or "").strip().lower().strip("!.?")
    cleaned = cleanup_transcript(text or "").lower().strip("!.?")
    return {raw, cleaned} - {""}


def is_yes(text: str) -> bool:
    # Denial/stop wins over bare "tama" so "tama na" never confirms.
    if is_no(text) or is_stop_phrase(text):
        return False
    for candidate in _phrase_candidates(text):
        if candidate in _YES or candidate.startswith("oo "):
            return True
    return False


def is_no(text: str) -> bool:
    if is_stop_phrase(text):
        return True
    return any(candidate in _NO for candidate in _phrase_candidates(text))


def is_replacement_command(heard: str, pending_command: str) -> bool:
    """True when the user issued a new clear command instead of oo/hindi."""
    from aspin.normalize import (
        has_clear_command,
        has_wake_word,
        is_bare_known_app,
        looks_like_type_command,
    )

    incoming = cleanup_transcript(heard).strip().lower().strip("!.?")
    pending = cleanup_transcript(pending_command).strip().lower().strip("!.?")
    if not incoming or incoming == pending:
        return False
    if is_yes(heard) or is_no(heard) or is_stop_phrase(heard):
        return False
    if has_wake_word(heard) or has_clear_command(heard) or has_clear_command(incoming):
        return True
    if looks_like_type_command(heard) or looks_like_type_command(incoming):
        return True
    return is_bare_known_app(incoming)


_WAKE_ONLY = {
    "cast",
    "caste",
    "cass",
    "kast",
    "kass",
    "kask",
    "aspin",
    "aspen",
    "cost",
    "cussed",
    "casted",
    "hey",
    "ok",
    "okay",
    "yo",
    "uy",
    "um",
    "uh",
    "ah",
    "er",
    "please",
    "paki",
    "po",
    "ho",
    "naman",
    "lang",
    "na",
    "pls",
}


def transcript_was_repaired(raw: str, cleaned: str) -> bool:
    raw_words = set(raw.lower().split())
    cleaned_words = set(cleaned.lower().split())
    if raw_words == cleaned_words:
        return False
    junk = raw_words - cleaned_words
    # Wake-word / filler stripping alone is not a "repair".
    meaningful = {word.strip(".,!?:;\"'") for word in junk} - _WAKE_ONLY - {""}
    return bool(meaningful)


def dangerous_click_ui_label(plan: Plan) -> str | None:
    for action in plan.actions:
        if not isinstance(action, ClickUi):
            continue
        label = (action.name or "").strip().lower()
        if not label:
            continue
        tokens = {part.strip(".,!?:;\"'") for part in label.split()}
        hit = tokens & _DANGEROUS_CLICK_UI
        if hit:
            return sorted(hit)[0]
        if label in _DANGEROUS_CLICK_UI:
            return label
    return None


def _safe_repaired_command(cleaned: str, plan: Plan) -> bool:
    lowered = cleaned.strip().lower()
    if any(phrase in lowered for phrase in _SAFE_REPAIR_PHRASES):
        return True
    if len(plan.actions) == 1 and isinstance(plan.actions[0], (OpenApp, MoveWindow)):
        return True
    if (
        len(plan.actions) <= 3
        and all(action.type in {"open_app", "wait", "type_text"} for action in plan.actions)
        and any(isinstance(action, TypeText) and "hello world" in action.text.lower() for action in plan.actions)
    ):
        return True
    return False


def _safe_followup_type(cleaned: str, plan: Plan) -> bool:
    """Clear 'type …' into a known session app should not block on oo/hindi."""
    from aspin.normalize import looks_like_type_command

    if not looks_like_type_command(cleaned):
        return False
    if not any(isinstance(action, TypeText) for action in plan.actions):
        return False
    session = get_session()
    if session.typing_target() or session.last_opened_app or session.last_focused_app:
        return True
    return any(isinstance(action, (OpenApp, FocusApp)) for action in plan.actions)


def needs_confirmation(
    *,
    raw: str,
    cleaned: str,
    plan: Plan,
    avg_logprob: float,
    confirm_enabled: bool,
) -> str | None:
    if not plan.actions:
        return None
    preview = cleaned or raw
    if any(isinstance(action, QuitApp) for action in plan.actions):
        return (
            f"Narinig ko: '{preview}'. "
            "Tuluyang isara ang Spotify (quit, hindi lang close)? Sabihin mo oo o hindi."
        )
    dangerous = dangerous_click_ui_label(plan)
    if dangerous:
        return (
            f"Narinig ko: '{preview}'. "
            f"I-click ko ba ang '{dangerous}'? Sabihin mo oo o hindi."
        )
    if not confirm_enabled:
        return None
    risky = any(action.type in _RISKY_TYPES for action in plan.actions)
    low_confidence = avg_logprob <= -0.85
    repaired = transcript_was_repaired(raw, cleaned)
    if risky and low_confidence and _safe_followup_type(cleaned, plan):
        return None
    if risky and low_confidence:
        return f"Narinig ko: '{preview}'. Gawin ko ba 'yan? Sabihin mo oo o hindi."
    if risky and repaired and not low_confidence and _safe_repaired_command(cleaned, plan):
        return None
    if risky and repaired and _safe_followup_type(cleaned, plan):
        return None
    if risky and repaired:
        return f"Narinig ko: '{preview}'. Gawin ko ba 'yan? Sabihin mo oo o hindi."
    # High-confidence open/close — skip confirm friction (daily driver feel).
    if avg_logprob > -0.85 and not transcript_was_repaired(raw, cleaned):
        if len(plan.actions) == 1 and isinstance(plan.actions[0], OpenApp):
            return None
        if len(plan.actions) == 1 and plan.actions[0].type == "close_window":
            return None
        if len(plan.actions) == 1 and plan.actions[0].type == "play_spotify":
            return None
    return None
