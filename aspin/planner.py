from __future__ import annotations

import json
import os
import re
import time

from aspin.apps import find_apps, get_spec, normalize_app, wrap_typed_text
from aspin.bus import emit, log
from aspin.choreography import is_demo_command, video_demo_plan
from aspin.config import Config
from aspin.dbg import agent_log
from aspin.llm import chat_json, ollama_available
from aspin.normalize import cleanup_transcript, is_likely_garbage
from aspin.confirm import transcript_was_repaired
from aspin.perceive import app_visible, describe_desktop, describe_foreground_ui
from aspin.qa import is_knowledge_question, question_plan as qa_question_plan
from aspin.safety import ALLOWED_TYPES
from aspin.types import (
    Action,
    AskPopup,
    ClickAt,
    ClickUi,
    CloseWindow,
    FocusApp,
    MoveWindow,
    OpenApp,
    Plan,
    PlaySpotify,
    PressKeys,
    SearchWeb,
    Scroll,
    SpawnWindow,
    TileWindows,
    TypeText,
    Wait,
    parse_action,
)

_SYSTEM = """You are CAST, a local Windows computer-use planner.
The user speaks English, Tagalog, or Taglish. Decode messy speech.
Return JSON only: {"actions":[...],"reason":"short"}.
Allowed action types:
open_app, wait, type_text, press_keys, click_ui, click_at, focus_window, focus_app,
close_window, scroll, spawn_window, move_window, search_web, play_spotify,
tile_windows, ask_popup, caption.
Known apps: terminal, notepad, browser, chrome, edge, spotify, explorer, calculator,
paint, vscode, youtube, discord, word, excel, outlook, photos, powershell.
Rules:
- Prefer 1-4 actions. After open_app, wait 0.8s before type_text or click_ui.
- Questions, explanations, jokes, facts → one ask_popup with a Taglish answer (2-4 sentences).
- Follow-ups reuse the last plan's app.
- Move a window to the mouse: {"type":"move_window","where":"cursor","app":"spotify"}.
- Maximize/minimize/snap: move_window where maximize|minimize|left|right.
- Search Google: search_web. YouTube search query must start with "yt:".
- Play music: play_spotify with the song or artist name.
- click_at with at_cursor true clicks the mouse pointer.
- Never delete, send, purchase, shut down, or change settings.
Examples:
User: buksan ang notepad at i-type hello
{"actions":[{"type":"open_app","app":"notepad"},{"type":"wait","seconds":0.8},{"type":"type_text","text":"hello","press_enter":false}],"reason":"open+type"}
User: ano ang photosynthesis
{"actions":[{"type":"ask_popup","title":"CAST","message":"Photosynthesis ay proseso ng plants na ginagawang sugar at oxygen ang light, water, at CO2."}],"reason":"qa"}
User: ilipat mo yung chrome dito
{"actions":[{"type":"move_window","where":"cursor","app":"chrome"}],"reason":"move"}
"""

_OPEN_TYPE = re.compile(
    r"(?:(?:can you|could you|please|pwede(?:\s+mo)?(?:\s+bang)?)\s+)?"
    r"(?:open|launch|start|buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?)\s+(?P<app>.+?)\s+"
    r"(?:(?:and|at|tapos|then|saka)\s+)?"
    r"(?:(?:please|paki)?\s*)?(?:type|i-?type(?:\s+mo)?|mag-?type|magpa-?print(?:\s+ng)?)\s+(?P<text>.+)$",
    re.IGNORECASE,
)
_OPEN = re.compile(
    r"^(?:(?:can you|could you|please|pwede(?:\s+mo)?(?:\s+bang)?)\s+)?"
    r"(?:open|opens|launch|start|buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?)\s+(?P<app>.+)$",
    re.IGNORECASE,
)
_OPEN_VERB = re.compile(
    r"\b(open|opens|opening|launch|start|buksan(?:\s+mo)?)\b",
    re.IGNORECASE,
)
_LOOKUP = re.compile(
    r"^(?:(?:look up|search(?:\s+for)?|google|hanapin(?:\s+mo)?(?:\s+sa\s+google)?)\s+)"
    r"(?:for\s+)?(?P<query>.+?)(?:\s+on\s+google)?$",
    re.IGNORECASE,
)
_YOUTUBE = re.compile(
    r"\b(youtube|you tube|watch on youtube)\b",
    re.IGNORECASE,
)
_YOUTUBE_SEARCH_PREFIX = re.compile(
    r"^(?:search|hanapin(?:\s+mo)?)\s+(?:(?:on|sa)\s+)?(?:youtube|yt|you tube)"
    r"(?:\s+for)?\s+(?P<query>.+)$",
    re.IGNORECASE,
)
_YOUTUBE_SEARCH_SUFFIX = re.compile(
    r"^(?:search|hanapin(?:\s+mo)?)\s+(?:for\s+)?(?P<query>.+?)\s+(?:on|sa)\s+"
    r"(?:youtube|yt|you tube)$",
    re.IGNORECASE,
)
_TYPE = re.compile(
    r"^(?:type|i-?type|mag-?type|isulat|i-?sulat|input|i-?input|import|write)\s+(?:in\s+)?(?P<text>.+)$",
    re.IGNORECASE,
)
_TYPE_IN_APP = re.compile(
    r"^(?:type|i-?type|mag-?type)\s+(?P<text>.+?)\s+(?:in|on|sa)\s+(?:the\s+|ang\s+|yung\s+)?"
    r"(?P<app>file explorer|windows explorer|terminal|notepad|browser|chrome|edge|"
    r"cmd|powershell|word|excel|explorer)\s*$",
    re.IGNORECASE,
)
_IN_APP_TYPE = re.compile(
    r"(?:(?:open|buksan|in|on|sa)\s+(?:the\s+|ang\s+|yung\s+)?)?(?P<app>file explorer|"
    r"windows explorer|terminal|notepad|browser|chrome|edge|cmd|powershell|word|excel|explorer)"
    r"\s+(?:and\s+)?(?:type|i-?type)\s+(?P<text>.+)$",
    re.IGNORECASE,
)
_QUESTION = re.compile(
    r"^\s*(?:what(?:'s| is)|ano(?:\s+ba)?(?:\s+ang)?)\s+(?P<topic>.+?)\s*\??\s*$",
    re.IGNORECASE,
)
_WHO_QUESTION = re.compile(
    r"^\s*(?:sino|who(?:'s| is))\s+(?:ang|yung|the)?\s*(?P<topic>.+?)\s*\??\s*$",
    re.IGNORECASE,
)
_SEARCH = re.compile(
    r"^(?:(?:search|google|hanapin(?:\s+mo)?(?:\s+sa\s+google)?|maghanap(?:\s+sa\s+google)?)\s+(?:for\s+)?)(?P<query>.+?)(?:\s+on\s+google)?$",
    re.IGNORECASE,
)
_PLAY = re.compile(
    r"^(?:play|patugtog(?:\s+mo)?(?:\s+ng)?|patugtugin|tugtog(?:\s+ng)?)\s+(?P<query>.+?)(?:\s+(?:on|sa)\s+spotify)?$",
    re.IGNORECASE,
)
_TILE = re.compile(
    r"\b(tile|arrange|snap|ilapit|i-?rearrange|side by side)\b",
    re.IGNORECASE,
)
_SPAWN = re.compile(
    r"\b(nag spawn|spawn window|mag-?spawn|i-?spawn)\b",
    re.IGNORECASE,
)
_WHERE_CURSOR = (
    r"(?:"
    r"here|dito|there|diyan|"
    r"(?:to|sa)\s+(?:my\s+|the\s+|yung\s+)*(?:cursor|mouse|pointer)(?:\s+ko)?|"
    r"(?:kung\s+)?(?:na)?saan(?:\s+yung)?\s+"
    r"(?:naka[\s-]*(?:tuto[ck]|point|tutok)\s+(?:yung\s+)?)?(?:cursor|mouse|pointer)(?:\s+ko)?|"
    r"naka[\s-]*(?:tuto[ck]|point|tutok)(?:\s+(?:ang|yung)\s+cursor(?:\s+ko)?)?"
    r")"
)
_MOVE_VERB = (
    r"(?:(?:e-?|i-?)?move|imove|ilipat(?:\s+mo)?|ilagay(?:\s+mo)?|dalhin(?:\s+mo)?|bring|drag)"
)
_MOVE_APP_TO_CURSOR = re.compile(
    r"(?:(?:please|paki|pwede(?:\s+mo)?(?:\s+bang)?)\s+)?"
    + _MOVE_VERB
    + r"\s+"
    r"(?:(?:ang|yung|si|the|mo)\s+)*(?P<app>.+?)\s+"
    + _WHERE_CURSOR,
    re.IGNORECASE,
)
_MOVE_HERE_BARE = re.compile(
    r"(?:(?:please|paki|pwede(?:\s+mo)?(?:\s+bang)?)\s+)?"
    + _MOVE_VERB
    + r"\s+"
    r"(?:(?:ito|yan|that|this|it)|(?:mo\s+)?(?:dito|here)|"
    r"(?:sa|to)\s+(?:the\s+|yung\s+|my\s+)?(?:cursor|mouse|pointer|dito|here)(?:\s+ko)?)",
    re.IGNORECASE,
)
_MOVE_VERB_RE = re.compile(r"\b" + _MOVE_VERB + r"\b", re.IGNORECASE)
_MAXIMIZE = re.compile(
    r"\b(?:i-?maximize|maximize|i-?full\s*screen|fullscreen|i-?palakihin)\b",
    re.IGNORECASE,
)
_MINIMIZE = re.compile(
    r"\b(?:i-?minimize|minimize|i-?hide|itago|i-?tago)\b",
    re.IGNORECASE,
)
_SNAP_LEFT = re.compile(r"\b(?:snap\s+left|ilagay\s+sa\s+kaliwa|sa\s+kaliwa)\b", re.IGNORECASE)
_SNAP_RIGHT = re.compile(r"\b(?:snap\s+right|ilagay\s+sa\s+kanan|sa\s+kanan)\b", re.IGNORECASE)
_CLICK_HERE = re.compile(
    r"\b(?:(?:click|i-?click|pindutin(?:\s+mo)?)\s+(?:dito|here|kung\s+naka\s+tutok)|"
    r"click\s+the\s+cursor)\b",
    re.IGNORECASE,
)
_REPEAT = re.compile(r"^(?:ulitin|gawin\s+mo\s+ulit|repeat|do\s+it\s+again)$", re.IGNORECASE)
_FOCUS_APP = re.compile(
    r"^(?:focus|switch to|lipat sa|pumunta sa|balik sa)\s+(?P<app>.+)$",
    re.IGNORECASE,
)
_CLOSE_APP = re.compile(r"\b(?:close|isara|i-?close)\s+(?P<app>.+)$", re.IGNORECASE)
_SCROLL_DOWN = re.compile(r"\b(?:scroll down|i-?scroll down|mag-scroll down|ibaba)\b", re.IGNORECASE)
_SCROLL_UP = re.compile(r"\b(?:scroll up|i-?scroll up|mag-scroll up|itaas)\b", re.IGNORECASE)
_PASTE = re.compile(r"^(?:paste|i-?paste|idikit|mag-paste)$", re.IGNORECASE)
_SELECT_ALL = re.compile(r"\b(?:select all|piliin lahat|i-?select all)\b", re.IGNORECASE)
_UNDO_KEYS = re.compile(r"^(?:undo|i-?undo)$", re.IGNORECASE)
_UNDO_MOVE = re.compile(r"\b(?:undo move|ibalik yung window|balik sa dati)\b", re.IGNORECASE)
_VOLUME_MUTE = re.compile(r"\b(?:mute|i-?mute|tahimik)\b", re.IGNORECASE)
_VOLUME_UP = re.compile(r"\b(?:volume up|lakasan|taasan volume)\b", re.IGNORECASE)
_VOLUME_DOWN = re.compile(r"\b(?:volume down|hinaan|babaan volume)\b", re.IGNORECASE)
_PRONOUN_APP = {"it", "ito", "yan", "this", "that", "window", "windows", "mo", "ang", "yung", "si", "the"}
_SPLIT = re.compile(r"\s+(?:tapos|saka|and then|then)\s+", re.IGNORECASE)
_INTENT_SPLIT = re.compile(
    r"\s+(?=(?:"
    r"buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?|"
    r"open|launch|start|"
    r"patugtog(?:\s+mo)?(?:\s+ng)?|patugtugin|tugtog|play|"
    r"search|hanapin|maghanap|"
    r"ilapit|tile|arrange|"
    r"ilipat|ilagay|dalhin|(?:e-?|i-?)?move|drag|"
    r"i-?maximize|maximize|i-?minimize|minimize|snap|click|ulitin|"
    r"ano(?:\s+ba)?(?:\s+ang)?|what(?:'s| is)|"
    r"nag spawn|spawn"
    r")\b)",
    re.IGNORECASE,
)
_OPEN_PAIR = re.compile(
    r"^(?:buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?|open|launch|start)\s+"
    r"(?P<a>.+?)\s+(?:at|and)\s+(?P<b>.+)$",
    re.IGNORECASE,
)


_CLARIFY = (
    "Hindi ko sure. Ulitin mo — CAST open Spotify."
)
_CLICK_FOLLOW = re.compile(
    r"^(?:click|i-?click|pindutin(?:\s+mo)?)\s+(?:that|yan|ito|this|play)\s*$",
    re.IGNORECASE,
)
_SONG_PREFIX = re.compile(
    r"^(?:(?:ito|iyan|yan|etong|itong)\s+)?"
    r"(?:(?:yung|ang|si|the|a)\s+)?"
    r"(?:(?:kanta|song|title)\s+(?:na\s+|ng\s+)?)?",
    re.IGNORECASE,
)
_NOT_SONG = re.compile(
    r"\b("
    r"open|buksan|launch|type|i-?type|search|hanapin|click|pindutin|"
    r"move|ilipat|focus|close|isara|scroll|paste|mute|volume|"
    r"ano|what|sino|who|explain|demo|ulitin"
    r")\b",
    re.IGNORECASE,
)
_LAST_PLAN: Plan | None = None
_LAST_SUCCESS_PLAN: Plan | None = None
_LAST_UTTERANCE = ""
_MUSIC_CONTEXT = False
_CONTEXT_AT = 0.0
_CONTEXT_TTL_SECONDS = 90.0


def _touch_context() -> None:
    global _CONTEXT_AT
    _CONTEXT_AT = time.monotonic()


def _context_fresh() -> bool:
    if _CONTEXT_AT <= 0:
        return False
    return (time.monotonic() - _CONTEXT_AT) <= _CONTEXT_TTL_SECONDS


def _spotify_action(action: Action) -> bool:
    if isinstance(action, PlaySpotify):
        return True
    app = getattr(action, "app", None)
    return isinstance(action, (OpenApp, FocusApp)) and app == "spotify"


def _update_music_context(plan: Plan) -> None:
    global _MUSIC_CONTEXT
    if any(_spotify_action(action) for action in plan.actions):
        _MUSIC_CONTEXT = True
        return
    if any(isinstance(action, OpenApp) and action.app != "spotify" for action in plan.actions):
        _MUSIC_CONTEXT = False


def remember_plan(plan: Plan) -> None:
    global _LAST_PLAN
    if not plan.actions:
        return
    if len(plan.actions) == 1 and isinstance(plan.actions[0], AskPopup):
        return
    _LAST_PLAN = plan
    _touch_context()
    _update_music_context(plan)


def remember_success(plan: Plan) -> None:
    global _LAST_SUCCESS_PLAN
    if not plan.actions:
        return
    if plan.reason in {"clarify", "repeat"}:
        return
    _LAST_SUCCESS_PLAN = plan
    _touch_context()
    _update_music_context(plan)


def last_success_plan() -> Plan | None:
    if not _context_fresh():
        return None
    return _LAST_SUCCESS_PLAN


def last_plan() -> Plan | None:
    if not _context_fresh():
        return None
    return _LAST_PLAN


def music_context() -> bool:
    return _MUSIC_CONTEXT and _context_fresh()


def _plan_app(plan: Plan | None) -> str | None:
    if plan is None:
        return None
    for action in reversed(plan.actions):
        if isinstance(action, OpenApp) and action.app:
            return action.app
        if isinstance(action, PlaySpotify):
            return "spotify"
        if isinstance(action, MoveWindow) and action.app:
            return action.app
        if isinstance(action, SearchWeb):
            return "browser"
    return None


def _target_app(text: str, fallback_app: str | None = None) -> str | None:
    apps = find_apps(text)
    if apps:
        return apps[0]
    return fallback_app or _plan_app(last_plan())


def _window_control_plan(text: str, fallback_app: str | None = None) -> Plan | None:
    stripped = text.strip()
    if _REPEAT.match(stripped):
        last = last_success_plan()
        if last is not None:
            return Plan(actions=list(last.actions), reason="repeat", source="heuristic")
        return None
    if _UNDO_MOVE.search(text):
        return Plan(
            actions=[MoveWindow(where="restore")],
            reason="heuristic undo move",
            source="heuristic",
        )
    if _UNDO_KEYS.match(stripped):
        return Plan(actions=[PressKeys(keys=["ctrl", "z"])], reason="heuristic undo", source="heuristic")
    if _PASTE.match(stripped):
        return Plan(actions=[PressKeys(keys=["ctrl", "v"])], reason="heuristic paste", source="heuristic")
    if _SELECT_ALL.search(text):
        return Plan(actions=[PressKeys(keys=["ctrl", "a"])], reason="heuristic select all", source="heuristic")
    if _SCROLL_DOWN.search(text):
        return Plan(actions=[Scroll(direction="down")], reason="heuristic scroll", source="heuristic")
    if _SCROLL_UP.search(text):
        return Plan(actions=[Scroll(direction="up")], reason="heuristic scroll", source="heuristic")
    if _VOLUME_MUTE.search(text):
        return Plan(actions=[PressKeys(keys=["volumemute"])], reason="heuristic volume", source="heuristic")
    if _VOLUME_UP.search(text):
        return Plan(actions=[PressKeys(keys=["volumeup"])], reason="heuristic volume", source="heuristic")
    if _VOLUME_DOWN.search(text):
        return Plan(actions=[PressKeys(keys=["volumedown"])], reason="heuristic volume", source="heuristic")
    if stripped.lower().strip(".") in {"play", "patugtog", "tugtog", "i-play", "iplay"}:
        last = last_success_plan() or _LAST_PLAN
        if last is not None:
            for action in last.actions:
                if isinstance(action, PlaySpotify):
                    return Plan(
                        actions=[PlaySpotify(query=action.query)],
                        reason="heuristic spotify resume",
                        source="heuristic",
                    )
            if any(isinstance(a, OpenApp) and a.app == "spotify" for a in last.actions):
                return Plan(
                    actions=[PressKeys(keys=["playpause"])],
                    reason="heuristic spotify play",
                    source="heuristic",
                )
        return Plan(
            actions=[PressKeys(keys=["playpause"])],
            reason="heuristic playpause",
            source="heuristic",
        )
    match = _FOCUS_APP.match(stripped)
    if match:
        app = normalize_app(match.group("app"))
        if get_spec(app):
            return Plan(actions=[FocusApp(app=app)], reason="heuristic focus", source="heuristic")
    match = _CLOSE_APP.search(text)
    if match and not _OPEN_VERB.search(text):
        app = normalize_app(match.group("app"))
        if get_spec(app):
            return Plan(actions=[CloseWindow(app=app)], reason="heuristic close", source="heuristic")
    if _CLICK_HERE.search(text):
        return Plan(actions=[ClickAt(at_cursor=True)], reason="heuristic click cursor", source="heuristic")
    app = _target_app(text, fallback_app)
    if _MAXIMIZE.search(text) and not _OPEN_VERB.search(text) and app:
        return Plan(
            actions=[MoveWindow(where="maximize", app=app)],
            reason="heuristic maximize",
            source="heuristic",
        )
    if _MINIMIZE.search(text) and not _OPEN_VERB.search(text) and app:
        return Plan(
            actions=[MoveWindow(where="minimize", app=app)],
            reason="heuristic minimize",
            source="heuristic",
        )
    if _SNAP_LEFT.search(text) and app:
        return Plan(
            actions=[MoveWindow(where="left", app=app)],
            reason="heuristic snap",
            source="heuristic",
        )
    if _SNAP_RIGHT.search(text) and app:
        return Plan(
            actions=[MoveWindow(where="right", app=app)],
            reason="heuristic snap",
            source="heuristic",
        )
    return None


def _move_cursor_action(app: str) -> Plan:
    return Plan(
        actions=[MoveWindow(where="cursor", app=app)],
        reason="heuristic move cursor",
        source="heuristic",
    )


def _cursor_move_plan(text: str, fallback_app: str | None = None) -> Plan | None:
    match = _MOVE_APP_TO_CURSOR.search(text)
    if match:
        app = normalize_app(match.group("app"))
        if app in _PRONOUN_APP:
            app = fallback_app or _plan_app(last_plan()) or ""
        if app and get_spec(app):
            return _move_cursor_action(app)
        if app:
            apps = find_apps(app) or find_apps(text)
            if apps:
                return _move_cursor_action(apps[0])
        return None
    if _MOVE_HERE_BARE.search(text):
        app = fallback_app or _plan_app(last_plan())
        if not app:
            apps = find_apps(text)
            app = apps[0] if apps else None
        if not app:
            return None
        return _move_cursor_action(app)
    apps = find_apps(text)
    place = re.search(
        r"\b(here|dito|diyan|cursor|mouse|pointer|nakatutok|naka[\s-]*tuto[ck]|tutok|tutuk)\b",
        text,
        re.I,
    )
    if apps and place and not _OPEN_VERB.search(text) and not _PLAY.search(text):
        return _move_cursor_action(apps[0])
    if _MOVE_VERB_RE.search(text) and not _OPEN_VERB.search(text):
        app = (apps[0] if apps else None) or fallback_app or _plan_app(last_plan())
        if app:
            return _move_cursor_action(app)
    last = fallback_app or _plan_app(last_plan())
    if apps and last and apps[0] == last and not _OPEN_VERB.search(text) and not _PLAY.search(text):
        leftover = _text_without_apps(text)
        if leftover and not _TYPE.match(text):
            return _move_cursor_action(apps[0])
    return None


def _text_without_apps(text: str) -> str:
    remaining = text
    for app in find_apps(text):
        remaining = re.sub(rf"\b{re.escape(app)}\b", " ", remaining, flags=re.I)
    remaining = re.sub(
        r"\b(windows terminal|command prompt|console|wt|cmd)\b",
        " ",
        remaining,
        flags=re.I,
    )
    remaining = re.sub(r"\b(ang|yung|si|the|mo)\b", " ", remaining, flags=re.I)
    return re.sub(r"\s+", " ", remaining).strip()


def _bare_open_plan(text: str) -> Plan | None:
    if _OPEN_VERB.search(text) or _MOVE_VERB_RE.search(text) or _TYPE.match(text):
        return None
    apps = find_apps(text)
    if len(apps) != 1:
        return None
    if _text_without_apps(text):
        return None
    return Plan(
        actions=[OpenApp(app=apps[0])],
        reason="heuristic open",
        source="heuristic",
    )


def _clarify_plan() -> Plan:
    return Plan(
        actions=[AskPopup(title="CAST", message=_CLARIFY)],
        reason="clarify",
        source="heuristic",
    )


def _followup_plan(text: str) -> Plan | None:
    last = _LAST_PLAN
    if last is None or not last.actions:
        repeated = _window_control_plan(text)
        return repeated
    control = _window_control_plan(text)
    if control is not None:
        return control
    if _CLICK_FOLLOW.match(text):
        name = "Play"
        for action in reversed(last.actions):
            if isinstance(action, ClickUi):
                name = action.name
                break
        return Plan(actions=[ClickUi(name=name)], reason="follow-up click", source="heuristic")
    moved = _cursor_move_plan(text)
    if moved is not None:
        return moved
    match = _TYPE.match(text)
    if match and not _TYPE_IN_APP.match(text) and not _IN_APP_TYPE.search(text):
        app = _plan_app(last)
        if app:
            return _type_in_app(app, match.group("text"))
        return Plan(
            actions=[TypeText(text=_strip_quotes(match.group("text")), press_enter=False)],
            reason="follow-up type",
            source="heuristic",
        )
    if re.search(r"\b(hello world|hello word)\b", text, re.I) and not _OPEN_VERB.search(text):
        app = _plan_app(last) or "terminal"
        return _type_in_app(app, "hello world")
    song = _followup_song_plan(text)
    if song is not None:
        return song
    return None


def _in_music_context() -> bool:
    if not _context_fresh():
        return False
    if _MUSIC_CONTEXT:
        return True
    for plan in (last_success_plan(), last_plan()):
        if plan is None:
            continue
        if any(_spotify_action(action) for action in plan.actions):
            return True
    return False


def _followup_song_plan(text: str) -> Plan | None:
    if not _in_music_context():
        return None
    if is_knowledge_question(text) or _NOT_SONG.search(text):
        return None
    query = _SONG_PREFIX.sub("", text).strip().strip("\"'")
    query = re.sub(r"\s+(?:sa|on)\s+spotify$", "", query, flags=re.I).strip()
    if not query or query.lower() in {"spotify", "play", "patugtog", "tugtog"}:
        return None
    apps = find_apps(query)
    leftover = _text_without_apps(query)
    if apps and not leftover:
        return None
    if is_likely_garbage(query):
        return None
    return Plan(
        actions=[PlaySpotify(query=query)],
        reason="follow-up spotify title",
        source="heuristic",
    )


def _strip_quotes(text: str) -> str:
    return text.strip().strip("\"'")


def _question_plan(config: Config, topic: str, *, full_text: str | None = None) -> Plan:
    return qa_question_plan(config, full_text or topic)


def _type_in_app(app: str, text: str) -> Plan:
    app = normalize_app(app)
    typed = wrap_typed_text(app, _strip_quotes(text))
    press_enter = app in {"terminal", "powershell", "browser", "chrome", "edge", "cmd"}
    typed_action = TypeText(text=typed, press_enter=press_enter)
    if app_visible(app):
        return Plan(
            actions=[OpenApp(app=app), typed_action],
            reason="heuristic type",
            source="heuristic",
        )
    return Plan(
        actions=[
            OpenApp(app=app),
            Wait(seconds=0.12),
            typed_action,
        ],
        reason="heuristic open+type",
        source="heuristic",
    )


def _open_and_type(app: str, text: str) -> Plan:
    return _type_in_app(app, text)


def _plan_open_apps(text: str) -> Plan | None:
    apps = find_apps(text)
    if not apps:
        return None
    has_hello = bool(re.search(r"\bhello world\b", text, re.I))
    actions: list[Action] = []
    typed = False
    for app in apps:
        if actions:
            actions.append(Wait(seconds=0.15))
        actions.append(OpenApp(app=app))
        if has_hello and not typed and app in {"terminal", "powershell"}:
            actions.append(Wait(seconds=0.12))
            actions.append(
                TypeText(text=wrap_typed_text(app, "hello world"), press_enter=True)
            )
            typed = True
    if has_hello and not typed:
        return _open_and_type("terminal", "hello world")
    reason = "heuristic open+type" if typed else "heuristic open"
    if len(apps) > 1 and not typed:
        reason = "heuristic open many"
    return Plan(actions=actions, reason=reason, source="heuristic")


def _youtube_query(text: str) -> str | None:
    match = _YOUTUBE_SEARCH_PREFIX.match(text) or _YOUTUBE_SEARCH_SUFFIX.match(text)
    if not match:
        return None
    query = _strip_quotes(match.group("query"))
    query = re.sub(r"\s+(?:on|sa)\s+(?:youtube|yt|you tube)$", "", query, flags=re.I).strip()
    return query or None


def _play_query(text: str) -> str | None:
    match = re.search(
        r"\b(?:play|patugtog(?:\s+mo)?(?:\s+ng)?|patugtugin|tugtog(?:\s+ng)?|"
        r"kanta(?:hin)?(?:\s+mo)?(?:\s+ng)?)\s+(?P<query>.+?)"
        r"(?:\s+(?:on|sa)\s+spotify)?\s*$",
        text,
        re.I,
    )
    if not match:
        return None
    query = _strip_quotes(match.group("query"))
    query = re.sub(r"^(?:a\s+)?songs?\s+", "", query, flags=re.I)
    query = re.sub(r"\s+on\s+spotify$", "", query, flags=re.I).strip()
    return query or None


def _keyword_plan(text: str) -> Plan | None:
    moved = _cursor_move_plan(text)
    if moved is not None:
        return moved
    lower = text.lower()
    if re.search(r"\b(hello world|hello word)\b", lower):
        app = "terminal" if re.search(r"\b(terminal|cmd|powershell|console)\b", lower) else (
            _plan_app(last_plan()) or "terminal"
        )
        return _type_in_app(app, "hello world")
    if re.search(r"\bdemo\b", lower):
        return video_demo_plan()
    query = _play_query(text)
    if query and "type" not in lower:
        return Plan(
            actions=[PlaySpotify(query=query)],
            reason="heuristic spotify",
            source="heuristic",
        )
    yt_query = _youtube_query(text)
    if yt_query:
        return Plan(
            actions=[SearchWeb(query=f"yt:{yt_query}")],
            reason="heuristic youtube",
            source="heuristic",
        )
    if _OPEN_VERB.search(text):
        opened = _plan_open_apps(text)
        if opened:
            return opened
    return _bare_open_plan(text)


def _single_heuristic(text: str, config: Config | None = None, fallback_app: str | None = None) -> Plan | None:
    control = _window_control_plan(text, fallback_app)
    if control is not None:
        return control

    match = _QUESTION.match(text)
    if match:
        topic = match.group("topic").strip().strip("?\"'")
        return _question_plan(config or Config(), topic, full_text=text)

    match = _WHO_QUESTION.match(text)
    if match:
        topic = match.group("topic").strip().strip("?\"'")
        return _question_plan(config or Config(), topic, full_text=text)

    if is_knowledge_question(text):
        return _question_plan(config or Config(), text, full_text=text)

    moved = _cursor_move_plan(text, fallback_app)
    if moved is not None:
        return moved

    if _SPAWN.search(text) and not _OPEN_TYPE.search(text) and not _PLAY.match(text):
        return Plan(
            actions=[SpawnWindow(app="notepad")],
            reason="heuristic spawn",
            source="heuristic",
        )

    if _TILE.search(text) and not _OPEN_TYPE.search(text) and not _PLAY.match(text):
        return Plan(
            actions=[TileWindows(layout="side_by_side")],
            reason="heuristic tile",
            source="heuristic",
        )

    pair = _OPEN_PAIR.match(text)
    if pair:
        first = normalize_app(pair.group("a"))
        second = normalize_app(pair.group("b"))
        if get_spec(first) and get_spec(second):
            return Plan(
                actions=[
                    OpenApp(app=first),
                    Wait(seconds=0.15),
                    OpenApp(app=second),
                ],
                reason="heuristic open pair",
                source="heuristic",
            )

    query = _play_query(text)
    if query and "type" not in text.lower():
        return Plan(
            actions=[PlaySpotify(query=query)],
            reason="heuristic spotify",
            source="heuristic",
        )

    yt_query = _youtube_query(text)
    if yt_query:
        return Plan(
            actions=[SearchWeb(query=f"yt:{yt_query}")],
            reason="heuristic youtube",
            source="heuristic",
        )

    match = _LOOKUP.match(text) or _SEARCH.match(text)
    if match:
        return Plan(
            actions=[SearchWeb(query=_strip_quotes(match.group("query")))],
            reason="heuristic search",
            source="heuristic",
        )

    if _YOUTUBE.search(text) and _OPEN_VERB.search(text):
        return Plan(actions=[OpenApp(app="youtube")], reason="heuristic open", source="heuristic")

    match = _TYPE_IN_APP.match(text)
    if match:
        return _open_and_type(match.group("app"), match.group("text"))

    match = _IN_APP_TYPE.search(text)
    if match:
        return _open_and_type(match.group("app"), match.group("text"))

    match = _OPEN_TYPE.search(text)
    if match:
        return _open_and_type(match.group("app"), match.group("text"))

    match = _OPEN.match(text)
    if match:
        app = normalize_app(match.group("app"))
        if get_spec(app):
            return Plan(
                actions=[OpenApp(app=app)],
                reason="heuristic open",
                source="heuristic",
            )
        opened = _plan_open_apps(text)
        if opened:
            return opened

    if _OPEN_VERB.search(text):
        opened = _plan_open_apps(text)
        if opened:
            return opened

    bare = _bare_open_plan(text)
    if bare is not None:
        return bare

    match = _TYPE.match(text)
    if match:
        app = _plan_app(last_plan())
        if not app and app_visible("terminal"):
            app = "terminal"
        if app:
            return _type_in_app(app, match.group("text"))
        typed = wrap_typed_text("notepad", _strip_quotes(match.group("text")))
        return Plan(
            actions=[TypeText(text=typed, press_enter=False)],
            reason="heuristic type",
            source="heuristic",
        )
    return None


def heuristic_plan(command: str, config: Config | None = None) -> Plan | None:
    text = cleanup_transcript(command)
    if is_demo_command(text):
        return video_demo_plan()
    if is_knowledge_question(text):
        return qa_question_plan(config or Config(), text)
    control = _window_control_plan(text)
    if control is not None:
        return control
    follow = _followup_plan(text)
    if follow is not None:
        return follow
    if _OPEN_TYPE.search(text):
        return _single_heuristic(text, config)
    parts: list[str] = []
    for chunk in _SPLIT.split(text):
        chunk = chunk.strip()
        if not chunk:
            continue
        pieces = [part.strip() for part in _INTENT_SPLIT.split(chunk) if part.strip()]
        parts.extend(pieces or [chunk])
    if len(parts) > 1:
        actions: list[Action] = []
        fallback_app = _plan_app(last_plan())
        for part in parts:
            piece = _single_heuristic(part, config, fallback_app)
            if piece:
                actions.extend(piece.actions)
                fallback_app = _plan_app(piece) or fallback_app
        if actions:
            return Plan(actions=actions, reason="multi-intent", source="heuristic")
    found = _single_heuristic(text, config)
    if found is not None:
        return found
    return _keyword_plan(text)


def _sanitize_actions(actions: list[Action]) -> list[Action]:
    kept: list[Action] = []
    for action in actions:
        if action.type not in ALLOWED_TYPES:
            continue
        if isinstance(action, (OpenApp, SpawnWindow)):
            name = normalize_app(action.app)
            if get_spec(name) is None:
                log(f"Unknown app '{action.app}' — skipping.")
                continue
            action = action.model_copy(update={"app": name})
        kept.append(action)
    return kept


def _coerce_plan(data: dict, source: str) -> Plan | None:
    raw_actions = data.get("actions")
    if not isinstance(raw_actions, list):
        return None
    actions: list[Action] = []
    for item in raw_actions:
        if not isinstance(item, dict) or "type" not in item:
            log(f"skip malformed {source} action: {item!r}")
            continue
        try:
            actions.append(parse_action(item))
        except Exception as exc:
            log(f"skip invalid {source} action {item.get('type')!r}: {exc}")
            continue
    actions = _sanitize_actions(actions)
    if not actions:
        return None
    source_name = source if source in {"ollama", "heuristic", "refused"} else "heuristic"
    return Plan(actions=actions, reason=str(data.get("reason") or ""), source=source_name)


def _planner_timeout(config: Config) -> float:
    return 12.0 if config.presentation_mode else 20.0


def _heuristic_needs_arbitration(plan: Plan, *, raw: str | None, cleaned: str) -> bool:
    """True when a heuristic draft should be reviewed by Ollama before acting."""
    if plan.reason == "video-demo":
        return False
    if plan.source != "heuristic":
        return False
    if not plan.actions:
        return False
    if len(plan.actions) == 1 and isinstance(plan.actions[0], AskPopup):
        return False
    types = {action.type for action in plan.actions}
    if plan.reason in {"heuristic open", "heuristic open many", "heuristic open pair"} and types <= {
        "open_app",
        "wait",
    }:
        return bool(raw) and transcript_was_repaired(raw, cleaned)
    if plan.reason == "heuristic open+type" and types <= {"open_app", "wait", "type_text"}:
        return bool(raw) and transcript_was_repaired(raw, cleaned)
    if plan.reason == "multi-intent":
        return True
    if "follow" in (plan.reason or "").lower():
        return True
    if types & {"click_ui", "click_at", "move_window", "close_window"}:
        return True
    if plan.reason in {"heuristic type", "heuristic click cursor"}:
        return True
    if raw and transcript_was_repaired(raw, cleaned) and types & {
        "type_text",
        "press_keys",
        "move_window",
        "close_window",
        "click_ui",
        "click_at",
    }:
        return True
    return False


def _arbitrate_with_ollama(config: Config, command: str, *, raw: str | None, draft: Plan) -> Plan | None:
    draft_bits = []
    for action in draft.actions[:10]:
        draft_bits.append(action.model_dump())
    user = _planner_user_prompt(config, command)
    if raw and raw.strip() and raw.strip().lower() != command.strip().lower():
        user = f"Raw speech: {raw.strip()}\n\n{user}"
    user += (
        "\n\nHeuristic draft JSON:\n"
        + json.dumps({"actions": draft_bits, "reason": draft.reason}, ensure_ascii=False)
        + "\nIf the draft matches the user intent, return the same actions. "
        "Otherwise return a corrected plan. JSON only."
    )
    parsed = chat_json(
        config,
        _SYSTEM,
        user,
        timeout=_planner_timeout(config),
    )
    if not parsed:
        return None
    return _coerce_plan(parsed, "ollama")


def _planner_user_prompt(config: Config, command: str) -> str:
    desktop = describe_desktop()
    if len(desktop) > 800:
        desktop = desktop[:800].rstrip() + "…"
    # Always include UI context so Ollama can target clicks even in presentation mode.
    ui_tree = describe_foreground_ui(limit=16)
    if len(ui_tree) > 700:
        ui_tree = ui_tree[:700].rstrip() + "…"
    last = last_plan()
    last_line = ""
    if last is not None and last.actions:
        bits: list[str] = []
        for action in last.actions[:8]:
            app = getattr(action, "app", None)
            bits.append(f"{action.type}:{app}" if app else action.type)
        last_line = "Last plan: " + ", ".join(bits)
    prev = _LAST_UTTERANCE.strip()
    parts = [f"User said: {command}"]
    if prev and prev.lower() != command.strip().lower():
        parts.append(f"Previous user: {prev}")
    if last_line:
        parts.append(last_line)
    if desktop:
        parts.append(desktop)
    if ui_tree:
        parts.append(ui_tree)
    return "\n\n".join(parts)


def plan_command(config: Config, command: str, *, raw: str | None = None) -> Plan:
    global _LAST_UTTERANCE
    fallback = heuristic_plan(command, config)
    skip_ollama = os.environ.get("ASPIN_SKIP_OLLAMA") == "1"
    if fallback is not None:
        if (
            not skip_ollama
            and ollama_available(config)
            and _heuristic_needs_arbitration(fallback, raw=raw, cleaned=command)
        ):
            emit("will_do", text="Nag-iisip…", sticky=False)
            arbitrated = _arbitrate_with_ollama(config, command, raw=raw, draft=fallback)
            if arbitrated is not None:
                remember_plan(arbitrated)
                _LAST_UTTERANCE = command
                log(f"plan via {arbitrated.source} (arbitrated)")
                agent_log(
                    "C",
                    "aspin/planner.py:plan_command",
                    "arbitrated plan",
                    {
                        "command": command,
                        "heuristic_reason": fallback.reason,
                        "types": [action.type for action in arbitrated.actions],
                    },
                )
                return arbitrated
        remember_plan(fallback)
        _LAST_UTTERANCE = command
        log(f"plan via {fallback.source}")
        agent_log(
            "C",
            "aspin/planner.py:plan_command",
            "heuristic plan",
            {
                "command": command,
                "reason": fallback.reason,
                "types": [action.type for action in fallback.actions],
                "apps": [getattr(action, "app", None) for action in fallback.actions if getattr(action, "app", None)],
            },
        )
        return fallback
    if is_knowledge_question(command):
        qa = qa_question_plan(config, command)
        remember_plan(qa)
        _LAST_UTTERANCE = command
        log(f"plan via {qa.source}")
        return qa
    if not skip_ollama and ollama_available(config):
        emit("will_do", text="Nag-iisip…", sticky=False)
        parsed = chat_json(
            config,
            _SYSTEM,
            _planner_user_prompt(config, command),
            timeout=_planner_timeout(config),
        )
        if parsed:
            llm_plan = _coerce_plan(parsed, "ollama")
            if llm_plan is not None:
                remember_plan(llm_plan)
                _LAST_UTTERANCE = command
                log(f"plan via {llm_plan.source}")
                return llm_plan
        else:
            qa = qa_question_plan(config, command)
            if qa.actions and qa.source == "ollama":
                remember_plan(qa)
                _LAST_UTTERANCE = command
                log(f"plan via {qa.source}")
                return qa
    clarify = _clarify_plan()
    log(f"plan via {clarify.source}")
    _LAST_UTTERANCE = command
    agent_log("C", "aspin/planner.py:plan_command", "clarify fallback", {"command": command})
    return clarify


def plan_preview(plan: Plan) -> str:
    if not plan.actions:
        return plan.reason or "(no actions)"
    lines = [f"plan via {plan.source}:"]
    for index, action in enumerate(plan.actions, start=1):
        lines.append(f"  {index}. {json.dumps(action.model_dump(), ensure_ascii=False)}")
    return "\n".join(lines)
