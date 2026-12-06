"""Unified turn pipeline: transcript/command → plan → safety → execute."""

from __future__ import annotations

import re

from aspin.bus import emit, emit_error, log
from aspin.decision import Decision, Effect, publish
from aspin.config import Config, async_pipeline as _async_pipeline, load_config
from aspin.confirm import needs_confirmation, set_pending
from aspin.dbg import agent_log
from aspin.loop import run_plan, set_reply_lang
from aspin.logger import log_event
from aspin.normalize import cleanup_transcript
from aspin.overlay import show_ask
from aspin.plan_runner import execute_safe_plan
from aspin.planner import plan_preview, plan_turn
from aspin.qa import detect_reply_lang
from aspin.safety import refusal_message, review_plan
from aspin.speech import speakable_ack, speakable_plan
from aspin.status import AgentStatus, set_status
from aspin.timing import log_ms
from aspin.transcript import Transcript
from aspin.tts import speak, speak_async
from aspin.turn_types import TurnResult
from aspin.types import OpenApp, Plan
import time

_DEMO_MODE_CMD = re.compile(
    r"^(?:(?:cast|aspin|aspen)\s+)?demo\s+mode\s+(?P<state>on|off|enable|disable)\s*$",
    re.IGNORECASE,
)


def handle_turn(
    command: str,
    *,
    dry_run: bool = False,
    transcript: Transcript | None = None,
    plan: Plan | None = None,
    skip_confirm: bool = False,
    config: Config | None = None,
) -> int:
    """Single entry: cleanup → plan → safety → confirm → execute or queue."""
    config = config or load_config()
    before_cleanup = command
    command = cleanup_transcript(command)
    agent_log(
        "B",
        "aspin/turn.py:handle_turn",
        "after cleanup",
        {"before": before_cleanup, "after": command, "changed": before_cleanup != command},
    )
    lang = detect_reply_lang(command)
    set_reply_lang(lang)

    demo_match = _DEMO_MODE_CMD.match(command.strip())
    if demo_match is not None:
        from aspin.config_io import apply_config_updates

        enabled = demo_match.group("state").lower() in {"on", "enable"}
        config = apply_config_updates({"presentation_mode": enabled})
        msg = (
            ("Naka-on ang demo mode." if enabled else "Naka-off ang demo mode.")
            if lang == "tl"
            else ("Demo mode on." if enabled else "Demo mode off.")
        )
        emit("will_do", text=msg, sticky=True)
        set_status(AgentStatus.LISTENING, presentation_mode=config.presentation_mode)
        return 0

    set_status(AgentStatus.PLANNING, presentation_mode=config.presentation_mode)
    try:
        from aspin.phone_remote import remote_state

        remote_state().set_phase("planning", will=command)
    except Exception:  # noqa: BLE001
        pass
    chosen: Plan | None = plan
    if chosen is None:
        t_plan = time.perf_counter()
        chosen = plan_turn(
            config,
            command,
            raw=transcript.raw if transcript else None,
        )
        log_ms("plan", int((time.perf_counter() - t_plan) * 1000))
    agent_log(
        "C",
        "aspin/turn.py:handle_turn",
        "plan chosen",
        {
            "command": command,
            "raw": transcript.raw if transcript else None,
            "source": chosen.source,
            "reason": chosen.reason,
            "actions": [
                {
                    "type": a.type,
                    **{k: getattr(a, k) for k in ("app", "text", "name", "query", "where") if hasattr(a, k)},
                }
                for a in chosen.actions
            ],
        },
    )
    if (
        chosen.actions
        and len(chosen.actions) == 1
        and isinstance(chosen.actions[0], OpenApp)
        and chosen.source == "heuristic"
    ):
        emit("will_do", text=speakable_plan(chosen, lang), sticky=True)
        set_status(AgentStatus.ACTING, presentation_mode=config.presentation_mode)

    safe = review_plan(command, chosen)
    if safe is None or not chosen.actions:
        message = (
            refusal_message(command, chosen)
            if safe is None
            else (chosen.reason or "Hindi ko na-catch. Ulitin mo. Try: CAST open Spotify.")
        )
        log(message)
        publish(Decision(Effect.DENY, message, command), raw=command, sticky=True, emitter=emit)
        emit_error(
            message,
            code="refused" if safe is None else "empty_plan",
            hint="Try: CAST open Spotify · CAST open Notepad · CAST ano ang RAM",
            lang=lang,
        )
        if not dry_run and config.speak_replies:
            speak_async(config, "Hindi ko na-catch. Subukan: CAST open Spotify.")
        log_event(
            config,
            command=command,
            actions=chosen.actions,
            result="refused" if safe is None else "empty_plan",
            planner_source=chosen.source,
            extra={"raw": transcript.raw if transcript else command},
        )
        set_status(AgentStatus.LISTENING, presentation_mode=config.presentation_mode)
        try:
            from aspin.phone_remote import remote_state

            remote_state().finish_job(message, error=True)
        except Exception:  # noqa: BLE001
            pass
        return 1 if safe is None else 0

    confirm_msg = None if skip_confirm else needs_confirmation(
        raw=transcript.raw if transcript else command,
        cleaned=command,
        plan=safe,
        avg_logprob=transcript.avg_logprob if transcript else 0.0,
        confirm_enabled=config.confirm_ambiguous,
    )
    if confirm_msg and not dry_run:
        set_pending(safe, command, confirm_msg, ttl_seconds=config.confirm_ttl_seconds)
        publish(Decision(Effect.NEED_OO, confirm_msg, command), raw=command, sticky=True, emitter=emit)
        show_ask("CAST", confirm_msg)
        speak_async(config, confirm_msg)
        log_event(
            config,
            command=command,
            actions=safe.actions,
            result="await_confirm",
            planner_source=safe.source,
            extra={"raw": transcript.raw if transcript else command, "confirm": confirm_msg},
        )
        set_status(AgentStatus.LISTENING, presentation_mode=config.presentation_mode)
        try:
            from aspin.phone_remote import remote_state

            remote_state().set_will(confirm_msg)
            remote_state().set_phase("done")
            remote_state().set_answer(confirm_msg)
        except Exception:  # noqa: BLE001
            pass
        return 0

    if safe.reason == "clarify":
        message = safe.actions[0].message if safe.actions else "Hindi ko na-catch. Ulitin mo."
        emit("will_do", text=message, sticky=True)
        show_ask("CAST", message)
        set_status(AgentStatus.LISTENING, presentation_mode=config.presentation_mode)
        try:
            from aspin.phone_remote import remote_state

            remote_state().set_will(message)
            remote_state().set_phase("done")
            remote_state().set_answer(message)
        except Exception:  # noqa: BLE001
            pass
        return 0

    log(plan_preview(safe))
    emit("will_do", text=speakable_plan(safe, lang), sticky=True)
    try:
        from aspin.phone_remote import remote_state

        remote_state().set_will(speakable_plan(safe, lang))
        remote_state().set_phase("acting")
    except Exception:  # noqa: BLE001
        pass
    agent_log(
        "C",
        "aspin/turn.py:handle_turn",
        "will execute",
        {
            "command": command,
            "speakable": speakable_plan(safe, lang),
            "source": safe.source,
            "reason": safe.reason,
            "action_types": [a.type for a in safe.actions],
        },
    )
    video_demo = safe.reason == "video-demo"
    is_qa = safe.reason.endswith("question") or (
        len(safe.actions) == 1 and safe.actions[0].type == "ask_popup"
    )
    if not dry_run and config.speak_replies and not is_qa:
        ack = speakable_ack(safe, lang)
        if ack:
            speak_async(config, ack)

    if dry_run:
        run = run_plan(config, safe.actions, dry_run=True)
        log_event(
            config,
            command=command,
            actions=safe.actions,
            result="dry-run",
            planner_source=safe.source,
            extra={"results": run.results, "raw": transcript.raw if transcript else command},
        )
        set_status(AgentStatus.LISTENING, presentation_mode=config.presentation_mode)
        return 0

    if _async_pipeline(config):
        from aspin.action_queue import enqueue_plan

        if not enqueue_plan(
            config,
            command=command,
            safe=safe,
            transcript=transcript,
            video_demo=video_demo,
        ):
            emit("error", text="Puno ang pila — hintayin munang matapos yung last commands.")
            set_status(AgentStatus.LISTENING)
            try:
                from aspin.phone_remote import remote_state

                remote_state().finish_job("queue full", error=True)
            except Exception:  # noqa: BLE001
                pass
            return 1
        try:
            from aspin.phone_remote import remote_state

            remote_state().set_phase("queued")
        except Exception:  # noqa: BLE001
            pass
        return 0

    result = execute_safe_plan(
        config,
        command=command,
        safe=safe,
        transcript=transcript,
        video_demo=video_demo,
    )
    return result.code


def run_once(
    command: str,
    *,
    dry_run: bool = False,
    transcript: Transcript | None = None,
    plan: Plan | None = None,
    skip_confirm: bool = False,
) -> int:
    """Backward-compatible alias for CLI, tests, and rehearsal scripts."""
    return handle_turn(
        command,
        dry_run=dry_run,
        transcript=transcript,
        plan=plan,
        skip_confirm=skip_confirm,
    )
