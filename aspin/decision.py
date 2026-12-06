"""Explicit allow/deny/wait decisions before CAST acts — HUD always shows why."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from aspin.bus import emit, log


class Effect(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    NEED_OO = "need_oo"
    WAIT = "wait"


@dataclass(frozen=True)
class Decision:
    effect: Effect
    reason: str
    heard: str = ""


def _preview(heard: str, *, limit: int = 60) -> str:
    text = (heard or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def deny_heard(heard: str, *, hint: str = "CAST open notepad") -> Decision:
    preview = _preview(heard) or "(walang text)"
    return Decision(
        Effect.DENY,
        f"Narinig: '{preview}' — hindi utos. Sabihin: {hint}",
        heard=preview,
    )


def wait_cast(heard: str = "") -> Decision:
    return Decision(
        Effect.WAIT,
        "Narinig ang CAST — sabihin ang utos (hal. open notepad).",
        heard=_preview(heard),
    )


def publish(
    decision: Decision,
    *,
    raw: str = "",
    sticky: bool | None = None,
    emitter=None,
) -> None:
    """Show HEARD + WILL so a skip never looks like the mic went deaf."""
    send = emit if emitter is None else emitter
    display = (decision.heard or raw or "").strip()
    if display:
        send("heard", text=display, raw=raw or display)
    if sticky is None:
        sticky = decision.effect in {Effect.DENY, Effect.NEED_OO, Effect.ALLOW}
    send("will_do", text=decision.reason, sticky=sticky)
    log(f"decision {decision.effect.value}: {decision.reason}")
