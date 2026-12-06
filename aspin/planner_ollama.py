"""Ollama planner arbitration — heuristic draft review."""

from __future__ import annotations

import json

from aspin.config import Config
from aspin.confirm import transcript_was_repaired
from aspin.llm import chat_json
from aspin.perceive import describe_desktop, describe_foreground_ui
from aspin.types import AskPopup, Plan

# Imported from planner at call time to avoid circular imports for last_plan / _LAST_UTTERANCE
_SYSTEM = ""  # set by planner via init_ollama_planner


def init_ollama_planner(*, system_prompt: str) -> None:
    global _SYSTEM
    _SYSTEM = system_prompt


def planner_timeout(config: Config) -> float:
    base = float(getattr(config, "planner_timeout_seconds", 10.0) or 10.0)
    if config.presentation_mode:
        return min(base, 12.0)
    return max(3.0, min(base, 60.0))


def heuristic_is_high_confidence(plan: Plan, *, raw: str | None, cleaned: str) -> bool:
    """Exact open/type/play/close/quit drafts that should skip Ollama in auto mode."""
    if plan.source != "heuristic" or not plan.actions:
        return False
    if plan.reason == "video-demo":
        return True
    if raw and transcript_was_repaired(raw, cleaned):
        return False
    types = {action.type for action in plan.actions}
    high = {
        "heuristic open",
        "heuristic open many",
        "heuristic open pair",
        "heuristic open+type",
        "heuristic spotify",
        "heuristic close",
        "heuristic close pronoun",
        "heuristic close title",
        "heuristic quit",
        "heuristic quit spotify",
        "heuristic search",
        "heuristic youtube",
        "heuristic focus",
        "heuristic focus pronoun",
        "heuristic focus title",
        "heuristic pause",
        "heuristic media",
        "intent open",
        "intent close",
        "intent spotify",
        "intent focus",
        "intent search",
        "intent type",
        "followup same song",
        "followup same type",
        "followup same search",
        "followup choice song",
        "followup choice app",
        "followup choice search",
        "followup correction",
        "followup swap",
        "followup song correction",
        "followup type correction",
        "clarify answer",
    }
    if plan.reason in high and types <= {
        "open_app",
        "wait",
        "type_text",
        "play_spotify",
        "close_window",
        "quit_app",
        "search_web",
    }:
        return True
    if len(plan.actions) == 1 and plan.actions[0].type in {
        "open_app",
        "play_spotify",
        "quit_app",
        "search_web",
    }:
        return True
    return False


def heuristic_needs_arbitration(plan: Plan, *, raw: str | None, cleaned: str) -> bool:
    """True when a heuristic draft should be reviewed by Ollama before acting."""
    if plan.reason == "video-demo":
        return False
    if plan.source != "heuristic":
        return False
    if not plan.actions:
        return False
    if len(plan.actions) == 1 and isinstance(plan.actions[0], AskPopup):
        return False
    if heuristic_is_high_confidence(plan, raw=raw, cleaned=cleaned):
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
        return False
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


def should_arbitrate(config: Config, plan: Plan, *, raw: str | None, cleaned: str) -> bool:
    mode = (getattr(config, "planner_arbitration", "auto") or "auto").strip().lower()
    if mode == "never":
        return False
    if mode == "always":
        return plan.source == "heuristic" and bool(plan.actions) and plan.reason != "video-demo"
    return heuristic_needs_arbitration(plan, raw=raw, cleaned=cleaned)


def planner_user_prompt(
    config: Config,
    command: str,
    *,
    last_plan_fn,
    last_utterance: str,
) -> str:
    desktop = describe_desktop()
    if len(desktop) > 800:
        desktop = desktop[:800].rstrip() + "…"
    ui_tree = describe_foreground_ui(limit=16)
    if len(ui_tree) > 700:
        ui_tree = ui_tree[:700].rstrip() + "…"
    last = last_plan_fn()
    last_line = ""
    if last is not None and last.actions:
        bits: list[str] = []
        for action in last.actions[:8]:
            app = getattr(action, "app", None)
            bits.append(f"{action.type}:{app}" if app else action.type)
        last_line = "Last plan: " + ", ".join(bits)
    prev = last_utterance.strip()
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


def arbitrate_with_ollama(
    config: Config,
    command: str,
    *,
    raw: str | None,
    draft: Plan,
    coerce_plan,
    last_plan_fn,
    last_utterance: str,
) -> Plan | None:
    draft_bits = [action.model_dump() for action in draft.actions[:10]]
    user = planner_user_prompt(
        config,
        command,
        last_plan_fn=last_plan_fn,
        last_utterance=last_utterance,
    )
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
        timeout=planner_timeout(config),
    )
    if not parsed:
        return None
    return coerce_plan(parsed, "ollama")
