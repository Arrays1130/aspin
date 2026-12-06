from __future__ import annotations

import json
import os
import re
import time

from aspin.apps import get_any_spec, get_spec, normalize_app
from aspin.bus import emit, emit_caption_delta, log
from aspin.config import Config
from aspin.dbg import agent_log
from aspin.llm import chat_json, ollama_available
from aspin.planner_ollama import (
    arbitrate_with_ollama,
    heuristic_needs_arbitration,
    init_ollama_planner,
    planner_timeout,
    planner_user_prompt,
    should_arbitrate,
)
from aspin.perceive import app_visible, describe_desktop, describe_foreground_ui
from aspin.qa import (
    detect_reply_lang,
    extract_question,
    is_knowledge_question,
    lookup_faq,
    plan_question_streaming,
    question_plan as qa_question_plan,
)
from aspin.safety import ALLOWED_TYPES
from aspin.session import get_session
from aspin.types import (
    Action,
    AskPopup,
    CloseWindow,
    FocusApp,
    MoveWindow,
    OpenApp,
    Plan,
    PlaySpotify,
    QuitApp,
    SpawnWindow,
    SearchWeb,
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

init_ollama_planner(system_prompt=_SYSTEM)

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
    get_session().remember_plan_summary(plan)


def remember_success(plan: Plan) -> None:
    global _LAST_SUCCESS_PLAN
    if not plan.actions:
        return
    if plan.reason in {"clarify", "repeat"}:
        return
    _LAST_SUCCESS_PLAN = plan
    _touch_context()
    _update_music_context(plan)
    get_session().remember_plan_summary(plan)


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


def _session_typing_app(plan: Plan | None = None) -> str | None:
    """Bind follow-up typing to session-opened app, then last plan app."""
    target = get_session().typing_target()
    if target:
        return target
    return _plan_app(plan if plan is not None else last_plan())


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


_CLARIFY = (
    "Ano ba talaga gusto mong gawin? "
    "Halimbawa: buksan Notepad, play espresso, o hanapin sa YouTube."
)


def _clarify_plan() -> Plan:
    return Plan(
        actions=[AskPopup(title="CAST", message=_CLARIFY)],
        reason="clarify",
        source="heuristic",
    )


def _looks_partial_multi_intent(command: str, plan: Plan) -> bool:
    """Heuristic returned only part of a chained open+type / multi-clause utos."""
    if not plan.actions:
        return False
    from aspin.planner_rewrite import rewrite_conversational
    from aspin.normalize import cleanup_transcript

    low = rewrite_conversational(cleanup_transcript(command or "")).lower()
    has_chain = bool(re.search(r"\b(tapos|saka|and then|then|\band\b)\b", low))
    has_type = bool(
        re.search(
            r"\b(type|i-?type|isulat|i-?sulat|sulat(?:an)?|input|write)\b",
            low,
            re.IGNORECASE,
        )
    )
    has_open = bool(re.search(r"\b(open|buksan|launch|start)\b", low, re.IGNORECASE))
    only_open = len(plan.actions) == 1 and isinstance(plan.actions[0], OpenApp)
    if only_open and has_open and has_type:
        return True
    if has_chain and len(plan.actions) == 1 and plan.reason != "multi-intent":
        return True
    return False


from aspin.planner_heuristic import _in_music_context, _single_heuristic, heuristic_plan


def _sanitize_actions(actions: list[Action]) -> list[Action]:
    kept: list[Action] = []
    for action in actions:
        if action.type not in ALLOWED_TYPES:
            continue
        if isinstance(action, CloseWindow):
            # Title-based / foreground close is allowed without a known app.
            if action.title or not action.app:
                kept.append(action)
                continue
            name = normalize_app(action.app)
            if get_any_spec(name) is None:
                # Keep as title close rather than dropping.
                kept.append(action.model_copy(update={"app": "", "title": action.app}))
                continue
            kept.append(action.model_copy(update={"app": name}))
            continue
        if isinstance(action, (OpenApp, SpawnWindow, FocusApp)):
            name = normalize_app(action.app)
            action = action.model_copy(update={"app": name})
        elif isinstance(action, QuitApp):
            name = normalize_app(action.app)
            if name not in {"spotify"}:
                log(f"Refused quit for '{action.app}' — allowlist only.")
                continue
            action = action.model_copy(update={"app": name})
        elif isinstance(action, MoveWindow) and action.app:
            name = normalize_app(action.app)
            if get_any_spec(name) is None:
                log(f"Unknown app '{action.app}' on move — clearing app target.")
                action = action.model_copy(update={"app": None})
            else:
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
    source_name = source if source in {"ollama", "gemini", "heuristic", "refused"} else "heuristic"
    return Plan(actions=actions, reason=str(data.get("reason") or ""), source=source_name)


# Backward-compatible alias for tests
_heuristic_needs_arbitration = heuristic_needs_arbitration
_arbitrate_with_ollama = arbitrate_with_ollama


def plan_command(config: Config, command: str, *, raw: str | None = None) -> Plan:
    global _LAST_UTTERANCE
    try:
        from aspin.session import get_session

        get_session().push_utterance(command)
    except Exception:
        pass
    # Corrections / "same lang" / "yung una" beat generic heuristics.
    from aspin.planner_intent import local_followup_plan

    follow = local_followup_plan(command)
    if follow is not None:
        remember_plan(follow)
        _LAST_UTTERANCE = command
        log(f"plan via {follow.source} (follow-up)")
        return follow
    fallback = heuristic_plan(command, config)
    skip_ollama = os.environ.get("ASPIN_SKIP_OLLAMA") == "1"
    needs_intent = False
    if fallback is not None and (
        (
            len(fallback.actions) == 1
            and isinstance(fallback.actions[0], AskPopup)
            and fallback.reason == "clarify"
        )
        or _looks_partial_multi_intent(command, fallback)
    ):
        needs_intent = True
    if needs_intent:
        from aspin.planner_intent import route_intent_to_plan

        routed = route_intent_to_plan(config, command, raw=raw)
        if routed is not None and routed.reason != "clarify":
            fallback = routed
        elif fallback is not None and fallback.reason == "clarify":
            # Keep warm clarify from heuristic / default
            pass
    if fallback is not None:
        if (
            not skip_ollama
            and should_arbitrate(config, fallback, raw=raw, cleaned=command)
            and ollama_available(config)
        ):
            arbitrated = arbitrate_with_ollama(
                config,
                command,
                raw=raw,
                draft=fallback,
                coerce_plan=_coerce_plan,
                last_plan_fn=last_plan,
                last_utterance=_LAST_UTTERANCE,
            )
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
    # No heuristic match — try intent router (slots) then Q&A / Ollama.
    from aspin.planner_intent import route_intent_to_plan

    routed = route_intent_to_plan(config, command, raw=raw)
    if routed is not None:
        remember_plan(routed)
        _LAST_UTTERANCE = command
        log(f"plan via {routed.source} (intent)")
        return routed
    if is_knowledge_question(command):
        qa = qa_question_plan(config, command)
        remember_plan(qa)
        _LAST_UTTERANCE = command
        log(f"plan via {qa.source}")
        return qa
    if not skip_ollama and ollama_available(config):
        parsed = chat_json(
            config,
            _SYSTEM,
            planner_user_prompt(
                config,
                command,
                last_plan_fn=last_plan,
                last_utterance=_LAST_UTTERANCE,
            ),
            timeout=planner_timeout(config),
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
            if qa.actions and qa.source in {"ollama", "gemini"}:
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


def plan_turn(
    config: Config,
    command: str,
    *,
    raw: str | None = None,
) -> Plan:
    """Single planner entry: streaming Q&A or command planning."""
    if is_knowledge_question(command):
        lang = detect_reply_lang(command)
        topic = extract_question(command) or command.strip()
        if lookup_faq(topic, lang) is None:
            emit("will_do", text="Thinking…", sticky=False)

        def _stream_caption(text: str, done: bool) -> None:
            emit_caption_delta(text, done=done)

        return plan_question_streaming(config, command, on_chunk=_stream_caption)
    return plan_command(config, command, raw=raw)
