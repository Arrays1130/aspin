"""Open/focus app actions extracted from executor."""

from __future__ import annotations

import os
import time

from aspin.apps import app_process_running, launch_app, resolve_spoken_app
from aspin.bus import emit_bilingual_error, log
from aspin.config import Config, runtime_policy
from aspin.exec_focus import ensure_app_focused
from aspin.hotkeys import is_stopped
from aspin.perceive import app_visible
from aspin.session import get_session


class StoppedError(RuntimeError):
    pass


def _check_stop() -> None:
    if is_stopped():
        raise StoppedError("Panic stop")


def _command_hint(app: str) -> str:
    return app or ""


def _open_fail(app: str, *, detail: str = "") -> str:
    hint_en = "Say CAST open Notepad, or check the Start Menu name."
    hint_tl = "Sabihin: CAST buksan ang Notepad, o check ang pangalan sa Start Menu."
    if detail:
        hint_en = f"{detail} {hint_en}"
        hint_tl = f"{detail} {hint_tl}"
    emit_bilingual_error(
        f"Couldn't open {app}. Check the app name or install it.",
        f"Hindi ko mabuksan ang {app}. Check ang pangalan o i-install muna.",
        command=app,
        code="open_fail",
        hint_en=hint_en,
        hint_tl=hint_tl,
    )
    return f"skipped unknown {app}"


def _focus_fail(app: str) -> str:
    emit_bilingual_error(
        f"Couldn't focus {app}. Click the window, then retry.",
        f"Hindi ko ma-focus ang {app}. I-click ang window, tapos ulitin.",
        command=app,
        code="focus_fail",
        hint_en="Bring the app to the front, then speak again.",
        hint_tl="I-front ang app, tapos sabihin ulit ang utos.",
    )
    return f"focus-fail {app}"


def _open_is_ready(app: str) -> bool:
    return app_visible(app) or app_process_running(app)


def _poll_open_ready(app: str, seconds: float = 0.4) -> bool:
    deadline = time.monotonic() + max(seconds, 0.0)
    while True:
        if _open_is_ready(app):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def _retry_spotify_uri() -> None:
    try:
        os.startfile("spotify:")  # type: ignore[attr-defined]
    except OSError:
        pass


def execute_open_app(
    config: Config,
    app: str,
    *,
    click_center,
    mouse_duration: float,
    foreground_matches,
) -> str:
    """Launch or focus an app. Resolves Start Menu names before launch."""
    target = resolve_spoken_app(app)
    if app_visible(target):
        focused = ensure_app_focused(target, config)
        if focused:
            get_session().remember_app(target)
            return f"focused {target} (already open)"
        # Running but not in front — relaunch/URI often raises the window.
        try:
            launched = launch_app(target)
        except (ValueError, FileNotFoundError, OSError):
            return _focus_fail(target)
        focused = ensure_app_focused(launched, config)
        if focused:
            get_session().remember_app(launched)
            return f"focused {launched} (already open)"
        get_session().remember_app(launched)
        log(f"Naka-open na ang {launched} — hindi na-front.")
        return f"focused {launched} (already open, unfocused)"
    try:
        launched = launch_app(target)
    except (ValueError, FileNotFoundError, OSError) as exc:
        log(f"launch_app failed for '{target}': {exc}")
        return _open_fail(target, detail=str(exc).strip()[:120])
    _check_stop()
    is_spotify = launched == "spotify" or target == "spotify"
    if is_spotify:
        if not _poll_open_ready(launched, 0.4):
            _retry_spotify_uri()
            _poll_open_ready(launched, 0.8)
        if app_process_running(launched) and not app_visible(launched):
            get_session().remember_app(launched)
            log(f"Binuksan ang {launched} (tray / walang window) — open pa rin.")
            return f"opened {launched} (focused=False)"
        if not _open_is_ready(launched):
            return _open_fail(launched, detail="Walang window o process.")
    focused = ensure_app_focused(launched, config)
    get_session().remember_app(launched)
    if focused:
        policy = runtime_policy(config)
        if not policy.action_fast or not foreground_matches(launched):
            click_center(launched, mouse_duration)
            if not foreground_matches(launched):
                focused = ensure_app_focused(launched, config)
        return f"opened {launched} (focused={bool(focused)})"
    log(f"Binuksan ang {launched} — hindi na-front; naka-open pa rin.")
    return f"opened {launched} (focused=False)"
