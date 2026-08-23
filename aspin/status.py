from __future__ import annotations

from enum import Enum

from aspin.bus import emit


class AgentStatus(str, Enum):
    WARMING = "WARMING"
    LISTENING = "LISTENING"
    PLANNING = "PLANNING"
    ACTING = "ACTING"
    STOPPED = "STOPPED"
    DEGRADED = "DEGRADED"


_current = AgentStatus.LISTENING


def get_status() -> AgentStatus:
    return _current


def set_status(status: AgentStatus) -> None:
    global _current
    _current = status
    emit("status", value=status.value)
