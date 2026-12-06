from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Literal

from aspin.apps import app_process_running, find_app_window, get_spec, launch_app, open_wait_for
from aspin.bus import emit, emit_error, log
from aspin.messages import focus_fail, timeout_fail
from aspin.config import Config
from aspin.dbg import agent_log
from aspin.executor import StoppedError, configure_mouse, execute_action, execute_plan
from aspin.hotkeys import is_stopped
from aspin.overlay import show_ask, show_caption
from aspin.perceive import app_visible, find_ui_rect, take_screenshot, window_visible
from aspin.session import get_session
from aspin.speech import speakable_status
from aspin.tts import speak_async
from aspin.types import (
    Action,
    AskPopup,
    Caption,
    ClickAt,
    ClickUi,
    MoveWindow,
    OpenApp,
    PlaySpotify,
    SearchWeb,
    SpawnWindow,
    TypeText,
)
from aspin.win32util import window_rect
from aspin.exec_focus import ensure_app_focused, last_focused_app, reset_focus_ok
import aspin.executor as executor

PlanOutcome = Literal["ok", "partial", "verify_failed", "timeout"]

# Set by callers (e.g. __main__) from the latest utterance for bilingual acks/errors.
_reply_lang: str | None = None


def set_reply_lang(lang: str | None) -> None:
    global _reply_lang
    _reply_lang = lang


def _lang() -> str | None:
    return _reply_lang


def reply_lang() -> str | None:
    """Latest utterance language hint for bilingual HUD messages."""
    return _reply_lang


@dataclass
class PlanRunResult:
    """Honest execution outcome — callers must not remember_success unless ok."""

    results: list[str] = field(default_factory=list)
    outcome: PlanOutcome = "ok"

    @property
    def ok(self) -> bool:
        return self.outcome == "ok"


def _verify(action: Action) -> bool:
    if isinstance(action, OpenApp):
        return app_visible(action.app) or app_process_running(action.app)
    if isinstance(action, SearchWeb):
        return window_visible(["Google", "Chrome", "Edge", "Firefox"])
    if isinstance(action, PlaySpotify):
        if not app_visible("spotify"):
            return False
        pause = find_ui_rect("Pause", window_titles=["Spotify"])
        return pause is not None
    if isinstance(action, SpawnWindow):
        spec = get_spec(action.app)
        return window_visible(spec.titles if spec else [action.app])
    if isinstance(action, TypeText):
        # Keystrokes already went out. HUD/overlay often steals focus afterward —
        # do not treat that as a typing failure.
        target = get_session().typing_target() or last_focused_app()
        if not target:
            return False
        return True
    if isinstance(action, MoveWindow):
        app = action.app or get_session().typing_target() or last_focused_app()
        if not app:
            return True
        window = find_app_window(app)
        if window is None:
            return False
        rect = window_rect(int(window.hwnd))
        return rect is not None
    return True


def _prepare_type(config: Config, last_app: str | None) -> None:
    target = last_app or get_session().typing_target()
    if not target:
        return
    get_session().remember_app(target)
    from aspin.exec_focus import set_focus_state

    if ensure_app_focused(target, config):
        set_focus_state(ok=True, app=target)
        return
    # Focus failed — reopen once, then focus again (follow-up type after open).
    try:
        launch_app(target)
    except Exception as exc:  # noqa: BLE001
        log(f"reopen {target} skipped: {exc}")
        return
    time.sleep(0.25)
    if ensure_app_focused(target, config):
        set_focus_state(ok=True, app=target)


def _live_caption(action: Action, *, video_demo: bool, wait: bool, config: Config | None = None) -> None:
    if video_demo:
        return
    if isinstance(action, (Caption, AskPopup)):
        return
    line = speakable_status(action, _lang())
    if not line:
        return
    short = line.replace("Sige. ", "").replace("Okay, ", "").replace("Okay. ", "").strip()
    if short:
        from aspin.config import runtime_policy

        duration = runtime_policy(config).caption_duration if config else 0.5
        show_caption(short, duration, wait=wait)


def _failure_hint(action: Action) -> str:
    tl = _lang() == "tl"
    if isinstance(action, OpenApp):
        app = action.app
        return (
            f"I-focus ang {app} (naka-open ba?) o sabihin ulit: open {app}."
            if tl
            else f"Focus {app} if it's open, or say again: open {app}."
        )
    if isinstance(action, TypeText):
        target = get_session().typing_target() or "the target app"
        return (
            f"I-focus muna ang {target} bago mag-type."
            if tl
            else f"Focus {target} before typing."
        )
    if isinstance(action, ClickUi):
        return (
            "Hindi ko makita ang button — ilapit ang window o ulitin."
            if tl
            else "I can't see that button — bring the window closer or retry."
        )
    if isinstance(action, ClickAt):
        return "Hindi ma-click — subukan ulit o ibang command." if tl else "Click failed — try again."
    if isinstance(action, MoveWindow):
        app = action.app or ("ang window" if tl else "the window")
        return (
            f"Buksan mo muna ang {app} bago ilipat."
            if tl
            else f"Open {app} before moving the window."
        )
    if isinstance(action, SearchWeb):
        return "Buksan mo muna ang browser o subukan ulit." if tl else "Open the browser first, or try again."
    if isinstance(action, PlaySpotify):
        return (
            "I-download ang kanta at i-on ang Offline mode, o subukan ulit."
            if tl
            else "Download the track, turn on Offline mode, or try again."
        )
    return "Subukan ulit o sabihin ang utos nang mas malinaw." if tl else "Try again, or say the command more clearly."


def _error_code(action: Action, *, verify: bool = False) -> str:
    if isinstance(action, PlaySpotify):
        return "play_miss" if verify else "verify_fail"
    if isinstance(action, TypeText):
        return "focus_fail"
    if verify:
        return "verify_fail"
    return "action_fail"


def _emit_action_error(action: Action, *, verify: bool = False) -> None:
    from aspin.bus import emit_bilingual_error

    label = action.type
    hint_en = _failure_hint(action)
    hint_tl = "Subukan ulit o sabihin ang utos nang mas malinaw."
    if isinstance(action, TypeText):
        focus_fail(f"type ({label})", label)
        return
    emit_bilingual_error(
        f"Couldn't finish: {label}.",
        f"Hindi natapos ang {label}.",
        command=label,
        code=_error_code(action, verify=verify),
        hint_en=hint_en,
        hint_tl=hint_tl,
    )


def _mark_failed(
    results: list[str],
    message: str,
    *,
    current: PlanOutcome,
    verify: bool = False,
    timed_out: bool = False,
) -> PlanOutcome:
    results.append(message)
    if timed_out:
        return "timeout"
    rank = {"ok": 0, "partial": 1, "verify_failed": 2, "timeout": 3}
    proposed: PlanOutcome = "verify_failed" if verify else "partial"
    return proposed if rank[proposed] >= rank[current] else current


def _spotify_soft_ok(result: str) -> bool:
    return result.startswith("spotify playing") or result.startswith("spotify ambiguous")


def _poll_spotify_pause(seconds: float = 2.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if find_ui_rect("Pause", window_titles=["Spotify"]) is not None:
            return True
        time.sleep(0.2)
    return False


def run_plan(
    config: Config,
    actions: list[Action],
    *,
    dry_run: bool = False,
    fail_soft: bool = False,
    quiet: bool = False,
    deadline: float | None = None,
) -> PlanRunResult:
    if dry_run:
        return PlanRunResult(results=execute_plan(config, actions, dry_run=True), outcome="ok")

    configure_mouse(config)
    results: list[str] = []
    outcome: PlanOutcome = "ok"
    last_app: str | None = get_session().typing_target()
    video_demo = quiet
    previous_quiet = executor._quiet_errors
    executor._quiet_errors = quiet
    # Fresh plan: never inherit a previous focus success for typing honesty.
    reset_focus_ok()
    if not config.always_listen:
        take_screenshot(config)
    try:
        for action in actions:
            if is_stopped():
                raise StoppedError("Panic stop")
            if deadline is not None and time.monotonic() > deadline:
                log("plan timeout")
                timeout_fail()
                outcome = _mark_failed(results, "timeout", current=outcome, timed_out=True)
                break
            if isinstance(action, Caption):
                show_caption(action.text, action.duration, wait=not config.always_listen)
                results.append(f"caption {action.text}")
                continue
            if isinstance(action, AskPopup):
                if is_stopped():
                    outcome = _mark_failed(
                        results, "overlay ask skipped", current=outcome
                    )
                    continue
                # Prefer the lasting SAGOT card — skip short-lived gold caption for Q&A.
                try:
                    show_ask(action.title, action.message)
                except Exception as exc:  # noqa: BLE001
                    log(f"ask popup skipped: {exc}")
                # Always speak Q&A — always_listen skipped this before and felt like no answer.
                spoken = (speakable_status(action, _lang()) or action.message).strip()
                if len(spoken) > 420:
                    spoken = spoken[:417].rsplit(" ", 1)[0] + "…"
                speak_async(config, spoken)
                results.append("overlay ask")
                try:
                    from aspin.phone_remote import remote_state

                    remote_state().set_answer(action.message)
                except Exception:  # noqa: BLE001
                    pass
                continue
            if isinstance(action, OpenApp):
                last_app = action.app
                get_session().remember_app(action.app)
            if isinstance(action, TypeText):
                _prepare_type(config, last_app)
            _live_caption(action, video_demo=video_demo, wait=not config.always_listen, config=config)
            try:
                result = execute_action(config, action)
            except StoppedError:
                raise
            except Exception as exc:  # noqa: BLE001
                if type(exc).__name__ == "FailSafeException":
                    raise StoppedError("Failsafe (mouse to corner)") from exc
                log(f"retrying {action.type}: {exc}")
                from aspin.config import load_config, runtime_policy

                pause = 0.10 if runtime_policy(load_config()).action_fast else 0.25
                time.sleep(pause)
                if isinstance(action, TypeText):
                    _prepare_type(config, last_app)
                try:
                    result = execute_action(config, action)
                except StoppedError:
                    raise
                except Exception as retry_exc:  # noqa: BLE001
                    if type(retry_exc).__name__ == "FailSafeException":
                        raise StoppedError("Failsafe (mouse to corner)") from retry_exc
                    log(f"skip {action.type}: {retry_exc}")
                    _emit_action_error(action)
                    agent_log(
                        "E",
                        "aspin/loop.py:run_plan",
                        "skipped action",
                        {"type": action.type, "error": str(retry_exc)},
                    )
                    outcome = _mark_failed(
                        results, f"skip {action.type}", current=outcome
                    )
                    if not config.always_listen:
                        take_screenshot(config)
                    continue
            result_text = str(result)
            if isinstance(action, OpenApp) and (
                result_text.startswith("focus-fail")
                or result_text.startswith("skipped unknown")
            ):
                outcome = _mark_failed(
                    results,
                    result_text,
                    current=outcome,
                    verify=True,
                )
                if not config.always_listen:
                    take_screenshot(config)
                continue
            verify_types = (OpenApp, SearchWeb, PlaySpotify, SpawnWindow, TypeText, MoveWindow)
            # Soft-OK: executor already confirmed Spotify playback by title.
            if isinstance(action, PlaySpotify) and _spotify_soft_ok(str(result)):
                results.append(result)
                if not config.always_listen:
                    take_screenshot(config)
                time.sleep(0.0 if config.always_listen else config.action_pause)
                continue
            if isinstance(action, verify_types) and not _verify(action):
                log(f"verify failed for {action.type}")
                if isinstance(action, TypeText):
                    _emit_action_error(action, verify=True)
                    outcome = _mark_failed(
                        results,
                        f"verify-fail {action.type}",
                        current=outcome,
                        verify=True,
                    )
                    if not config.always_listen:
                        take_screenshot(config)
                    continue
                if isinstance(action, OpenApp):
                    # Focus-only retry — do not launch a second instance.
                    focused = ensure_app_focused(action.app, config)
                    if focused and _verify(action):
                        results.append(f"focused {action.app} (verify-retry)")
                        if not config.always_listen:
                            take_screenshot(config)
                        time.sleep(0.0 if config.always_listen else config.action_pause)
                        continue
                    _emit_action_error(action, verify=True)
                    outcome = _mark_failed(
                        results,
                        f"verify-fail {action.type}",
                        current=outcome,
                        verify=True,
                    )
                    if not config.always_listen:
                        take_screenshot(config)
                    continue
                if isinstance(action, PlaySpotify):
                    # Longer Pause poll only — do not re-run full library search.
                    if _poll_spotify_pause(2.0):
                        results.append(str(result) + " (pause-ok)")
                        if not config.always_listen:
                            take_screenshot(config)
                        time.sleep(0.0 if config.always_listen else config.action_pause)
                        continue
                    _emit_action_error(action, verify=True)
                    outcome = _mark_failed(
                        results,
                        f"verify-fail {action.type}",
                        current=outcome,
                        verify=True,
                    )
                    if not config.always_listen:
                        take_screenshot(config)
                    continue
                if isinstance(action, MoveWindow) and action.app:
                    # Soft recover: re-focus target, then one more move (no re-open).
                    focused = ensure_app_focused(action.app, config)
                    if focused:
                        try:
                            result = execute_action(config, action) + " (focus-retry)"
                            if _verify(action):
                                results.append(result)
                                if not config.always_listen:
                                    take_screenshot(config)
                                time.sleep(0.0 if config.always_listen else config.action_pause)
                                continue
                        except StoppedError:
                            raise
                        except Exception as move_exc:  # noqa: BLE001
                            log(f"move focus-retry skipped: {move_exc}")
                    _emit_action_error(action, verify=True)
                    outcome = _mark_failed(
                        results,
                        f"verify-fail {action.type}",
                        current=outcome,
                        verify=True,
                    )
                    if not config.always_listen:
                        take_screenshot(config)
                    continue
                log(f"verify failed for {action.type}, retry")
                from aspin.config import load_config, runtime_policy

                pause = 0.10 if runtime_policy(load_config()).action_fast else 0.25
                time.sleep(pause)
                try:
                    result = execute_action(config, action) + " (retried)"
                    if not _verify(action):
                        _emit_action_error(action, verify=True)
                        outcome = _mark_failed(
                            results,
                            f"verify-fail {action.type}",
                            current=outcome,
                            verify=True,
                        )
                        if not config.always_listen:
                            take_screenshot(config)
                        continue
                except StoppedError:
                    raise
                except Exception as verify_exc:  # noqa: BLE001
                    if fail_soft:
                        log(f"skip {action.type}: {verify_exc}")
                        _emit_action_error(action)
                        outcome = _mark_failed(
                            results, f"skip {action.type}", current=outcome
                        )
                        if not config.always_listen:
                            take_screenshot(config)
                        continue
                    raise
            results.append(result)
            if not config.always_listen:
                take_screenshot(config)
            time.sleep(0.0 if config.always_listen else config.action_pause)
        try:
            from aspin.phone_remote import remote_state

            detail = "; ".join(results[-4:]) if results else outcome
            remote_state().set_last_result(f"{outcome}: {detail}")
            emit(
                "log",
                text=f"plan {outcome}: {detail}",
            )
        except Exception:  # noqa: BLE001
            pass
        return PlanRunResult(results=results, outcome=outcome)
    finally:
        executor._quiet_errors = previous_quiet
