from __future__ import annotations

from aspin.types import (
    Action,
    AskPopup,
    Caption,
    ClickAt,
    ClickUi,
    CloseWindow,
    FocusApp,
    FocusWindow,
    MoveWindow,
    OpenApp,
    Plan,
    PlaySpotify,
    Scroll,
    SearchWeb,
    SpawnWindow,
    TileWindows,
    TypeText,
)


def speakable_status(action: Action) -> str:
    """Short Taglish lines — English words + Tagalog particles, easy for TTS."""
    if isinstance(action, OpenApp):
        return f"Sige. Opening {action.app}."
    if isinstance(action, TypeText):
        return "Typing now."
    if isinstance(action, AskPopup):
        return action.message
    if isinstance(action, SearchWeb):
        query = action.query
        if query.lower().startswith("yt:"):
            return f"Searching YouTube for {query[3:].strip()}."
        return f"Searching Google for {query}."
    if isinstance(action, PlaySpotify):
        return f"Playing {action.query} on Spotify."
    if isinstance(action, TileWindows):
        return "I'll bring the windows closer."
    if isinstance(action, MoveWindow):
        if action.where == "cursor":
            target = action.app or "the window"
            return f"Dragging {target} to your cursor."
        if action.where == "restore":
            return "Restoring the last window position."
        if action.where == "maximize":
            target = action.app or "the window"
            return f"Maximizing {target}."
        if action.where == "minimize":
            target = action.app or "the window"
            return f"Minimizing {target}."
        if action.where in {"left", "right"}:
            target = action.app or "the window"
            side = "left" if action.where == "left" else "right"
            return f"Snapping {target} to the {side}."
        return "I'll bring the windows closer."
    if isinstance(action, FocusApp):
        return f"Focusing {action.app}."
    if isinstance(action, CloseWindow):
        return f"Closing {action.app}."
    if isinstance(action, Scroll):
        return f"Scrolling {action.direction}."
    if isinstance(action, SpawnWindow):
        return f"Spawning another {action.app} window."
    if isinstance(action, ClickUi):
        return f"Clicking {action.name}."
    if isinstance(action, ClickAt):
        if action.at_cursor:
            return "Clicking where your cursor is."
        return f"Clicking at {action.x},{action.y}."
    if isinstance(action, FocusWindow):
        return f"Focusing {action.title}."
    if isinstance(action, Caption):
        return ""
    return ""


def speakable_ack(plan: Plan) -> str:
    if plan.reason == "video-demo":
        return "Sige. Demo time."
    if plan.reason.startswith("heuristic question") or (
        len(plan.actions) == 1 and plan.actions[0].type == "ask_popup"
    ):
        return ""
    return "Sige, on it."


def speakable_plan(plan: Plan) -> str:
    ack = speakable_ack(plan)
    if plan.reason == "video-demo":
        return ack
    parts = [speakable_status(action) for action in plan.actions]
    spoken = " ".join(part for part in parts if part)
    if ack and spoken:
        return f"{ack} {spoken}"
    return spoken or ack or "Sige."
