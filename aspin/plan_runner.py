"""Synchronous plan execution — shared by turn pipeline and action queue."""

from __future__ import annotations

from aspin.config import Config
from aspin.executor import StoppedError
from aspin.logger import log_event
from aspin.loop import run_plan
from aspin.planner import remember_success
from aspin.status import AgentStatus, refresh_listening_hint, set_status
from aspin.timing import log_ms
from aspin.transcript import Transcript
from aspin.tts import speak
from aspin.turn_types import TurnResult
from aspin.types import Plan
import time


def _try_recovery(
    config: Config,
    *,
    command: str,
    failed: Plan,
    run,
) -> TurnResult | None:
    """One bounded Ollama repair attempt after verify/partial failure."""
    import os

    from aspin.bus import emit, log
    from aspin.llm import chat_json, ollama_available
    from aspin.perceive import describe_desktop, describe_foreground_ui
    from aspin.planner import _coerce_plan, remember_success
    from aspin.planner_ollama import planner_timeout
    from aspin.safety import review_plan
    from aspin.session import get_session

    session = get_session()
    if session.recovery_used or os.environ.get("ASPIN_SKIP_OLLAMA") == "1":
        return None
    if not ollama_available(config):
        return None
    session.recovery_used = True
    failure = "; ".join(run.results[-4:]) if run.results else run.outcome
    session.remember_failure(failure)
    desktop = describe_desktop()
    if len(desktop) > 600:
        desktop = desktop[:600].rstrip() + "…"
    ui = describe_foreground_ui(limit=12)
    if len(ui) > 500:
        ui = ui[:500].rstrip() + "…"
    draft = [action.model_dump() for action in failed.actions[:8]]
    user = (
        f"User command: {command}\n"
        f"Failed plan: {draft}\n"
        f"Failure: {failure}\n"
        f"{desktop}\n{ui}\n"
        "Return a corrected JSON plan with fewer actions. "
        "Prefer focus/open/type/search fixes. No destructive actions. JSON only."
    )
    emit("will_do", text="Trying again…", sticky=False)
    parsed = chat_json(
        config,
        "You are CAST recovery planner. Return {\"actions\":[...],\"reason\":\"repair\"} only.",
        user,
        timeout=min(planner_timeout(config), 10.0),
    )
    if not parsed:
        return None
    repair = _coerce_plan(parsed, "ollama")
    if repair is None or not repair.actions:
        return None
    safe = review_plan(command, repair)
    if safe is None:
        return None
    log("recovery plan attempt")
    repaired_run = run_plan(
        config,
        safe.actions,
        dry_run=False,
        fail_soft=True,
        quiet=False,
        deadline=None,
    )
    if repaired_run.ok:
        remember_success(safe)
    log_event(
        config,
        command=command,
        actions=safe.actions,
        result=("recovered" if repaired_run.ok else repaired_run.outcome),
        planner_source=safe.source,
        extra={"results": repaired_run.results, "recovery": True, "prior_failure": failure},
    )
    return TurnResult(
        code=0 if repaired_run.ok else 1,
        outcome=repaired_run.outcome if not repaired_run.ok else "ok",
        planner_source=safe.source,
    )


def execute_safe_plan(
    config: Config,
    *,
    command: str,
    safe: Plan,
    transcript: Transcript | None,
    video_demo: bool,
    queued: bool = False,
    deadline: float | None = None,
) -> TurnResult:
    """Run a reviewed plan synchronously."""
    from aspin.bus import log

    set_status(AgentStatus.ACTING, presentation_mode=config.presentation_mode)
    extra_base = {"raw": transcript.raw if transcript else command}
    if queued:
        extra_base["queued"] = True
    try:
        t_exec = time.perf_counter()
        run = run_plan(
            config,
            safe.actions,
            dry_run=False,
            fail_soft=True,
            quiet=video_demo,
            deadline=deadline,
        )
        log_ms("exec", int((time.perf_counter() - t_exec) * 1000))
        if run.ok:
            remember_success(safe)
        elif run.outcome in {"verify_failed", "partial"} and not video_demo:
            repaired = _try_recovery(config, command=command, failed=safe, run=run)
            if repaired is not None:
                return repaired
        elif run.outcome == "timeout":
            from aspin.messages import timeout_fail

            timeout_fail(command)
        log_event(
            config,
            command=command,
            actions=safe.actions,
            result=run.outcome,
            planner_source=safe.source,
            extra={**extra_base, "results": run.results},
        )
        detail = "; ".join(run.results[-4:]) if run.results else run.outcome
        try:
            from aspin.phone_remote import remote_state

            remote_state().finish_job(
                f"{run.outcome}: {detail}" if detail else run.outcome,
                error=not run.ok,
            )
        except Exception:  # noqa: BLE001
            pass
        return TurnResult(
            code=0 if run.ok else 1,
            outcome=run.outcome,
            planner_source=safe.source,
        )
    except StoppedError:
        log("Stopped before finishing the plan.")
        if not config.always_listen:
            speak(config, "Tumigil ako. Stopped.")
        log_event(
            config,
            command=command,
            actions=safe.actions,
            result="stopped",
            planner_source=safe.source,
            extra=extra_base,
        )
        try:
            from aspin.phone_remote import remote_state

            remote_state().finish_job("stopped", error=True)
        except Exception:  # noqa: BLE001
            pass
        return TurnResult(code=130, outcome="stopped", planner_source=safe.source)
    except Exception as exc:  # noqa: BLE001
        log(f"Error: {exc}")
        if not config.always_listen:
            speak(config, "May problema. I didn't continue.")
        log_event(
            config,
            command=command,
            actions=safe.actions,
            result="error",
            planner_source=safe.source,
            extra={**extra_base, "results": [str(exc)]},
        )
        try:
            from aspin.phone_remote import remote_state

            remote_state().finish_job(str(exc), error=True)
        except Exception:  # noqa: BLE001
            pass
        return TurnResult(code=1, outcome="error", planner_source=safe.source)
    finally:
        if queued:
            from aspin.action_queue import is_busy, queue_depth

            if is_busy():
                depth = queue_depth()
                if depth > 0:
                    set_status(
                        AgentStatus.QUEUED,
                        presentation_mode=config.presentation_mode,
                        queue_depth=depth,
                    )
                else:
                    set_status(
                        AgentStatus.ACTING,
                        presentation_mode=config.presentation_mode,
                        queue_depth=0,
                    )
            else:
                set_status(AgentStatus.LISTENING, presentation_mode=config.presentation_mode)
                refresh_listening_hint()
        else:
            set_status(AgentStatus.LISTENING, presentation_mode=config.presentation_mode)
            refresh_listening_hint()
