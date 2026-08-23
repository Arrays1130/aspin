from __future__ import annotations

from aspin.session import PendingConfirm, get_session
from aspin.types import ClickUi, MoveWindow, OpenApp, Plan, TypeText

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
    "cancel",
    "never mind",
    "tama na",
    "stop",
}

_RISKY_TYPES = frozenset(
    {
        "move_window",
        "close_window",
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


def is_yes(text: str) -> bool:
    lowered = text.strip().lower().strip("!.?")
    return lowered in _YES or lowered.startswith("oo ")


def is_no(text: str) -> bool:
    lowered = text.strip().lower().strip("!.?")
    return lowered in _NO


def transcript_was_repaired(raw: str, cleaned: str) -> bool:
    raw_words = set(raw.lower().split())
    cleaned_words = set(cleaned.lower().split())
    if raw_words == cleaned_words:
        return False
    junk = raw_words - cleaned_words
    return bool(junk)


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
    if risky and low_confidence:
        return f"Narinig ko: '{preview}'. Gawin ko ba 'yan? Sabihin mo oo o hindi."
    if risky and repaired and not low_confidence and _safe_repaired_command(cleaned, plan):
        return None
    if risky and repaired:
        return f"Narinig ko: '{preview}'. Gawin ko ba 'yan? Sabihin mo oo o hindi."
    return None
