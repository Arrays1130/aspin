from __future__ import annotations

from aspin.qa import ReplyLang, detect_reply_lang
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
    PressKeys,
    Scroll,
    SearchWeb,
    SpawnWindow,
    TileWindows,
    TypeText,
    Wait,
)


def speakable_status(action: Action, lang: ReplyLang | str | None = None) -> str:
    """Short spoken lines — language-matched when lang is known."""
    if lang == "tl":
        reply: ReplyLang = "tl"
    elif lang == "en":
        reply = "en"
    elif lang is not None:
        reply = detect_reply_lang(str(lang))
    else:
        reply = "en"
    tl = reply == "tl"

    def _label(name: str) -> str:
        cleaned = (name or "").strip()
        if not cleaned:
            return cleaned
        return cleaned[:1].upper() + cleaned[1:]

    if isinstance(action, OpenApp):
        app = _label(action.app)
        return f"Sige, bubuksan ko ang {app}." if tl else f"Okay, opening {app}."
    if isinstance(action, TypeText):
        return "Sige, ita-type ko yan." if tl else "Okay, typing that now."
    if isinstance(action, AskPopup):
        return action.message
    if isinstance(action, SearchWeb):
        query = action.query
        if query.lower().startswith("yt:"):
            q = query[3:].strip()
            return (
                f"Sige, hahanapin ko sa YouTube ang {q}."
                if tl
                else f"Okay, searching YouTube for {q}."
            )
        return (
            f"Sige, hahanapin ko sa Google ang {query}."
            if tl
            else f"Okay, searching Google for {query}."
        )
    if isinstance(action, PlaySpotify):
        song = action.query.strip()
        return (
            f"Okay, Spotify — {song}."
            if tl
            else f"Okay, Spotify — {song}."
        )
    if isinstance(action, TileWindows):
        return "Ilalapit ko ang mga window." if tl else "I'll bring the windows closer."
    if isinstance(action, MoveWindow):
        target = action.app or ("ang window" if tl else "the window")
        if action.app:
            target = _label(action.app) if not tl else action.app
        if action.where == "cursor":
            return (
                f"Iniilipat ang {target} sa cursor."
                if tl
                else f"Dragging {target} to your cursor."
            )
        if action.where == "restore":
            return "Ibinalik ang dating posisyon." if tl else "Restoring the last window position."
        if action.where == "maximize":
            return f"Maki-maximize ang {target}." if tl else f"Maximizing {target}."
        if action.where == "minimize":
            return f"Maki-minimize ang {target}." if tl else f"Minimizing {target}."
        if action.where in {"left", "right"}:
            side = "kaliwa" if action.where == "left" and tl else (
                "kanan" if action.where == "right" and tl else action.where
            )
            return (
                f"Iniilipat ang {target} sa {side}."
                if tl
                else f"Snapping {target} to the {side}."
            )
        return "Ilalapit ko ang mga window." if tl else "I'll bring the windows closer."
    if isinstance(action, FocusApp):
        app = _label(action.app)
        return f"Sige, fina-focus ang {app}." if tl else f"Okay, focusing {app}."
    if isinstance(action, CloseWindow):
        label = action.app or action.title or ("window" if not tl else "window")
        if action.app:
            label = _label(action.app)
        return f"Sige, isasara ko ang {label}." if tl else f"Okay, closing {label}."
    if isinstance(action, Scroll):
        return f"Nagse-scroll {action.direction}." if tl else f"Scrolling {action.direction}."
    if isinstance(action, SpawnWindow):
        app = _label(action.app)
        return (
            f"Nagspa-spawn ng isa pang {app}."
            if tl
            else f"Spawning another {app} window."
        )
    if isinstance(action, ClickUi):
        return f"Kini-click ang {action.name}." if tl else f"Clicking {action.name}."
    if isinstance(action, ClickAt):
        if action.at_cursor:
            return "Kini-click kung nasaan ang cursor." if tl else "Clicking where your cursor is."
        return f"Kini-click sa {action.x},{action.y}." if tl else f"Clicking at {action.x},{action.y}."
    if isinstance(action, FocusWindow):
        return f"Fina-focus ang {action.title}." if tl else f"Focusing {action.title}."
    if isinstance(action, PressKeys):
        keys = [k.lower() for k in action.keys]
        joined = "+".join(keys)
        if keys == ["playpause"] or keys == ["space"]:
            return "Ipa-pause / play." if tl else "Toggling play/pause."
        if keys == ["nexttrack"]:
            return "Susunod na kanta." if tl else "Next track."
        if keys == ["prevtrack"]:
            return "Previous na kanta." if tl else "Previous track."
        if keys == ["ctrl", "z"]:
            return "Iu-undo." if tl else "Undoing."
        if "volumemute" in keys:
            return "Ima-mute." if tl else "Muting."
        if "volumeup" in keys:
            return "Tataasan ang volume." if tl else "Turning volume up."
        if "volumedown" in keys:
            return "Babaan ang volume." if tl else "Turning volume down."
        return f"Pipindutin: {joined}." if tl else f"Pressing {joined}."
    if isinstance(action, Wait):
        return ""
    if isinstance(action, Caption):
        return ""
    return ""


def speakable_ack(plan: Plan, lang: ReplyLang | str | None = None) -> str:
    if plan.reason == "video-demo":
        return "Okay. Demo time." if lang == "en" else "Sige. Demo time."
    if plan.reason.endswith("question") or (
        len(plan.actions) == 1 and plan.actions[0].type == "ask_popup"
    ):
        return ""
    reply: ReplyLang = "tl" if lang == "tl" else "en"
    return "Sige, gawin natin." if reply == "tl" else "Got it — on it."


def speakable_plan(plan: Plan, lang: ReplyLang | str | None = None) -> str:
    if plan.reason == "video-demo":
        return speakable_ack(plan, lang)
    parts = [speakable_status(action, lang) for action in plan.actions]
    spoken = " ".join(part for part in parts if part)
    if spoken:
        return spoken
    ack = speakable_ack(plan, lang)
    return ack or ("Sige." if lang == "tl" else "Okay.")
