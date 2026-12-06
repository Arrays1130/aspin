"""Semantic intent + slots router — fills gaps when heuristics miss."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aspin.apps import get_any_spec, normalize_app, resolve_spoken_app
from aspin.bus import log
from aspin.config import Config
from aspin.llm import chat_json, ollama_available
from aspin.qa import is_knowledge_question
from aspin.session import get_session
from aspin.types import (
    AskPopup,
    CloseWindow,
    FocusApp,
    OpenApp,
    Plan,
    PlaySpotify,
    QuitApp,
    SearchWeb,
    TypeText,
    Wait,
)

_ROUTER_SYSTEM = """You classify a conversational English, Tagalog, or Taglish desktop voice command into JSON only.
Schema: {"intent":"...","confidence":0.0-1.0,"slots":{...},"clarify":"optional question"}
intents: open_app, type_text, play_spotify, quit_app, close_window, focus_app, search_web, qa, clarify, unknown
slots examples:
  "paki-play nga nung Beautiful sa Spotify" -> {"intent":"play_spotify","confidence":0.95,"slots":{"query":"Beautiful"}}
  "gusto ko makinig ng espresso" -> {"intent":"play_spotify","confidence":0.95,"slots":{"query":"espresso"}}
  "patugtugin mo yung Sagip" -> {"intent":"play_spotify","confidence":0.95,"slots":{"query":"Sagip"}}
  "buksan mo ang notepad" -> {"intent":"open_app","confidence":0.95,"slots":{"app":"notepad"}}
  "sulatan mo sa notepad ng magandang umaga" -> {"intent":"type_text","confidence":0.92,"slots":{"app":"notepad","text":"magandang umaga"}}
  "buksan notepad tapos sulat mo hello" -> {"intent":"type_text","confidence":0.90,"slots":{"app":"notepad","text":"hello"}}
  "pakihanap nga sa youtube yung lofi beats" -> {"intent":"search_web","confidence":0.93,"slots":{"query":"yt:lofi beats"}}
  "isara mo na yung spotify" -> {"intent":"close_window","confidence":0.95,"slots":{"app":"spotify"}}
  "quit spotify completely" -> {"intent":"quit_app","confidence":0.95,"slots":{"app":"spotify"}}
  "i-type mo ang magandang umaga" -> {"intent":"type_text","confidence":0.90,"slots":{"text":"magandang umaga"}}
  "search cute puppies sa google" -> {"intent":"search_web","confidence":0.95,"slots":{"query":"cute puppies"}}
  "ano ang capital ng Pilipinas" -> {"intent":"qa","confidence":0.95,"slots":{"question":"capital ng Pilipinas"}}
Rules:
- High confidence (0.85-1.0) when user intent and target (song, app, text, question) are identifiable.
- Strip conversational filler ("paki-play", "mo nga", "yung", "paki-open", "paki-type", "gusto ko").
- Desire phrasing ("gusto ko makinig", "sulatan mo", "pakihanap") still maps to play/type/search.
- Never invent destructive actions (shutdown, delete, format).
- Output valid JSON only."""


@dataclass
class IntentRoute:
    intent: str
    confidence: float = 0.0
    slots: dict[str, Any] = field(default_factory=dict)
    clarify: str = ""


def _session_context() -> str:
    session = get_session()
    bits = []
    if session.typing_target():
        bits.append(f"active_app={session.typing_target()}")
    if session.last_spotify_query:
        bits.append(f"last_song={session.last_spotify_query}")
    if session.last_question:
        bits.append(f"last_question={session.last_question}")
    if session.pending_clarify:
        bits.append(f"pending_clarify={session.pending_clarify}")
    if session.last_failure:
        bits.append(f"last_failure={session.last_failure}")
    if session.last_typed_text:
        bits.append(f"last_typed={session.last_typed_text[:60]}")
    recent = session.recent_utterances(2)
    if recent:
        bits.append(f"recent_cmds={'; '.join(recent)}")
    return "; ".join(bits)


def classify_intent(config: Config, command: str, *, raw: str | None = None) -> IntentRoute | None:
    if os_skip_ollama() or not ollama_available(config):
        return None
    ctx = _session_context()
    user = f"User said: {command}"
    if raw and raw.strip().lower() != command.strip().lower():
        user = f"Raw speech: {raw.strip()}\n{user}"
    if ctx:
        user += f"\nSession: {ctx}"
    parsed = chat_json(config, _ROUTER_SYSTEM, user, timeout=min(planner_timeout_safe(config), 8.0))
    if not isinstance(parsed, dict):
        return None
    intent = str(parsed.get("intent") or "unknown").strip().lower()
    try:
        confidence = float(parsed.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    slots = parsed.get("slots") if isinstance(parsed.get("slots"), dict) else {}
    clarify = str(parsed.get("clarify") or "").strip()
    return IntentRoute(intent=intent, confidence=confidence, slots=slots, clarify=clarify)


def os_skip_ollama() -> bool:
    import os

    return os.environ.get("ASPIN_SKIP_OLLAMA") == "1"


def planner_timeout_safe(config: Config) -> float:
    from aspin.planner_ollama import planner_timeout

    return planner_timeout(config)


def plan_from_route(route: IntentRoute, command: str) -> Plan | None:
    intent = route.intent
    slots = route.slots
    if intent == "clarify" or (route.confidence < 0.75 and route.clarify):
        message = route.clarify or "Hindi ko sure — ulitin mo ang utos nang mas klaro."
        get_session().set_pending_clarify(message, command)
        return Plan(
            actions=[AskPopup(title="CAST", message=message)],
            reason="clarify",
            source="heuristic",
        )
    if route.confidence < 0.75:
        return None
    if intent == "qa" or (intent == "unknown" and is_knowledge_question(command)):
        return None  # let qa path handle
    if intent == "open_app":
        app = resolve_spoken_app(str(slots.get("app") or ""))
        if not app:
            msg = "Aling app ang bubuksan?"
            get_session().set_pending_clarify(msg, command)
            return Plan(
                actions=[AskPopup(title="CAST", message=msg)],
                reason="clarify",
                source="heuristic",
            )
        return Plan(actions=[OpenApp(app=app)], reason="intent open", source="heuristic")
    if intent == "type_text":
        text = str(slots.get("text") or "").strip()
        app = resolve_spoken_app(str(slots.get("app") or get_session().typing_target() or ""))
        if not text:
            msg = "Anong i-type?"
            get_session().set_pending_clarify(msg, command)
            return Plan(
                actions=[AskPopup(title="CAST", message=msg)],
                reason="clarify",
                source="heuristic",
            )
        actions = []
        if app:
            actions.extend([OpenApp(app=app), Wait(seconds=0.35)])
        actions.append(TypeText(text=text, press_enter=False))
        return Plan(actions=actions, reason="intent type", source="heuristic")
    if intent == "play_spotify":
        query = str(slots.get("query") or get_session().last_spotify_query or "").strip()
        if not query:
            msg = "Anong kanta ang i-play?"
            get_session().set_pending_clarify(msg, command)
            return Plan(
                actions=[AskPopup(title="CAST", message=msg)],
                reason="clarify",
                source="heuristic",
            )
        return Plan(
            actions=[PlaySpotify(query=query)],
            reason="intent spotify",
            source="heuristic",
        )
    if intent == "quit_app":
        app = normalize_app(str(slots.get("app") or "spotify"))
        if app != "spotify":
            msg = "Quit ay para sa Spotify lang. Sabihin: quit Spotify."
            return Plan(
                actions=[AskPopup(title="CAST", message=msg)],
                reason="clarify",
                source="heuristic",
            )
        return Plan(actions=[QuitApp(app="spotify")], reason="intent quit", source="heuristic")
    if intent == "close_window":
        app = normalize_app(str(slots.get("app") or get_session().typing_target() or ""))
        if not app:
            msg = "Aling app ang isasara — o sabihin 'quit Spotify' kung tray?"
            get_session().set_pending_clarify(msg, command)
            return Plan(
                actions=[AskPopup(title="CAST", message=msg)],
                reason="clarify",
                source="heuristic",
            )
        return Plan(
            actions=[CloseWindow(app=app)],
            reason="intent close",
            source="heuristic",
        )
    if intent == "focus_app":
        app = normalize_app(str(slots.get("app") or ""))
        if not app:
            return None
        return Plan(actions=[FocusApp(app=app)], reason="intent focus", source="heuristic")
    if intent == "search_web":
        query = str(slots.get("query") or "").strip()
        if not query:
            return None
        return Plan(actions=[SearchWeb(query=query)], reason="intent search", source="heuristic")
    return None


def local_followup_plan(command: str) -> Plan | None:
    """Public alias — also used by plan_command before heuristics."""
    return _local_followup_plan(command)


def route_intent_to_plan(config: Config, command: str, *, raw: str | None = None) -> Plan | None:
    """Classify ambiguous command into a plan, or return clarify AskPopup."""
    # Local follow-up shortcuts before Ollama.
    local = _local_followup_plan(command)
    if local is not None:
        return local
    route = classify_intent(config, command, raw=raw)
    if route is None:
        return None
    plan = plan_from_route(route, command)
    if plan is not None:
        log(f"intent route: {route.intent} conf={route.confidence:.2f}")
    return plan


def _local_followup_plan(command: str) -> Plan | None:
    """Handle common Taglish follow-ups without LLM."""
    import re

    text = command.strip()
    lowered = text.lower()
    session = get_session()

    # Resolve pending clarify with a short answer (app name / song / text).
    if session.pending_clarify:
        prompt = session.pending_clarify.lower()
        session.clear_pending_clarify()
        if "app" in prompt or "aling" in prompt:
            app = normalize_app(text)
            if app:
                return Plan(actions=[OpenApp(app=app)], reason="clarify answer", source="heuristic")
        if "kanta" in prompt or "song" in prompt or "i-play" in prompt:
            return Plan(
                actions=[PlaySpotify(query=text)],
                reason="clarify answer",
                source="heuristic",
            )
        if "i-type" in prompt or "type" in prompt:
            return Plan(
                actions=[TypeText(text=text, press_enter=False)],
                reason="clarify answer",
                source="heuristic",
            )

    ordinal = re.match(
        r"^(?:(?:yung|ang|the)\s+)?(?P<which>una|pangalawa|pangatlo|first|second|third|1st|2nd|3rd)(?:\s+(?:one|yun|iyan))?$",
        lowered,
    )
    if ordinal:
        index = {
            "una": 0,
            "first": 0,
            "1st": 0,
            "pangalawa": 1,
            "second": 1,
            "2nd": 1,
            "pangatlo": 2,
            "third": 2,
            "3rd": 2,
        }.get(ordinal.group("which"))
        if index is not None:
            picked = session.pick_choice(index)
            if picked:
                if session.last_spotify_query or "spotify" in (session.last_plan_summary or ""):
                    return Plan(
                        actions=[PlaySpotify(query=picked)],
                        reason="followup choice song",
                        source="heuristic",
                    )
                app = normalize_app(picked)
                if app:
                    return Plan(actions=[OpenApp(app=app)], reason="followup choice app", source="heuristic")
                return Plan(
                    actions=[SearchWeb(query=picked)],
                    reason="followup choice search",
                    source="heuristic",
                )

    if re.match(r"^(?:same(?:\s+lang)?|ulitin|again|isa\s+pa|ulit|do it again)$", lowered):
        intent = session.last_intent
        obj = session.last_object
        if intent == "play_spotify" and (obj or session.last_spotify_query):
            return Plan(
                actions=[PlaySpotify(query=obj or session.last_spotify_query or "")],
                reason="followup same song",
                source="heuristic",
            )
        if intent == "type_text" and (obj or session.last_typed_text) and session.typing_target():
            return Plan(
                actions=[TypeText(text=obj or session.last_typed_text or "", press_enter=False)],
                reason="followup same type",
                source="heuristic",
            )
        if intent == "search_web" and (obj or session.last_search_query):
            return Plan(
                actions=[SearchWeb(query=obj or session.last_search_query or "")],
                reason="followup same search",
                source="heuristic",
            )
        if intent == "open_app" and (obj or session.last_opened_app):
            app = normalize_app(obj or session.last_opened_app or "")
            if app:
                return Plan(actions=[OpenApp(app=app)], reason="followup same open", source="heuristic")
        if session.last_spotify_query:
            return Plan(
                actions=[PlaySpotify(query=session.last_spotify_query)],
                reason="followup same song",
                source="heuristic",
            )
        if session.last_typed_text and session.typing_target():
            return Plan(
                actions=[TypeText(text=session.last_typed_text, press_enter=False)],
                reason="followup same type",
                source="heuristic",
            )
        if session.last_search_query:
            return Plan(
                actions=[SearchWeb(query=session.last_search_query)],
                reason="followup same search",
                source="heuristic",
            )

    # Bare close / focus after CAST session (no app name spoken).
    if re.match(
        r"^(?:close|isara|i-?close|pakisara|ipasara)(?:\s+mo)?(?:\s+(?:na|nga|please|po))?$",
        lowered,
    ):
        target = session.last_focused_app or session.last_opened_app
        if target:
            return Plan(
                actions=[CloseWindow(app=target)],
                reason="followup close last",
                source="heuristic",
            )
    if re.match(
        r"^(?:focus|fokus|i-?focus|switch(?:\s+to)?|balik)(?:\s+(?:dito|here|mo|na))?$",
        lowered,
    ):
        target = session.last_focused_app or session.last_opened_app
        if target:
            return Plan(
                actions=[FocusApp(app=target)],
                reason="followup focus last",
                source="heuristic",
            )

    # Follow-up type into the app we just opened (before generic heuristics).
    type_match = re.match(
        r"^(?:type|i-?type|mag-?type|isulat|i-?sulat|sulat(?:an)?(?:\s+mo)?|input|i-?input|write)"
        r"(?:\s+mo)?\s+(?:in\s+)?(?P<text>.+)$",
        text,
        flags=re.IGNORECASE,
    )
    if type_match:
        target = session.typing_target() or session.last_opened_app or session.last_focused_app
        typed = (type_match.group("text") or "").strip().strip("\"'")
        if target and typed and " in " not in typed.lower() and not re.search(r"\s(?:sa|on)\s+", typed, re.I):
            from aspin.apps import wrap_typed_text
            from aspin.perceive import app_visible

            wrapped = wrap_typed_text(target, typed)
            press_enter = target in {"terminal", "powershell", "browser", "chrome", "edge", "cmd"}
            typed_action = TypeText(text=wrapped, press_enter=press_enter)
            if app_visible(target):
                return Plan(
                    actions=[FocusApp(app=target), Wait(seconds=0.35), typed_action],
                    reason="followup type",
                    source="heuristic",
                )
            return Plan(
                actions=[OpenApp(app=target), Wait(seconds=0.45), typed_action],
                reason="followup type",
                source="heuristic",
            )

    # Song correction: "hindi yan, espresso" / "not that, play About You"
    song_corr = re.match(
        r"^(?:hindi|no|not)\s+(?:yan|iyan|yun|yung|that(?: one)?|it|yung kanta)[, ]+"
        r"(?:(?:play|patugtog(?:in)?(?:\s+mo)?(?:\s+ng)?)\s+)?(?P<query>.+)$",
        lowered,
    )
    if song_corr and session.last_spotify_query:
        return Plan(
            actions=[PlaySpotify(query=song_corr.group("query").strip())],
            reason="followup song correction",
            source="heuristic",
        )

    # Type correction: "mali, type hello" / "wrong, hello world"
    type_corr = re.match(
        r"^(?:mali|wrong|hindi yan|not that)[, ]+"
        r"(?:(?:type|i-?type|isulat(?:\s+mo)?)\s+)?(?P<text>.+)$",
        lowered,
    )
    if type_corr and session.typing_target():
        return Plan(
            actions=[TypeText(text=type_corr.group("text").strip(), press_enter=False)],
            reason="followup type correction",
            source="heuristic",
        )

    # Cancel while pending clarify
    if re.match(r"^(?:cancel|never mind|huwag na|wag na|tama na)$", lowered):
        session.clear_pending_clarify()
        return Plan(
            actions=[AskPopup(title="CAST", message="Sige, cancel.")],
            reason="cancel",
            source="heuristic",
        )

    # "hindi, chrome" / "hindi notepad — chrome"
    corr = re.match(
        r"^(?:hindi|no|wag)[, ]+(?:yung\s+|ang\s+)?(?P<app>.+)$",
        lowered,
    )
    if corr:
        app = normalize_app(corr.group("app"))
        if app:
            return Plan(actions=[OpenApp(app=app)], reason="followup correction", source="heuristic")
    # "palitan mo ng X"
    swap = re.match(
        r"^(?:palitan(?:\s+mo)?(?:\s+ng)?|change(?:\s+to)?|switch(?:\s+to)?)\s+(?P<app>.+)$",
        lowered,
    )
    if swap:
        app = normalize_app(swap.group("app"))
        if app:
            return Plan(actions=[OpenApp(app=app)], reason="followup swap", source="heuristic")
    return None
