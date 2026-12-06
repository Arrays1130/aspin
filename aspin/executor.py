from __future__ import annotations

import os
import re
import time
import webbrowser
from urllib.parse import quote_plus

from aspin.apps import (
    app_has_window,
    app_process_running,
    close_app_window,
    find_app_window,
    focus_app_window,
    foreground_matches_app,
    get_any_spec,
    get_spec,
    launch_app,
    open_wait_for,
)
from aspin.bus import emit, emit_bilingual_error, emit_error, emit_will_do, log
from aspin.config import Config
from aspin.dbg import agent_log
from aspin.exec_input import (
    execute_press_keys,
    execute_scroll,
    execute_type_text,
    paste_text as _paste_text,
    type_with_sounds as _type_with_sounds,
)
from aspin.exec_quit import execute_quit_app
from aspin.hotkeys import is_stopped
from aspin.overlay import show_ask, show_caption
from aspin.perceive import ambiguous_track_names, clear_uia_cache, find_matching_list_items, find_ui_rect
from aspin.session import get_session
from aspin.tts import speak
from aspin.types import (
    Action,
    AskPopup,
    Caption,
    ClickAt,
    ClickUi,
    CloseWindow,
    FocusApp,
    FocusWindow,
    MoveWindow,
    OpenApp,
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
from aspin.win32util import (
    WindowInfo,
    WindowMatchSpec,
    close_window_hwnd,
    cursor_pos,
    find_hwnd_by_title,
    force_foreground,
    get_foreground_hwnd,
    get_window_title,
    match_windows,
    monitor_work_area_at,
    prepare_window_for_move,
    press_virtual_key,
    screen_size,
    set_cursor_pos,
    set_window_pos,
    set_window_rect,
    window_rect,
)

from aspin.exec_apps import execute_open_app
from aspin.exec_focus import _last_app, _last_focus_ok, ensure_app_focused as _ensure_app_focused
from aspin.exec_spotify import (
    execute_play_spotify,
    spotify_focus as _spotify_focus,
    spotify_library_search as _spotify_library_search,
    spotify_uri_search as _spotify_uri_search,
)
_quiet_errors = False
_LAST_MOVE: tuple[int, int, int, int, int] | None = None



class StoppedError(RuntimeError):
    pass


def _check_stop() -> None:
    if is_stopped():
        raise StoppedError("Panic stop")


def _configure_mouse(config: Config) -> None:
    import pyautogui

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = config.action_pause


def configure_mouse(config: Config) -> None:
    _configure_mouse(config)


def _mouse_duration(config: Config) -> float:
    duration = float(config.mouse_duration)
    if config.presentation_mode:
        return min(max(duration, 0.08), 0.22)
    return min(max(duration, 0.25), 0.4)


def _human_move(x: int, y: int, duration: float) -> None:
    import pyautogui

    pyautogui.moveTo(x, y, duration=min(max(duration, 0.05), 0.4), tween=pyautogui.easeOutQuad)


def _cursor_travel(x: int, y: int, duration: float) -> None:
    import pyautogui

    pyautogui.moveTo(
        int(x),
        int(y),
        duration=min(max(duration, 0.35), 1.2),
        tween=pyautogui.easeInOutQuad,
    )


def _hwnd_rect(hwnd: int | None) -> tuple[int, int, int, int] | None:
    if not hwnd:
        return None
    return window_rect(int(hwnd))


def _require_app_window(app: str | None):
    name = (app or "").strip()
    if not name:
        raise RuntimeError("no window to move")
    window = find_app_window(name)
    if window is None:
        raise RuntimeError(f"no window for {name}")
    return window


def _maximize_app(app: str | None) -> str:
    window = _require_app_window(app)
    force_foreground(window.hwnd)
    window.maximize()
    return f"maximized {window.title[:40]}"


def _minimize_app(app: str | None) -> str:
    window = _require_app_window(app)
    window.minimize()
    return f"minimized {window.title[:40]}"


def _snap_app(app: str | None, side: str) -> str:
    import pyautogui

    window = _require_app_window(app)
    force_foreground(window.hwnd)
    time.sleep(0.08)
    if side == "left":
        pyautogui.hotkey("win", "left")
    else:
        pyautogui.hotkey("win", "right")
    return f"snapped {window.title[:40]} {side}"


def _undo_last_move() -> str:
    global _LAST_MOVE
    if _LAST_MOVE is None:
        return "nothing to undo"
    hwnd, left, top, width, height = _LAST_MOVE
    prepare_window_for_move(hwnd)
    set_window_rect(hwnd, left, top, width, height)
    return f"restored window to {left},{top}"


def _drag_window_with_cursor(
    window,
    hwnd: int | None,
    grab_x: int,
    grab_y: int,
    dest_x: int,
    dest_y: int,
    *,
    work_area: tuple[int, int, int, int],
    steps: int = 8,
) -> None:
    start_left = int(getattr(window, "left", 0) or 0)
    start_top = int(getattr(window, "top", 0) or 0)
    win_w = max(int(getattr(window, "width", 80) or 80), 80)
    win_h = max(int(getattr(window, "height", 80) or 80), 80)
    work_left, work_top, work_right, work_bottom = work_area
    work_w = max(work_right - work_left, 80)
    work_h = max(work_bottom - work_top, 80)
    offset_x = grab_x - start_left
    offset_y = grab_y - start_top
    final_left = min(max(dest_x - offset_x, work_left), max(work_right - win_w, work_left))
    final_top = min(max(dest_y - offset_y, work_top), max(work_bottom - win_h - 48, work_top))

    _cursor_travel(grab_x, grab_y, 0.15)
    time.sleep(0.03)

    first_moved = None
    used_move_to = 0
    step_count = max(int(steps), 4)
    for index in range(1, step_count + 1):
        _check_stop()
        t = index / step_count
        eased = t * t * (3.0 - 2.0 * t)
        cx = int(grab_x + (dest_x - grab_x) * eased)
        cy = int(grab_y + (dest_y - grab_y) * eased)
        left = int(start_left + (final_left - start_left) * eased)
        top = int(start_top + (final_top - start_top) * eased)
        set_cursor_pos(cx, cy)
        moved = False
        if hwnd:
            moved = set_window_pos(int(hwnd), left, top)
        if not moved:
            window.moveTo(left, top)
            used_move_to += 1
        if first_moved is None:
            first_moved = bool(moved)
        time.sleep(0.015)

    if hwnd:
        set_window_pos(int(hwnd), final_left, final_top)
    else:
        window.moveTo(final_left, final_top)
    set_cursor_pos(dest_x, dest_y)
    # #region agent log
    agent_log(
        "B",
        "aspin/executor.py:_drag_window_with_cursor",
        "drag finished",
        {
            "hwnd": int(hwnd) if hwnd else None,
            "first_setwindowpos": first_moved,
            "moveTo_count": used_move_to,
            "intended": [final_left, final_top],
            "rect": _hwnd_rect(int(hwnd) if hwnd else None),
            "start": [start_left, start_top],
        },
    )
    # #endregion


def _click_window_center(app: str, duration: float) -> None:
    if not focus_app_window(app, timeout=1.5):
        return
    window = find_app_window(app)
    if window is None:
        return
    cx = window.left + max(window.width // 2, 40)
    cy = window.top + max(window.height // 2, 40)
    _human_move(cx, cy, duration)
    import pyautogui

    pyautogui.click()


def _pick_named_window(app: str):
    return find_app_window(app)


def _move_to_cursor(app: str | None, *, drag_steps: int = 8) -> str:
    global _LAST_MOVE
    if not (app or "").strip():
        return "no window to move"
    window = find_app_window(app)
    if window is None and get_spec(app) is not None and not app_has_window(app):
        try:
            launch_app(app)
        except Exception as exc:  # noqa: BLE001
            log(f"open before move skipped: {exc}")
        else:
            time.sleep(1.2)
            focus_app_window(app, timeout=4.0)
            window = find_app_window(app)
    if window is None:
        return f"no window for {app}"
    if window.isMinimized:
        window.restore()
    prepare_window_for_move(window.hwnd)
    window.refresh()
    dest_x, dest_y = cursor_pos()
    work_area = monitor_work_area_at(dest_x, dest_y)
    work_left, work_top, work_right, work_bottom = work_area
    win_w = max(int(window.width), 80)
    win_h = max(int(window.height), 80)
    grab_x = int(window.left) + min(140, max(56, win_w // 5))
    grab_y = int(window.top) + 16
    dest_x = min(max(dest_x, work_left + 8), max(work_right - 8, work_left + 8))
    dest_y = min(max(dest_y, work_top + 8), max(work_bottom - 56, work_top + 8))
    hwnd = window.hwnd
    _LAST_MOVE = (hwnd, int(window.left), int(window.top), win_w, win_h)
    # #region agent log
    agent_log(
        "A",
        "aspin/executor.py:_move_to_cursor",
        "move start",
        {
            "app": app,
            "title": getattr(window, "title", None),
            "hwnd": int(hwnd) if hwnd else None,
            "start": [int(window.left), int(window.top), win_w, win_h],
            "dest": [dest_x, dest_y],
            "rect": _hwnd_rect(int(hwnd) if hwnd else None),
        },
    )
    # #endregion
    if hwnd:
        force_foreground(int(hwnd))
        time.sleep(0.12)
    try:
        _drag_window_with_cursor(
            window,
            hwnd,
            grab_x,
            grab_y,
            dest_x,
            dest_y,
            work_area=work_area,
            steps=drag_steps,
        )
    except StoppedError:
        raise
    except Exception as exc:  # noqa: BLE001
        # #region agent log
        agent_log("E", "aspin/executor.py:_move_to_cursor", "drag exception", {"error": str(exc)})
        # #endregion
        log(f"cursor drag fallback: {exc}")
        left = min(max(dest_x - 28, work_left), max(work_right - win_w, work_left))
        top = min(max(dest_y - 16, work_top), max(work_bottom - win_h - 48, work_top))
        _slide_window(window, left, top)
    # #region agent log
    agent_log(
        "B",
        "aspin/executor.py:_move_to_cursor",
        "move end",
        {
            "hwnd": int(hwnd) if hwnd else None,
            "rect": _hwnd_rect(int(hwnd) if hwnd else None),
            "py_pos": [int(getattr(window, "left", -1) or -1), int(getattr(window, "top", -1) or -1)],
        },
    )
    # #endregion
    return f"moved {window.title[:40]} to {dest_x},{dest_y}"


def _slide_window(window, left: int, top: int, steps: int = 12) -> None:
    start_x = int(getattr(window, "left", left) or left)
    start_y = int(getattr(window, "top", top) or top)
    for index in range(1, max(steps, 4) + 1):
        x = int(start_x + (left - start_x) * index / steps)
        y = int(start_y + (top - start_y) * index / steps)
        window.moveTo(x, y)
        time.sleep(0.03)


def _bring_closer() -> str:
    try:
        import pygetwindow as gw
    except ImportError:
        return "no pygetwindow"
    width, height = screen_size()
    usable = max(height - 80, 400)
    windows = [
        window
        for window in gw.getAllWindows()
        if window.visible and window.title and window.width > 180 and window.height > 180
    ]
    if len(windows) < 2:
        return _tile_side_by_side()
    left, right = windows[0], windows[1]
    gap = 48
    half = (width - gap) // 2
    left.restore()
    right.restore()
    left.moveTo(max(width // 10, 40), 40)
    left.resizeTo(half, usable)
    right.moveTo(left.left + half - 80, 64)
    right.resizeTo(half, usable)
    return "brought windows closer"


def _find_ui_rect_retry(
    name: str,
    attempts: int = 3,
    delay: float = 0.4,
    window_titles: list[str] | None = None,
) -> tuple[int, int, int, int] | None:
    for _ in range(max(attempts, 1)):
        rect = find_ui_rect(name, window_titles=window_titles)
        if rect is not None:
            return rect
        time.sleep(delay)
    return None


def click_ui(name: str, duration: float, window_titles: list[str] | None = None) -> str:
    hwnd = find_hwnd_by_title([name, *(window_titles or [])])
    if hwnd:
        force_foreground(hwnd)
        time.sleep(0.12)
    return _click_named(name, duration, window_titles=window_titles)


def _click_named(
    name: str, duration: float, window_titles: list[str] | None = None
) -> str:
    import pyautogui

    rect = _find_ui_rect_retry(name, window_titles=window_titles)
    if rect is None:
        # Fresh UIA pass once — stale cache often misses after window focus.
        clear_uia_cache()
        time.sleep(0.12)
        rect = _find_ui_rect_retry(name, attempts=2, delay=0.25, window_titles=window_titles)
    if rect is None:
        try:
            import pygetwindow as gw

            lowered = name.lower().strip()
            if len(lowered) < 4:
                raise RuntimeError(f"Hindi ko nahanap ang '{name}'")
            for window in gw.getAllWindows():
                title = window.title or ""
                title_l = title.lower()
                if not window.visible or window.width <= 80:
                    continue
                if title_l == lowered or title_l.startswith(lowered) or lowered == title_l.split(" - ")[0]:
                    cx = window.left + max(window.width // 2, 20)
                    cy = window.top + max(window.height // 2, 20)
                    _human_move(cx, cy, duration)
                    pyautogui.click()
                    return f"clicked window {title[:40]} at {cx},{cy}"
        except Exception as exc:
            log(f"click_ui window fallback failed for '{name}': {exc}")
        hwnd = find_hwnd_by_title([name])
        if hwnd:
            force_foreground(hwnd)
            return f"focused window {name}"
        raise RuntimeError(f"Hindi ko nahanap ang '{name}'")
    left, top, right, bottom = rect
    cx = (left + right) // 2
    cy = (top + bottom) // 2
    _human_move(cx, cy, duration)
    pyautogui.click()
    return f"clicked {name} at {cx},{cy}"


def _show_popup(action: AskPopup) -> None:
    show_ask(action.title, action.message)


def _tile_side_by_side() -> str:
    try:
        import pygetwindow as gw
    except ImportError:
        return "no pygetwindow"
    width, height = screen_size()
    usable = max(height - 48, 400)
    half = max(width // 2, 400)
    windows = [
        window
        for window in gw.getAllWindows()
        if window.visible and window.title and window.width > 180 and window.height > 180
    ]
    windows = windows[:4]
    if len(windows) < 2:
        return f"only {len(windows)} window(s)"
    left, right = windows[0], windows[1]
    left.restore()
    right.restore()
    left.moveTo(0, 0)
    left.resizeTo(half, usable)
    right.moveTo(half, 0)
    right.resizeTo(width - half, usable)
    return f"tiled {left.title[:24]} | {right.title[:24]}"


def _wait_for_titles(titles: list[str], timeout: float) -> bool:
    deadline = time.time() + max(timeout, 0.4)
    while time.time() < deadline:
        _check_stop()
        if find_hwnd_by_title(titles):
            return True
        time.sleep(0.2)
    return find_hwnd_by_title(titles) is not None


def _focus_browser(timeout: float = 3.0) -> bool:
    slice_timeout = max(timeout / 3.0, 0.6)
    for app in ("chrome", "edge", "browser"):
        if focus_app_window(app, timeout=slice_timeout):
            return True
    hwnd = find_hwnd_by_title(["Google", "Chrome", "Edge", "Firefox", "YouTube"])
    return bool(hwnd and force_foreground(hwnd))


def _search_youtube(config: Config, query: str) -> str:
    global _last_focus_ok
    url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    webbrowser.open(url)
    _wait_for_titles(["YouTube", "Google", "Chrome", "Edge", "Firefox"], max(config.open_wait, 1.2) + 1.5)
    _last_focus_ok = _focus_browser(timeout=2.5)
    if _last_focus_ok:
        time.sleep(0.2)
        _click_window_center("browser", _mouse_duration(config))
    return f"youtube {query}"


def _search_google(config: Config, query: str) -> str:
    global _last_focus_ok
    url = "https://www.google.com/search?q=" + quote_plus(query)
    webbrowser.open(url)
    _wait_for_titles(["Google", "Chrome", "Edge", "Firefox"], max(config.open_wait, 1.0) + 1.2)
    _last_focus_ok = _focus_browser(timeout=2.0)
    if _last_focus_ok:
        time.sleep(0.12)
        _click_window_center("browser", _mouse_duration(config))
    return f"searched {query}"


def _search_web(config: Config, query: str) -> str:
    stripped = query.strip()
    if stripped.lower().startswith("yt:"):
        return _search_youtube(config, stripped[3:].strip())
    return _search_google(config, stripped)


def _click_xy(x: int, y: int, duration: float, *, double: bool = False) -> None:
    import pyautogui

    _human_move(int(x), int(y), duration)
    if double:
        pyautogui.doubleClick()
    else:
        pyautogui.click()


def execute_action(config: Config, action: Action) -> str:
    global _last_focus_ok
    _check_stop()
    if isinstance(action, Wait):
        remaining = max(action.seconds, 0)
        while remaining > 0:
            _check_stop()
            chunk = min(remaining, 0.25)
            time.sleep(chunk)
            remaining -= chunk
        return f"waited {action.seconds}s"
    if isinstance(action, OpenApp):
        return execute_open_app(
            config,
            action.app,
            click_center=lambda app, dur: _click_window_center(app, dur),
            mouse_duration=min(_mouse_duration(config), 0.18),
            foreground_matches=foreground_matches_app,
        )
    if isinstance(action, TypeText):
        return execute_type_text(config, action)
    if isinstance(action, PressKeys):
        return execute_press_keys(config, action)
    if isinstance(action, Scroll):
        return execute_scroll(action)
    if isinstance(action, QuitApp):
        return execute_quit_app(config, action)
    if isinstance(action, FocusApp):
        ok = _ensure_app_focused(action.app, config)
        if ok:
            get_session().remember_app(action.app, focused=True)
        else:
            emit_bilingual_error(
                f"Couldn't focus {action.app}. Is the window open?",
                f"Hindi ko ma-focus ang {action.app}. Naka-open ba?",
                command=action.app,
                code="focus_fail",
                hint_en="Click the window, then retry.",
                hint_tl="I-click ang window, tapos ulitin.",
            )
        return f"focus {action.app} ({ok})"
    if isinstance(action, CloseWindow):
        allow_foreground = not action.app and (not action.title or action.title == "")
        ok, message, closed_app = close_app_window(
            action.app or None,
            title=action.title or None,
            allow_foreground=allow_foreground,
        )
        if not ok:
            log(message)
            label = action.app or action.title or "window"
            emit_bilingual_error(
                f"Couldn't close {label}. It may be in the tray or already closed.",
                f"Hindi ma-close ang {label}. Baka naka-tray lang o naka-close na.",
                command=label,
                code="close_fail",
                hint_en="Say CAST close [app name], or close manually.",
                hint_tl="Sabihin: CAST isara ang [app], o i-close manually.",
            )
            return message
        if closed_app:
            get_session().remember_closed_app(closed_app)
        app_key = (closed_app or action.app or "").strip().lower()
        if app_key == "spotify" and app_process_running("spotify"):
            emit_will_do(
                "Window closed — Spotify may still be in the tray. Say quit Spotify to exit completely.",
                "Window closed — naka-tray pa ang Spotify. Sabihin 'quit Spotify' para tuluyang isara.",
                sticky=True,
            )
        return message
    if isinstance(action, ClickAt):
        x, y = cursor_pos() if action.at_cursor else (action.x, action.y)
        _human_move(x, y, _mouse_duration(config))
        import pyautogui

        pyautogui.click()
        return f"clicked {x},{y}"
    if isinstance(action, AskPopup):
        _show_popup(action)
        return "showed popup"
    if isinstance(action, Caption):
        show_caption(action.text, action.duration)
        return f"caption {action.text}"
    if isinstance(action, ClickUi):
        titles = None
        if _last_app:
            spec = get_spec(_last_app)
            titles = list(spec.titles) if spec else [_last_app]
            if not _ensure_app_focused(_last_app, config):
                raise RuntimeError(
                    f"Hindi ko ma-confirm ang {_last_app} bago mag-click — skipped."
                )
        return click_ui(action.name, _mouse_duration(config), window_titles=titles)
    if isinstance(action, FocusWindow):
        matches = match_windows(WindowMatchSpec(title_fragments=(action.title,)))
        if not matches:
            hwnd = find_hwnd_by_title([action.title])
            ok = bool(hwnd and force_foreground(hwnd))
            _last_focus_ok = ok
            return f"focus {action.title} ({ok})"
        fg = get_foreground_hwnd()
        if len(matches) > 1:
            for window in matches:
                if fg and int(window.hwnd) == int(fg):
                    ok = force_foreground(window.hwnd)
                    _last_focus_ok = bool(ok)
                    return f"focus {window.title} (foreground)"
            labels = [((w.title or action.title)[:48]) for w in matches[:3]]
            message = f"Which window: {' or '.join(labels)}?"
            _show_popup(AskPopup(title="CAST", message=message))
            _last_focus_ok = False
            return f"ambiguous focus {len(matches)}"
        ok = force_foreground(matches[0].hwnd)
        _last_focus_ok = bool(ok)
        return f"focus {matches[0].title} ({ok})"
    if isinstance(action, SpawnWindow):
        try:
            launched = launch_app(action.app)
        except (ValueError, FileNotFoundError, OSError) as exc:
            log(f"Unknown app '{action.app}' — skipping spawn: {exc}")
            emit_bilingual_error(
                f"Couldn't open {action.app}. Check the app name or install it.",
                f"Hindi ko mabuksan ang {action.app}. Check ang pangalan o i-install muna.",
                command=action.app,
                code="open_fail",
                hint_en="Say CAST open Notepad, or check the Start Menu name.",
                hint_tl="Sabihin: CAST buksan ang Notepad, o check ang pangalan sa Start Menu.",
            )
            return f"skipped unknown {action.app}"
        _last_focus_ok = _ensure_app_focused(action.app, config)
        return f"spawned {launched}"
    if isinstance(action, MoveWindow):
        if action.where == "cursor":
            return _move_to_cursor(action.app, drag_steps=config.drag_steps)
        if action.where == "restore":
            return _undo_last_move()
        if action.where == "maximize":
            return _maximize_app(action.app)
        if action.where == "minimize":
            return _minimize_app(action.app)
        if action.where == "left":
            if action.app:
                return _snap_app(action.app, "left")
            return _tile_side_by_side()
        if action.where == "right":
            if action.app:
                return _snap_app(action.app, "right")
            return _tile_side_by_side()
        return _bring_closer()
    if isinstance(action, SearchWeb):
        return _search_web(config, action.query)
    if isinstance(action, PlaySpotify):
        return execute_play_spotify(
            config,
            action.query,
            mouse_duration=_mouse_duration(config),
            quiet_errors=_quiet_errors,
        )
    if isinstance(action, TileWindows):
        return _tile_side_by_side()
    raise TypeError(f"Unsupported action: {action}")


def execute_plan(config: Config, actions: list[Action], *, dry_run: bool = False) -> list[str]:
    global _last_focus_ok, _last_app
    if dry_run:
        return [f"dry-run {action.type}" for action in actions]
    configure_mouse(config)
    _last_focus_ok = False
    _last_app = None
    results: list[str] = []
    try:
        import pyautogui
    except ImportError:
        pyautogui = None  # type: ignore[assignment]
    for action in actions:
        _check_stop()
        try:
            results.append(execute_action(config, action))
        except Exception as exc:
            if pyautogui is not None and type(exc).__name__ == "FailSafeException":
                raise StoppedError("Failsafe (mouse to corner)") from exc
            raise
        time.sleep(config.action_pause)
    return results
