"""App focus helpers — public API for loop and executor."""

from __future__ import annotations

from aspin.apps import focus_app_window, foreground_matches_app, open_wait_for
from aspin.config import Config, runtime_policy

_last_focus_ok = False
_last_app: str | None = None


def last_focus_ok() -> bool:
    return _last_focus_ok


def reset_focus_ok() -> None:
    global _last_focus_ok
    _last_focus_ok = False


def last_focused_app() -> str | None:
    return _last_app


def set_focus_state(*, ok: bool | None = None, app: str | None = None) -> None:
    global _last_focus_ok, _last_app
    if ok is not None:
        _last_focus_ok = ok
    if app is not None:
        _last_app = app


_SLOW_APPS = frozenset({
    "spotify", "chrome", "edge", "firefox", "browser", "word", "excel",
    "outlook", "teams", "vscode", "code", "figma", "notion", "discord",
    "obs", "steam", "blender", "unity", "photoshop", "premiere",
})


def focus_timeout(config: Config, app: str) -> float:
    policy = runtime_policy(config)
    wait = open_wait_for(
        app,
        config.open_wait,
        fast=policy.action_fast,
        policy=policy,
    )
    slow = (app or "").strip().lower() in _SLOW_APPS
    if policy.action_fast:
        return max(wait, 0.85 if slow else 0.35)
    return max(wait, 5.0 if slow else 1.4)


def ensure_app_focused(app: str | None, config: Config) -> bool:
    """Focus target app and confirm foreground before type/click."""
    global _last_focus_ok, _last_app
    policy = runtime_policy(config)
    if not app:
        return bool(_last_focus_ok)
    timeout = focus_timeout(config, app)
    focused = focus_app_window(app, timeout=timeout)
    if focused and foreground_matches_app(app):
        _last_focus_ok = True
        _last_app = app
        return True
    if policy.action_fast:
        import time

        time.sleep(0.04)
        focused = focus_app_window(app, timeout=0.22) and foreground_matches_app(app)
    else:
        import time

        time.sleep(0.15)
        focused = focus_app_window(app, timeout=0.9)
        if focused and not foreground_matches_app(app):
            time.sleep(0.12)
            focused = focus_app_window(app, timeout=0.8) and foreground_matches_app(app)
    _last_focus_ok = bool(focused and foreground_matches_app(app))
    if _last_focus_ok:
        _last_app = app
    return _last_focus_ok


# Public alias for loop / external callers
focus_app = ensure_app_focused
