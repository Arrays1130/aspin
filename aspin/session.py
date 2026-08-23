from __future__ import annotations

import time
from dataclasses import dataclass

from aspin.types import Plan

_DEFAULT_TTL = 45.0


@dataclass
class PendingConfirm:
    plan: Plan
    command: str
    message: str
    created_at: float
    ttl_seconds: float = _DEFAULT_TTL

    def expired(self, *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        return current - self.created_at > self.ttl_seconds


@dataclass
class EngineSession:
    """Session engagement + pending voice confirm state."""

    engaged_until: float = 0.0
    pending: PendingConfirm | None = None

    def engage(self, hold_seconds: float) -> None:
        self.engaged_until = time.monotonic() + max(0.0, float(hold_seconds))

    def disengage(self) -> None:
        self.engaged_until = 0.0

    def in_session(self, *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        return current < self.engaged_until

    def set_pending(
        self,
        plan: Plan,
        command: str,
        message: str,
        *,
        ttl_seconds: float = _DEFAULT_TTL,
    ) -> None:
        self.pending = PendingConfirm(
            plan=plan,
            command=command,
            message=message,
            created_at=time.monotonic(),
            ttl_seconds=ttl_seconds,
        )

    def clear_pending(self) -> None:
        self.pending = None

    def get_pending(self, *, ttl_seconds: float | None = None) -> PendingConfirm | None:
        pending = self.pending
        if pending is None:
            return None
        ttl = ttl_seconds if ttl_seconds is not None else pending.ttl_seconds
        if pending.expired():
            self.clear_pending()
            return None
        return pending

    def expire_pending_if_stale(self, *, ttl_seconds: float | None = None) -> str | None:
        pending = self.pending
        if pending is None:
            return None
        ttl = ttl_seconds if ttl_seconds is not None else pending.ttl_seconds
        if not pending.expired():
            return None
        self.clear_pending()
        return "Na-expire na yung confirm — ulitin mo yung utos."

    def reset(self) -> None:
        self.disengage()
        self.clear_pending()


_SESSION = EngineSession()


def get_session() -> EngineSession:
    return _SESSION


def reset_session() -> None:
    _SESSION.reset()
