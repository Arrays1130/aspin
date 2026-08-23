from __future__ import annotations

import time

from aspin.apps import focus_app_window, get_spec, launch_app, open_wait_for
from aspin.bus import emit, log
from aspin.config import Config
from aspin.dbg import agent_log
from aspin.executor import StoppedError, configure_mouse, execute_action, execute_plan
from aspin.hotkeys import is_stopped
from aspin.overlay import show_ask, show_caption
from aspin.perceive import app_visible, take_screenshot, window_visible
from aspin.speech import speakable_status
from aspin.tts import speak
from aspin.types import Action, AskPopup, Caption, OpenApp, PlaySpotify, SearchWeb, SpawnWindow, TypeText
import aspin.executor as executor


def _verify(action: Action) -> bool:
    if isinstance(action, OpenApp):
        return app_visible(action.app)
    if isinstance(action, SearchWeb):
        return window_visible(["Google", "Chrome", "Edge", "Firefox"])
    if isinstance(action, PlaySpotify):
        return app_visible("spotify")
    if isinstance(action, SpawnWindow):
        spec = get_spec(action.app)
        return window_visible(spec.titles if spec else [action.app])
    return True


def _prepare_type(config: Config, last_app: str | None) -> None:
    if last_app:
        if executor._ensure_app_focused(last_app, config):
            return
    if executor._last_focus_ok:
        return
    if not last_app:
        return
    try:
        launch_app(last_app)
    except Exception as exc:  # noqa: BLE001
        log(f"reopen {last_app} skipped: {exc}")
        return
    time.sleep(open_wait_for(last_app, config.open_wait))
    executor._ensure_app_focused(last_app, config)


def _live_caption(action: Action, *, video_demo: bool, wait: bool) -> None:
    if video_demo:
        return
    if isinstance(action, (Caption, AskPopup)):
        return
    line = speakable_status(action)
    if not line:
        return
    short = line.replace("Sige. ", "").strip()
    if short:
        show_caption(short, 0.5, wait=wait)


def _failure_hint(action: Action) -> str:
    if isinstance(action, OpenApp):
        return "Buksan mo muna ang app o subukan ulit."
    if isinstance(action, TypeText):
        return "I-focus mo muna ang window kung saan magta-type."
    if isinstance(action, ClickUi):
        return "Hindi ko makita ang button — ilapit ang window o ulitin."
    if isinstance(action, ClickAt):
        return "Hindi ma-click — subukan ulit o ibang command."
    if isinstance(action, MoveWindow):
        return "Buksan mo muna ang app bago ilipat ang window."
    if isinstance(action, SearchWeb):
        return "Buksan mo muna ang browser o subukan ulit."
    if isinstance(action, PlaySpotify):
        return "Buksan mo muna ang Spotify o subukan ulit."
    return "Subukan ulit o sabihin ang utos nang mas malinaw."


def run_plan(
    config: Config,
    actions: list[Action],
    *,
    dry_run: bool = False,
    fail_soft: bool = False,
    quiet: bool = False,
    deadline: float | None = None,
) -> list[str]:
    if dry_run:
        return execute_plan(config, actions, dry_run=True)

    configure_mouse(config)
    results: list[str] = []
    last_app: str | None = None
    video_demo = quiet
    previous_quiet = executor._quiet_errors
    executor._quiet_errors = quiet
    if not config.always_listen:
        take_screenshot(config)
    try:
        for action in actions:
            if is_stopped():
                raise StoppedError("Panic stop")
            if deadline is not None and time.monotonic() > deadline:
                log("plan timeout")
                emit("error", text="Timeout — hindi natapos yung last command.")
                results.append("timeout")
                break
            if isinstance(action, Caption):
                show_caption(action.text, action.duration, wait=not config.always_listen)
                results.append(f"caption {action.text}")
                continue
            if isinstance(action, AskPopup):
                if is_stopped():
                    results.append("overlay ask skipped")
                    continue
                try:
                    show_ask(action.title, action.message)
                except Exception as exc:  # noqa: BLE001
                    log(f"ask popup skipped: {exc}")
                if not config.always_listen:
                    speak(config, speakable_status(action) or action.message)
                    time.sleep(0.8)
                results.append("overlay ask")
                continue
            if isinstance(action, OpenApp):
                last_app = action.app
            if isinstance(action, TypeText):
                _prepare_type(config, last_app)
            _live_caption(action, video_demo=video_demo, wait=not config.always_listen)
            try:
                result = execute_action(config, action)
            except StoppedError:
                raise
            except Exception as exc:  # noqa: BLE001
                if type(exc).__name__ == "FailSafeException":
                    raise StoppedError("Failsafe (mouse to corner)") from exc
                log(f"retrying {action.type}: {exc}")
                time.sleep(0.25)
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
                    hint = _failure_hint(action)
                    emit("error", text=f"Hindi natuloy: {action.type}. {hint}")
                    # #region agent log
                    agent_log(
                        "E",
                        "aspin/loop.py:run_plan",
                        "skipped action",
                        {"type": action.type, "error": str(retry_exc)},
                    )
                    # #endregion
                    results.append(f"skip {action.type}")
                    if not config.always_listen:
                        take_screenshot(config)
                    continue
            if isinstance(action, (OpenApp, SearchWeb, PlaySpotify, SpawnWindow)) and not _verify(action):
                log(f"verify failed for {action.type}, retry")
                time.sleep(0.25)
                try:
                    result = execute_action(config, action) + " (retried)"
                except StoppedError:
                    raise
                except Exception as verify_exc:  # noqa: BLE001
                    if fail_soft:
                        log(f"skip {action.type}: {verify_exc}")
                        hint = _failure_hint(action)
                        emit("error", text=f"Hindi natuloy: {action.type}. {hint}")
                        results.append(f"skip {action.type}")
                        if not config.always_listen:
                            take_screenshot(config)
                        continue
                    raise
            results.append(result)
            if not config.always_listen:
                take_screenshot(config)
            time.sleep(0.0 if config.always_listen else config.action_pause)
        return results
    finally:
        executor._quiet_errors = previous_quiet
