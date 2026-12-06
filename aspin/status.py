from __future__ import annotations

from enum import Enum

from aspin.bus import emit


class AgentStatus(str, Enum):
    WARMING = "WARMING"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    QUEUED = "QUEUED"
    PLANNING = "PLANNING"
    ACTING = "ACTING"
    STOPPED = "STOPPED"
    DEGRADED = "DEGRADED"


_current = AgentStatus.LISTENING
_presentation_mode = False


def get_status() -> AgentStatus:
    return _current


def refresh_listening_hint() -> None:
    """Emit LISTENING status with wake vs follow-up hint for the HUD."""
    from aspin.phone_ux import listening_hint
    from aspin.session import get_session

    if _current != AgentStatus.LISTENING:
        return
    hint = listening_hint(in_session=get_session().in_session())
    set_status(AgentStatus.LISTENING, hint=hint)


_STATUS_HINTS: dict[AgentStatus, str] = {
    AgentStatus.PLANNING: "Iniisip…",
    AgentStatus.TRANSCRIBING: "Kinakapa…",
    AgentStatus.ACTING: "Ginagawa…",
    AgentStatus.QUEUED: "May pila — sunod-sunod…",
    AgentStatus.WARMING: "Iniinit…",
}


def set_status(
    status: AgentStatus,
    *,
    presentation_mode: bool | None = None,
    queue_depth: int | None = None,
    hint: str | None = None,
) -> None:
    global _current, _presentation_mode
    _current = status
    if presentation_mode is not None:
        _presentation_mode = bool(presentation_mode)
    if hint is None and status in _STATUS_HINTS:
        hint = _STATUS_HINTS[status]
    payload: dict = {"value": status.value, "presentation_mode": _presentation_mode}
    if queue_depth is not None:
        payload["queue_depth"] = int(queue_depth)
    if hint:
        payload["hint"] = hint
    emit("status", **payload)
