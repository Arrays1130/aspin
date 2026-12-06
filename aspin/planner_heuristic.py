from __future__ import annotations

import re

from aspin.apps import find_apps, resolve_spoken_app, wrap_typed_text
from aspin.choreography import is_demo_command, video_demo_plan
from aspin.config import Config
from aspin.normalize import cleanup_transcript, is_likely_garbage
from aspin.qa import is_knowledge_question, question_plan as qa_question_plan
from aspin import planner as _planner
from aspin.session import get_session
from aspin.types import (
    Action,
    AskPopup,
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
    QuitApp,
    Scroll,
    SearchWeb,
    SpawnWindow,
    TileWindows,
    TypeText,
    Wait,
)

_OPEN_TYPE = re.compile(
    r"(?:(?:can you|could you|please|pwede(?:\s+mo)?(?:\s+bang)?)\s+)?"
    r"(?:open|launch|start|buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?)\s+(?P<app>.+?)\s+"
    r"(?:(?:and|at|tapos|then|saka)\s+)?"
    r"(?:(?:please|paki)?\s*)?(?:type|i-?type(?:\s+mo)?|mag-?type|magpa-?print(?:\s+ng)?|"
    r"isulat(?:\s+mo)?|i-?sulat(?:\s+mo)?|sulat(?:an)?(?:\s+mo)?|write)\s+(?P<text>.+)$",
    re.IGNORECASE,
)
_OPEN = re.compile(
    r"^(?:(?:can you|could you|please|pwede(?:\s+mo)?(?:\s+bang)?)\s+)?"
    r"(?:open|opens|opening|launch|start|buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?)\s+"
    r"(?:(?:the|a|an|ang|yung|si)\s+)?(?P<app>.+)$",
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
    r"^(?:type|i-?type|mag-?type|isulat|i-?sulat|sulat(?:an)?(?:\s+mo)?|input|i-?input|write)"
    r"(?:\s+mo)?\s+(?:in\s+)?(?P<text>.+)$",
    re.IGNORECASE,
)
_TYPE_IN_APP = re.compile(
    r"^(?:type|i-?type|mag-?type|isulat|i-?sulat|sulat(?:an)?(?:\s+mo)?|input|i-?input|write)"
    r"(?:\s+mo)?\s+(?P<text>.+?)\s+(?:in|on|sa)\s+(?:the\s+|ang\s+|yung\s+)?"
    r"(?P<app>file explorer|windows explorer|terminal|notepad|browser|chrome|edge|"
    r"cmd|powershell|word|excel|explorer)\s*$",
    re.IGNORECASE,
)
_IN_APP_TYPE = re.compile(
    r"(?:(?:open|buksan|in|on|sa)\s+(?:the\s+|ang\s+|yung\s+)?)?(?P<app>file explorer|"
    r"windows explorer|terminal|notepad|browser|chrome|edge|cmd|powershell|word|excel|explorer)"
    r"\s+(?:and\s+|tapos\s+|saka\s+)?"
    r"(?:type|i-?type|isulat|i-?sulat|sulat(?:an)?(?:\s+mo)?|input|write)\s+(?P<text>.+)$",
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
    r"^(?:(?:paki\s+|pwede\s+bang\s+)?(?:play(?:\s+mo)?|i-?play(?:\s+mo)?(?:\s+ang|\s+yung)?|patugtog(?:\s+mo)?(?:\s+ng|\s+ang|\s+yung)?|magpatugtog(?:\s+ng)?|patugtugin(?:\s+ang|\s+yung)?|tugtog(?:\s+ng|\s+ang|\s+yung)?))\s+(?P<query>.+?)(?:\s+(?:on|sa)\s+spotify)?$",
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
_CLOSE_PRONOUN = re.compile(
    r"^(?:close|isara|i-?close|pakisara|ipasara)(?:\s+mo)?\s+"
    r"(?:ito|iyan|yan|yun|yung|this|that|it|current|active)"
    r"(?:\s+(?:window|app))?$",
    re.IGNORECASE,
)
_BARE_CLOSE = re.compile(
    r"^(?:close|isara|i-?close|pakisara|ipasara|isarado)(?:\s+mo)?(?:\s+(?:na|nga|please|po))?$",
    re.IGNORECASE,
)
_BARE_FOCUS = re.compile(
    r"^(?:focus|fokus|i-?focus|switch(?:\s+to)?|balik)(?:\s+(?:dito|here|mo|na|nga|please|po))?$",
    re.IGNORECASE,
)
_CLICK_PRONOUN = re.compile(
    r"^(?:click|i-?click)(?:\s+mo)?\s+(?:that|yan|ito|this|play)$|"
    r"^pindutin(?:\s+mo)?\s+(?:that|yan|ito|this|play)$",
    re.IGNORECASE,
)
_REPEAT = re.compile(r"^(?:ulitin|gawin\s+mo\s+ulit|repeat|do\s+it\s+again)$", re.IGNORECASE)
_FOCUS_APP = re.compile(
    r"^(?:focus|fokus|i-?focus|switch to|lipat sa|pumunta sa|balik sa)\s+(?P<app>.+)$",
    re.IGNORECASE,
)
_CLOSE_APP = re.compile(
    r"\b(?:close|isara|i-?close|pakisara|ipasara|isarado)\s+(?P<app>.+)$",
    re.IGNORECASE,
)
_CLOSE_TAIL = re.compile(r"\s+(?:please|po|na|nga|thanks|thank you|salamat)\.?\s*$", re.IGNORECASE)
_NEGATED_ACTION = re.compile(
    r"^\s*(?:huwag|wag|don'?t|do\s+not|no\s+need\s+to|never\s+mind|cancel(?:\s+mo)?|hindi\s+na)(?:\s+na)?\b",
    re.IGNORECASE,
)
_QUIT_SPOTIFY = re.compile(
    r"^(?:"
    r"(?:quit|exit|patayin)(?:\s+mo)?(?:\s+(?:ang|yung|the))?\s+spotify"
    r"|isara(?:\s+mo)?(?:\s+ang)?\s+spotify(?:\s+completely)?"
    r"|spotify(?:\s+mo)?\s+(?:quit|exit)"
    r")(?:\s+(?:please|po|na|pls))?\s*$",
    re.IGNORECASE,
)
_SCROLL_DOWN = re.compile(r"\b(?:scroll down|i-?scroll down|mag-scroll down|ibaba)\b", re.IGNORECASE)
_SCROLL_UP = re.compile(r"\b(?:scroll up|i-?scroll up|mag-scroll up|itaas)\b", re.IGNORECASE)
_PASTE = re.compile(r"^(?:paste|i-?paste|idikit|mag-paste)$", re.IGNORECASE)
_SELECT_ALL = re.compile(r"\b(?:select all|piliin lahat|i-?select all)\b", re.IGNORECASE)
_UNDO_KEYS = re.compile(r"^(?:undo|i-?undo)$", re.IGNORECASE)
_UNDO_MOVE = re.compile(
    r"\b(?:undo move|"
    r"ibalik\s+(?:yung|yang|yan)(?:\s+window)?|"
    r"ibalik\s+(?:ang|the)\s+window|"
    r"balik sa dati)\b",
    re.IGNORECASE,
)
_REOPEN = re.compile(
    r"^(?:reopen|buksan\s+(?:mo\s+)?(?:ulit|muli|again)|open\s+(?:ulit|muli|again)|"
    r"undo\s+close|i-?reopen|buksan\s+mo\s+ulit)"
    r"(?:\s+(?:ang|yung|si|the))?\s*(?P<app>.*)$",
    re.IGNORECASE,
)
_PLAY_AGAIN = re.compile(
    r"^(?:play\s+(?:that\s+)?again|ulitin(?:\s+mo)?(?:\s+(?:yung|ang))?\s+(?:kanta|song)|"
    r"ulit(?:\s+mo)?(?:\s+(?:yung|ang))?\s+(?:kanta|song)|play\s+ulit)$",
    re.IGNORECASE,
)
_MEDIA_NEXT = re.compile(
    r"\b(?:(?:next|skip)(?:\s+(?:track|song|kanta))?|sunod(?:\s+(?:na\s+)?(?:kanta|track))?|"
    r"next(?:\s+sa)?\s+spotify)\b",
    re.IGNORECASE,
)
_MEDIA_PREV = re.compile(
    r"\b(?:previous(?:\s+(?:track|song|kanta))?|prev(?:ious)?(?:\s+(?:track|song))?|"
    r"previous(?:\s+sa)?\s+spotify|go\s+back(?:\s+(?:a\s+)?(?:track|song))?|"
    r"ibalik(?:\s+(?:yung\s+|ang\s+)?(?:kanta|track|song))?|last\s+(?:track|song|kanta))\b",
    re.IGNORECASE,
)
_MEDIA_PAUSE = re.compile(
    r"^(?:(?:i-?)?pause|itigil(?:\s+mo)?)"
    r"(?:\s+(?:muna|please|pls|po|ho|lang|na|"
    r"(?:the\s+)?(?:music|song|spotify)|(?:yung|ang)\s+kanta))?$"
    r"|"
    r"^(?:pause|i-?pause)\s+(?:the\s+)?(?:music|song|spotify)$",
    re.IGNORECASE,
)
_VOLUME_MUTE = re.compile(r"\b(?:mute|i-?mute|tahimik)\b", re.IGNORECASE)
_VOLUME_UP = re.compile(r"\b(?:volume up|lakasan|taasan volume)\b", re.IGNORECASE)
_VOLUME_DOWN = re.compile(r"\b(?:volume down|hinaan|babaan volume)\b", re.IGNORECASE)
_PRONOUN_APP = {
    "it",
    "ito",
    "yan",
    "yang",
    "yung",
    "this",
    "that",
    "window",
    "windows",
    "mo",
    "ang",
    "si",
    "the",
}
_PRONOUN_TOKENS = re.compile(r"\b(?:ito|yan|yang|yung|it|this|that|window|windows)\b", re.I)
_SPLIT = re.compile(r"\s+(?:tapos|saka|and then|then|pagkatapos(?:\s+noon)?|after that)\s+", re.IGNORECASE)
_INTENT_SPLIT = re.compile(
    r"\s+(?=(?:" 
    r"buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?|"
    r"open|launch|start|"
    r"patugtog(?:\s+mo)?(?:\s+ng)?|patugtugin|tugtog|play|"
    r"search|hanapin|maghanap|"
    r"ilapit|tile|arrange|"
    r"ilipat|ilagay|dalhin|(?:e-?|i-?)?move|drag|"
    r"i-?maximize|maximize|i-?minimize|minimize|snap|"
    r"click|i-?click|pindutin|ulitin|"
    r"close|isara|i-?close|focus|switch to|"
    r"scroll|paste|select all|copy|save|"
    r"pause|next|skip|previous|prev|mute|volume|"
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
    "Ano ba talaga gusto mong gawin? "
    "Halimbawa: buksan Notepad, play espresso, o hanapin sa YouTube."
)
_CLICK_FOLLOW = re.compile(
    r"^(?:click|i-?click|pindutin(?:\s+mo)?)\s+(?:that|yan|ito|this|play)\s*$",
    re.IGNORECASE,
)
_AMBIGUOUS_UI = re.compile(
    r"^(?:click|i-?click|pindutin(?:\s+mo)?)\s+(?P<label>.+)$|"
    r"^(?:dito|click dito|i-?click dito)$|"
    r"^(?:isulat(?:\s+mo)?|i-?sulat(?:\s+mo)?)$",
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
    r"pause|i-?pause|itigil|next|skip|previous|prev|"
    r"ano|what|sino|who|explain|demo|ulitin|"
    r"maximize|minimize|reopen|quit|patayin|"
    r"welcome|thanks|thank you|salamat|hello|hi|hey|ok|okay|cge|sige|nice|good|cool|sure|yes|no|hindi|oo"
    r")\b",
    re.IGNORECASE,
)


def _target_app(text: str, fallback_app: str | None = None) -> str | None:
    apps = find_apps(text)
    if apps:
        return apps[0]
    return fallback_app or _planner._plan_app(_planner.last_plan())


def _resolve_pronoun_app(raw: str, fallback_app: str | None = None) -> str | None:
    lowered = raw.strip().lower()
    if lowered in _PRONOUN_APP or lowered in {"mo yan", "mo ito", "mo 'yan", "mo 'to"}:
        return (
            fallback_app
            or _planner._plan_app(_planner.last_plan())
            or get_session().typing_target()
            or get_session().last_closed_app
        )
    return None


def get_session_spotify() -> bool:
    session = get_session()
    return (
        session.typing_target() == "spotify"
        or bool(session.last_spotify_query)
        or session.last_opened_app == "spotify"
        or session.last_focused_app == "spotify"
    )


def _spotify_media_context(text: str = "") -> bool:
    if "spotify" in (text or "").lower():
        return True
    if get_session_spotify():
        return True
    return _planner._plan_app(_planner.last_plan()) == "spotify"


def _window_control_plan(text: str, fallback_app: str | None = None) -> Plan | None:
    stripped = text.strip()
    if _REPEAT.match(stripped):
        last = _planner.last_success_plan()
        if last is not None:
            return Plan(actions=list(last.actions), reason="repeat", source="heuristic")
        return None
    if _QUIT_SPOTIFY.match(stripped):
        return Plan(
            actions=[QuitApp(app="spotify")],
            reason="heuristic quit",
            source="heuristic",
        )
    if _BARE_CLOSE.match(stripped):
        target = (
            fallback_app
            or _planner._plan_app(_planner.last_plan())
            or get_session().last_focused_app
            or get_session().last_opened_app
            or get_session().last_closed_app
        )
        if target:
            return Plan(actions=[CloseWindow(app=target)], reason="heuristic close last", source="heuristic")
        return Plan(actions=[CloseWindow(title="")], reason="heuristic close foreground", source="heuristic")
    if _BARE_FOCUS.match(stripped):
        target = (
            fallback_app
            or get_session().last_focused_app
            or get_session().last_opened_app
            or _planner._plan_app(_planner.last_plan())
        )
        if target:
            return Plan(actions=[FocusApp(app=target)], reason="heuristic focus last", source="heuristic")
        return None
    if _UNDO_MOVE.search(text):
        return Plan(
            actions=[MoveWindow(where="restore")],
            reason="heuristic undo move",
            source="heuristic",
        )
    reopen = _REOPEN.match(stripped)
    if reopen:
        raw = (reopen.group("app") or "").strip()
        app = _planner.normalize_app(raw) if raw else ""
        if not app or app in _PRONOUN_APP:
            app = get_session().last_closed_app or _planner._plan_app(_planner.last_plan()) or ""
        if app and _planner.get_any_spec(app):
            return Plan(actions=[OpenApp(app=app)], reason="heuristic reopen", source="heuristic")
        return None
    if _UNDO_KEYS.match(stripped):
        return Plan(actions=[PressKeys(keys=["ctrl", "z"])], reason="heuristic undo", source="heuristic")
    if _PLAY_AGAIN.match(stripped):
        query = get_session().last_spotify_query
        if not query:
            last = _planner.last_success_plan() or _planner.last_plan()
            if last:
                for action in last.actions:
                    if isinstance(action, PlaySpotify):
                        query = action.query
                        break
        if query:
            return Plan(
                actions=[PlaySpotify(query=query)],
                reason="heuristic play again",
                source="heuristic",
            )
        return Plan(
            actions=[PressKeys(keys=["playpause"])],
            reason="heuristic playpause",
            source="heuristic",
        )
    if _MEDIA_PAUSE.match(stripped) or (
        _MEDIA_PAUSE.search(text) and _spotify_media_context(text)
    ):
        if _MEDIA_PAUSE.match(stripped) or _spotify_media_context(text):
            return Plan(
                actions=[PressKeys(keys=["playpause"])],
                reason="heuristic pause",
                source="heuristic",
            )
    if _MEDIA_NEXT.search(text) and not _OPEN_VERB.search(text):
        if _spotify_media_context(text):
            return Plan(
                actions=[PressKeys(keys=["nexttrack"])],
                reason="heuristic next track",
                source="heuristic",
            )
    if _MEDIA_PREV.search(text) and not _OPEN_VERB.search(text):
        if _spotify_media_context(text):
            return Plan(
                actions=[PressKeys(keys=["prevtrack"])],
                reason="heuristic prev track",
                source="heuristic",
            )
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
    if stripped.lower().strip(".") in {
        "play",
        "patugtog",
        "tugtog",
        "i-play",
        "iplay",
        "play song",
        "play music",
        "play the song",
        "play the music",
        "patugtog ng kanta",
        "patugtugin",
        "magpatugtog",
    }:
        last = _planner.last_success_plan() or _planner._LAST_PLAN
        query = get_session().last_spotify_query
        if not query and last is not None:
            for action in last.actions:
                if isinstance(action, PlaySpotify):
                    query = action.query
                    break
        if query and not _vague_play_query(query):
            return Plan(
                actions=[PlaySpotify(query=query)],
                reason="heuristic spotify resume",
                source="heuristic",
            )
        if get_session_spotify() or (
            last is not None
            and any(isinstance(a, OpenApp) and a.app == "spotify" for a in last.actions)
        ):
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
        raw_app = match.group("app").strip()
        pronoun = _resolve_pronoun_app(raw_app, fallback_app)
        if pronoun:
            return Plan(actions=[FocusApp(app=pronoun)], reason="heuristic focus pronoun", source="heuristic")
        app = _planner.normalize_app(raw_app)
        if _planner.get_any_spec(app):
            return Plan(actions=[FocusApp(app=app)], reason="heuristic focus", source="heuristic")
        return Plan(
            actions=[FocusWindow(title=raw_app)],
            reason="heuristic focus title",
            source="heuristic",
        )
    close_text = _CLOSE_TAIL.sub("", stripped)
    match = _CLOSE_APP.search(close_text)
    if match and not _OPEN_VERB.search(text) and not _PLAY.search(text):
        raw_app = match.group("app").strip()
        pronoun = _resolve_pronoun_app(raw_app, fallback_app)
        if pronoun:
            return Plan(
                actions=[CloseWindow(app=pronoun)],
                reason="heuristic close pronoun",
                source="heuristic",
            )
        if raw_app.lower() in _PRONOUN_APP or raw_app.lower() in {"mo yan", "mo ito", "mo 'yan"}:
            return Plan(
                actions=[CloseWindow(title="")],
                reason="heuristic close foreground",
                source="heuristic",
            )
        app = resolve_spoken_app(raw_app)
        if _planner.get_any_spec(app):
            return Plan(actions=[CloseWindow(app=app)], reason="heuristic close", source="heuristic")
        return Plan(
            actions=[CloseWindow(title=raw_app)],
            reason="heuristic close title",
            source="heuristic",
        )
    if _CLICK_HERE.search(text):
        return Plan(actions=[ClickAt(at_cursor=True)], reason="heuristic click cursor", source="heuristic")
    if _CLOSE_PRONOUN.match(stripped):
        target = (
            fallback_app
            or _planner._plan_app(_planner.last_plan())
            or get_session().last_focused_app
            or get_session().last_opened_app
        )
        if target:
            return Plan(actions=[CloseWindow(app=target)], reason="heuristic close pronoun", source="heuristic")
        return Plan(actions=[CloseWindow(title="")], reason="heuristic close foreground", source="heuristic")
    if _CLICK_PRONOUN.match(stripped):
        # After a plan (Spotify/UI), "click that" is a follow-up ClickUi, not cursor click.
        if _planner.last_plan() is not None:
            return None
        return Plan(actions=[ClickAt(at_cursor=True)], reason="heuristic click pronoun", source="heuristic")
    app = _target_app(text, fallback_app)
    if _MAXIMIZE.search(text) and not _OPEN_VERB.search(text):
        target = app
        if not target or target in _PRONOUN_APP:
            for token in _PRONOUN_TOKENS.findall(text):
                target = _resolve_pronoun_app(token, fallback_app)
                if target:
                    break
            if not target:
                target = _resolve_pronoun_app("ito", fallback_app)
        if target and target not in _PRONOUN_APP:
            return Plan(
                actions=[MoveWindow(where="maximize", app=target)],
                reason="heuristic maximize",
                source="heuristic",
            )
    if _MINIMIZE.search(text) and not _OPEN_VERB.search(text):
        target = app
        if not target or target in _PRONOUN_APP:
            for token in _PRONOUN_TOKENS.findall(text):
                target = _resolve_pronoun_app(token, fallback_app)
                if target:
                    break
            if not target:
                target = _resolve_pronoun_app("ito", fallback_app)
        if target and target not in _PRONOUN_APP:
            return Plan(
                actions=[MoveWindow(where="minimize", app=target)],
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
        raw_app = match.group("app").strip()
        pronoun = _resolve_pronoun_app(raw_app, fallback_app)
        app = pronoun or _planner.normalize_app(raw_app)
        if app in _PRONOUN_APP:
            app = fallback_app or _planner._plan_app(_planner.last_plan()) or ""
        if app and _planner.get_spec(app):
            return _move_cursor_action(app)
        if app:
            apps = find_apps(app) or find_apps(text)
            if apps:
                return _move_cursor_action(apps[0])
        return None
    if _MOVE_HERE_BARE.search(text):
        app = (
            fallback_app
            or _planner._plan_app(_planner.last_plan())
            or _resolve_pronoun_app("ito", fallback_app)
        )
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
        app = (apps[0] if apps else None) or fallback_app or _planner._plan_app(_planner.last_plan())
        if not app:
            for token in re.findall(r"\b(?:ito|yan|it|this|that)\b", text, re.I):
                app = _resolve_pronoun_app(token, fallback_app)
                if app:
                    break
        if app:
            return _move_cursor_action(app)
    last = fallback_app or _planner._plan_app(_planner.last_plan())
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
    session = get_session()
    # In-session: repeating the last app means focus it, not spawn another.
    if session.in_session() and (
        session.last_opened_app == apps[0]
        or session.last_focused_app == apps[0]
    ):
        return Plan(
            actions=[FocusApp(app=apps[0])],
            reason="heuristic focus last",
            source="heuristic",
        )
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


def _uia_label_match(needle: str, ui_tree: str) -> str | None:
    if not needle or not ui_tree or ui_tree.startswith("(no"):
        return None
    lowered = needle.lower().strip()
    for line in ui_tree.splitlines():
        raw = line.strip().lstrip("- ").strip()
        if not raw or raw.lower().startswith("foreground:") or raw.lower() == "controls:":
            continue
        name = raw.split(":", 1)[-1].strip() if ":" in raw else raw
        if not name:
            continue
        if lowered in name.lower() or name.lower() in lowered:
            return name
    return None


def _ambiguous_ui_plan(text: str) -> Plan | None:
    match = _AMBIGUOUS_UI.match(text.strip())
    if not match:
        return None
    label = (match.groupdict().get("label") or "").strip()
    if text.strip().lower() in {"dito", "click dito", "i-click dito"}:
        label = ""
    if text.strip().lower() in {"isulat", "isulat mo", "i-sulat", "i-sulat mo"}:
        app = _planner._session_typing_app()
        if app:
            return Plan(
                actions=[AskPopup(title="CAST", message=f"Ano i-type sa {app}?")],
                reason="clarify type",
                source="heuristic",
            )
        return _clarify_plan()
    ui_tree = _planner.describe_foreground_ui(limit=20)
    if label:
        hit = _uia_label_match(label, ui_tree)
        if hit:
            return Plan(
                actions=[ClickUi(name=hit)],
                reason="follow-up uia click",
                source="heuristic",
            )
        return Plan(
            actions=[ClickUi(name=label)],
            reason="follow-up click label",
            source="heuristic",
        )
    return None


def _followup_plan(text: str) -> Plan | None:
    last = _planner._LAST_PLAN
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
    ambiguous = _ambiguous_ui_plan(text)
    if ambiguous is not None:
        return ambiguous
    moved = _cursor_move_plan(text)
    if moved is not None:
        return moved
    match = _TYPE.match(text)
    if match and not _TYPE_IN_APP.match(text) and not _IN_APP_TYPE.search(text):
        app = _planner._session_typing_app(last)
        if app:
            return _type_in_app(app, match.group("text"))
        return Plan(
            actions=[TypeText(text=_strip_quotes(match.group("text")), press_enter=False)],
            reason="follow-up type",
            source="heuristic",
        )
    if re.search(r"\b(hello world|hello word)\b", text, re.I) and not _OPEN_VERB.search(text):
        bare = cleanup_transcript(text).strip().lower()
        if bare in {"hello world", "hello word"}:
            app = _planner._session_typing_app(last) or "terminal"
            return _type_in_app(app, "hello world")
    song = _followup_song_plan(text)
    if song is not None:
        return song
    return None


def _in_music_context() -> bool:
    if not _planner._context_fresh():
        return False
    if _planner._MUSIC_CONTEXT:
        return True
    for plan in (_planner.last_success_plan(), _planner.last_plan()):
        if plan is None:
            continue
        if any(_planner._spotify_action(action) for action in plan.actions):
            return True
    return False


def _followup_song_plan(text: str) -> Plan | None:
    if not _in_music_context():
        return None
    if is_knowledge_question(text) or _NOT_SONG.search(text):
        return None
    # Require an explicit play verb — bare ambient titles must not auto-search Spotify.
    if not _PLAY.match(text.strip()):
        play_q = _play_query(text)
        if not play_q:
            return None
        query = play_q
    else:
        query = _play_query(text) or _SONG_PREFIX.sub("", text).strip().strip("\"'")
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
    app = _planner.normalize_app(app)
    typed = wrap_typed_text(app, _strip_quotes(text))
    press_enter = app in {"terminal", "powershell", "browser", "chrome", "edge", "cmd"}
    typed_action = TypeText(text=typed, press_enter=press_enter)
    # Already-open follow-up: focus + settle + type (do not relaunch / fight HUD).
    if _planner.app_visible(app):
        return Plan(
            actions=[
                FocusApp(app=app),
                Wait(seconds=0.35),
                typed_action,
            ],
            reason="heuristic type",
            source="heuristic",
        )
    return Plan(
        actions=[
            OpenApp(app=app),
            Wait(seconds=0.45),
            typed_action,
        ],
        reason="heuristic open+type",
        source="heuristic",
    )


def _open_and_type(app: str, text: str) -> Plan:
    return _type_in_app(app, text)


def _extract_open_target(text: str) -> str | None:
    """Pull app name from open/buksan phrasing when find_apps misses."""
    match = _OPEN.match(text.strip())
    if match:
        raw = match.group("app").strip()
        raw = _CLOSE_TAIL.sub("", raw).strip()
        if raw:
            return resolve_spoken_app(raw)
    verb = re.search(
        r"\b(?:open|opens|launch|start|buksan(?:\s+mo)?(?:\s+(?:ang|yung|si))?)\s+(?P<app>.+)$",
        text.strip(),
        re.I,
    )
    if verb:
        raw = _CLOSE_TAIL.sub("", verb.group("app")).strip()
        if raw:
            return resolve_spoken_app(raw)
    return None


def _plan_open_apps(text: str) -> Plan | None:
    apps = find_apps(text)
    if not apps:
        target = _extract_open_target(text)
        if target:
            if target.lower() in {"app", "application", "apps", "mga app", "aplikasyon"}:
                msg = "Aling app ang bubuksan mo? (Hal. Notepad, Spotify, Chrome)"
                get_session().set_pending_clarify(msg, text)
                return Plan(
                    actions=[AskPopup(title="CAST", message=msg)],
                    reason="clarify",
                    source="heuristic",
                )
            return Plan(
                actions=[OpenApp(app=target)],
                reason="heuristic open",
                source="heuristic",
            )
        return None
    has_hello = bool(re.search(r"\bhello world\b", text, re.I))
    actions: list[Action] = []
    typed = False
    for app in apps:
        if actions:
            actions.append(Wait(seconds=0.15))
        actions.append(OpenApp(app=app))
        if has_hello and not typed and app in {"terminal", "powershell", "cmd", "notepad"}:
            actions.append(Wait(seconds=0.12))
            press_enter = app in {"terminal", "powershell", "cmd"}
            actions.append(
                TypeText(
                    text=wrap_typed_text(app, "hello world"),
                    press_enter=press_enter,
                )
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


def _vague_play_query(query: str) -> bool:
    lowered = query.strip().lower()
    return lowered in {
        "song",
        "songs",
        "music",
        "kanta",
        "spotify",
        "something",
        "anything",
        "ito",
        "yan",
        "that",
        "this",
        "a song",
        "the song",
        "the music",
    }


def _play_query(text: str) -> str | None:
    match = re.search(
        r"\b(?:(?:paki\s+|pwede\s+bang\s+)?(?:play(?:\s+mo)?|i-?play(?:\s+mo)?|patugtog(?:\s+mo)?|magpatugtog|patugtugin|tugtog|"
        r"kanta(?:hin)?(?:\s+mo)?))\s+(?:ng|ang|yung|si|the|kanta(?:ng)?|song)?\s*(?P<query>.+?)"
        r"(?:\s+(?:on|sa)\s+spotify)?\s*$",
        text,
        re.I,
    )
    if not match:
        return None
    query = _strip_quotes(match.group("query"))
    query = re.sub(r"^(?:a\s+)?songs?\s+", "", query, flags=re.I)
    query = re.sub(r"^(?:ng|ang|yung|si|the|kanta(?:ng)?)\s+", "", query, flags=re.I)
    query = re.sub(r"\s+(?:on|sa)\s+spotify$", "", query, flags=re.I).strip()
    if not query or _vague_play_query(query):
        return None
    return query


def _resume_spotify_plan() -> Plan | None:
    query = get_session().last_spotify_query
    if query and not _vague_play_query(query):
        return Plan(
            actions=[PlaySpotify(query=query)],
            reason="heuristic spotify resume",
            source="heuristic",
        )
    if get_session_spotify():
        return Plan(
            actions=[PressKeys(keys=["playpause"])],
            reason="heuristic spotify play",
            source="heuristic",
        )
    return None


def _keyword_plan(text: str) -> Plan | None:
    moved = _cursor_move_plan(text)
    if moved is not None:
        return moved
    lower = text.lower()
    if re.search(r"\b(hello world|hello word)\b", lower):
        app = "terminal" if re.search(r"\b(terminal|cmd|powershell|console)\b", lower) else (
            _planner._session_typing_app() or "terminal"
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
    # "play song" / "patugtog" with no title — resume last track or play/pause.
    if re.search(
        r"\b(?:play(?:\s+(?:the\s+)?(?:song|music))?|patugtog(?:\s+ng\s+kanta)?|tugtog)\b",
        lower,
    ) and "type" not in lower:
        resumed = _resume_spotify_plan()
        if resumed is not None:
            return resumed
        return Plan(
            actions=[PressKeys(keys=["playpause"])],
            reason="heuristic playpause",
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
        first = _planner.normalize_app(pair.group("a"))
        second = _planner.normalize_app(pair.group("b"))
        if _planner.get_spec(first) and _planner.get_spec(second):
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
        multi = _plan_open_apps(text)
        if multi is not None:
            return multi
        return Plan(
            actions=[OpenApp(app=resolve_spoken_app(match.group("app")))],
            reason="heuristic open",
            source="heuristic",
        )

    if _OPEN_VERB.search(text):
        opened = _plan_open_apps(text)
        if opened:
            return opened
        target = _extract_open_target(text)
        if target:
            return Plan(
                actions=[OpenApp(app=target)],
                reason="heuristic open",
                source="heuristic",
            )

    bare = _bare_open_plan(text)
    if bare is not None:
        return bare

    match = _TYPE.match(text)
    if match:
        app = _planner._session_typing_app()
        if not app and _planner.app_visible("terminal"):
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
    from aspin.planner_rewrite import rewrite_conversational

    text = cleanup_transcript(command)
    text = rewrite_conversational(text)
    if _NEGATED_ACTION.match(text):
        return Plan(
            actions=[AskPopup(title="CAST", message="Sige, hindi ko gagawin.")],
            reason="negated",
            source="heuristic",
        )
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
    if _OPEN_TYPE.search(text) or _PLAY.match(text):
        return _single_heuristic(text, config)
    parts: list[str] = []
    for chunk in _SPLIT.split(text):
        chunk = chunk.strip()
        if not chunk:
            continue
        pieces = [part.strip() for part in _INTENT_SPLIT.split(chunk) if part.strip()]
        parts.extend(pieces or [chunk])
    parts = [re.sub(r"[,:;.\s]+$", "", part).strip() for part in parts if part.strip()]
    parts = [part for part in parts if part]
    if len(parts) > 1:
        actions: list[Action] = []
        fallback_app = _planner._plan_app(_planner.last_plan())
        for part in parts:
            piece = _single_heuristic(part, config, fallback_app)
            if piece:
                actions.extend(piece.actions)
                fallback_app = _planner._plan_app(piece) or fallback_app
        if actions:
            return Plan(actions=actions, reason="multi-intent", source="heuristic")
    found = _single_heuristic(text, config)
    if found is not None:
        return found
    return _keyword_plan(text)
