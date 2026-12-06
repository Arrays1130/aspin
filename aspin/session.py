from __future__ import annotations

import time
from dataclasses import dataclass, field

from aspin.types import Plan

_DEFAULT_TTL = 45.0
_MAX_HOLD_SECONDS = 90.0


@dataclass
class PendingConfirm:
    plan: Plan
    command: str
    message: str
    created_at: float
    ttl_seconds: float = _DEFAULT_TTL

    def expired(self, *, now: float | None = None, ttl_seconds: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        ttl = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        return current - self.created_at > ttl


@dataclass
class EngineSession:
    """Session engagement + pending voice confirm state + structured slots."""

    engaged_until: float = 0.0
    pending: PendingConfirm | None = None
    last_opened_app: str | None = None
    last_focused_app: str | None = None
    last_closed_app: str | None = None
    last_spotify_query: str | None = None
    last_plan_summary: str = ""
    # Gemini-feel structured slots
    last_question: str | None = None
    last_search_query: str | None = None
    pending_clarify: str | None = None
    pending_clarify_command: str | None = None
    last_failure: str | None = None
    recovery_used: bool = False
    last_typed_text: str | None = None
    last_choices: list[str] = field(default_factory=list)
    utterance_stack: list[str] = field(default_factory=list)
    last_intent: str | None = None
    last_object: str | None = None
    _UTTERANCE_MAX: int = field(default=5, repr=False)

    def engage(self, hold_seconds: float) -> None:
        # README: follow-up hold capped at 90s so rooms are not open-mic forever.
        capped = min(max(0.0, float(hold_seconds)), _MAX_HOLD_SECONDS)
        self.engaged_until = time.monotonic() + capped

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
        if pending.expired(ttl_seconds=ttl):
            self.clear_pending()
            return None
        return pending

    def expire_pending_if_stale(self, *, ttl_seconds: float | None = None) -> str | None:
        pending = self.pending
        if pending is None:
            return None
        ttl = ttl_seconds if ttl_seconds is not None else pending.ttl_seconds
        if not pending.expired(ttl_seconds=ttl):
            return None
        self.clear_pending()
        return "Na-expire na yung confirm — ulitin mo yung utos."

    def set_pending_clarify(self, message: str, command: str = "") -> None:
        self.pending_clarify = message.strip() or None
        self.pending_clarify_command = command.strip() or None

    def clear_pending_clarify(self) -> None:
        self.pending_clarify = None
        self.pending_clarify_command = None

    def remember_question(self, question: str | None) -> None:
        if question and question.strip():
            self.last_question = question.strip()

    def remember_failure(self, summary: str | None) -> None:
        self.last_failure = (summary or "").strip() or None

    def remember_typed_text(self, text: str | None) -> None:
        if text and text.strip():
            self.last_typed_text = text.strip()

    def remember_choices(self, choices: list[str] | None) -> None:
        cleaned = [item.strip() for item in (choices or []) if item and item.strip()]
        self.last_choices = cleaned[:6]

    def pick_choice(self, index: int) -> str | None:
        if 0 <= index < len(self.last_choices):
            return self.last_choices[index]
        return None

    def push_utterance(self, text: str | None) -> None:
        if not text or not text.strip():
            return
        self.utterance_stack.append(text.strip())
        if len(self.utterance_stack) > self._UTTERANCE_MAX:
            del self.utterance_stack[: len(self.utterance_stack) - self._UTTERANCE_MAX]

    def recent_utterances(self, n: int = 3) -> list[str]:
        return list(self.utterance_stack[-n:])

    def remember_app(self, app: str | None, *, focused: bool = False) -> None:
        if not app:
            return
        name = app.strip().lower()
        if not name:
            return
        if focused:
            self.last_focused_app = name
        else:
            self.last_opened_app = name
            self.last_focused_app = name

    def remember_closed_app(self, app: str | None) -> None:
        if not app:
            return
        name = app.strip().lower()
        if name:
            self.last_closed_app = name
            # Closed app is no longer a typing/focus target.
            if self.last_opened_app == name:
                self.last_opened_app = None
            if self.last_focused_app == name:
                self.last_focused_app = None

    def remember_spotify_query(self, query: str | None) -> None:
        if not query:
            return
        cleaned = query.strip()
        if cleaned:
            self.last_spotify_query = cleaned
            self.remember_app("spotify")

    def typing_target(self) -> str | None:
        """Prefer last opened app, then last focused, for follow-up type commands."""
        return self.last_opened_app or self.last_focused_app

    def remember_intent(self, intent: str | None, obj: str | None = None) -> None:
        cleaned = (intent or "").strip().lower() or None
        self.last_intent = cleaned
        object_text = (obj or "").strip()
        self.last_object = object_text or None

    def remember_plan_summary(self, plan: Plan) -> None:
        bits: list[str] = []
        primary_intent: str | None = None
        primary_object: str | None = None
        for action in plan.actions[:8]:
            app = getattr(action, "app", None)
            bits.append(f"{action.type}:{app}" if app else action.type)
            if getattr(action, "type", None) == "open_app" and app:
                self.remember_app(str(app))
                if primary_intent is None:
                    primary_intent, primary_object = "open_app", str(app)
            if getattr(action, "type", None) == "focus_app" and app:
                self.remember_app(str(app), focused=True)
                if primary_intent is None:
                    primary_intent, primary_object = "focus_app", str(app)
            if getattr(action, "type", None) == "play_spotify":
                self.remember_app("spotify")
                query = getattr(action, "query", None)
                if query:
                    self.remember_spotify_query(str(query))
                if primary_intent is None:
                    primary_intent, primary_object = "play_spotify", str(query or "")
            if getattr(action, "type", None) == "search_web":
                self.remember_app("browser")
                query = getattr(action, "query", None)
                if query:
                    self.last_search_query = str(query)
                if primary_intent is None:
                    primary_intent, primary_object = "search_web", str(query or "")
            if getattr(action, "type", None) == "type_text":
                text = getattr(action, "text", None)
                if text:
                    self.remember_typed_text(str(text))
                if primary_intent is None or primary_intent == "open_app":
                    # Prefer type as intent when open+type chained.
                    primary_intent = "type_text"
                    primary_object = str(text or primary_object or "")
            if getattr(action, "type", None) == "ask_popup":
                message = getattr(action, "message", None)
                if message and plan.reason.endswith("question"):
                    self.remember_question(str(message)[:200])
            if getattr(action, "type", None) == "move_window" and app:
                self.remember_app(str(app), focused=True)
            if getattr(action, "type", None) == "close_window" and app:
                self.remember_closed_app(str(app))
                if primary_intent is None:
                    primary_intent, primary_object = "close_window", str(app)
        if primary_intent:
            self.remember_intent(primary_intent, primary_object)
        self.last_plan_summary = ", ".join(bits)
        self.recovery_used = False

    def reset(self) -> None:
        self.disengage()
        self.clear_pending()
        self.clear_pending_clarify()
        self.last_opened_app = None
        self.last_focused_app = None
        self.last_closed_app = None
        self.last_spotify_query = None
        self.last_plan_summary = ""
        self.last_question = None
        self.last_search_query = None
        self.last_failure = None
        self.recovery_used = False
        self.last_typed_text = None
        self.last_choices = []
        self.utterance_stack = []
        self.last_intent = None
        self.last_object = None


_SESSION = EngineSession()


def get_session() -> EngineSession:
    return _SESSION


def reset_session() -> None:
    _SESSION.reset()
