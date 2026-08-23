from __future__ import annotations

import os
import time
import webbrowser
from urllib.parse import quote_plus

from aspin.apps import (
    app_has_window,
    find_app_window,
    focus_app_window,
    foreground_matches_app,
    get_spec,
    launch_app,
    open_wait_for,
)
from aspin.bus import emit, log
from aspin.config import Config
from aspin.dbg import agent_log
from aspin.hotkeys import is_stopped
from aspin.overlay import show_ask, show_caption
from aspin.perceive import find_matching_list_items, find_ui_rect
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
    Scroll,
    SearchWeb,
    SpawnWindow,
    TileWindows,
    TypeText,
    Wait,
)
from aspin.win32util import (
    close_window_hwnd,
    cursor_pos,
    find_hwnd_by_title,
    force_foreground,
    monitor_work_area_at,
    prepare_window_for_move,
    press_virtual_key,
    screen_size,
    set_cursor_pos,
    set_window_pos,
    set_window_rect,
    window_rect,
)

_last_focus_ok = False
_last_app: str | None = None
_quiet_errors = False
_LAST_MOVE: tuple[int, int, int, int, int] | None = None
_VK_VOLUME = {"volumemute": 0xAD, "volumeup": 0xAF, "volumedown": 0xAE}


class StoppedError(RuntimeError):
    pass


def _ensure_app_focused(app: str | None, config: Config) -> bool:
    """Focus target app and confirm foreground before type/click."""
    global _last_focus_ok, _last_app
    if not app:
        return bool(_last_focus_ok)
    wait = open_wait_for(app, config.open_wait)
    focused = focus_app_window(app, timeout=max(wait, 1.2))
    if not focused:
        time.sleep(0.15)
        focused = focus_app_window(app, timeout=0.9)
    if focused and not foreground_matches_app(app):
        time.sleep(0.12)
        focused = focus_app_window(app, timeout=0.8) and foreground_matches_app(app)
    _last_focus_ok = bool(focused and foreground_matches_app(app))
    if _last_focus_ok:
        _last_app = app
    return _last_focus_ok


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



def _paste_text(text: str, press_enter: bool) -> None:
    import pyautogui

    try:
        import pyperclip

        previous = pyperclip.paste()
        pyperclip.copy(text)
        time.sleep(0.05)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.05)
        try:
            pyperclip.copy(previous)
        except Exception as exc:
            log(f"clipboard restore skipped: {exc}")
    except Exception as exc:
        log(f"paste fallback to write: {exc}")
        pyautogui.write(text, interval=0.03)
    if press_enter:
        pyautogui.press("enter")


def _type_with_sounds(text: str, press_enter: bool, config: Config) -> None:
    import pyautogui
    from aspin.keysound import play_key_click

    interval = min(max(float(config.type_interval), 0.035 if config.key_sounds else 0.02), 0.12)
    previous_pause = getattr(pyautogui, "PAUSE", 0)
    pyautogui.PAUSE = 0
    t0 = time.perf_counter()
    try:
        from aspin.tts import stop_speech

        stop_speech()
    except Exception as exc:
        log(f"stop_speech before type skipped: {exc}")
    try:
        agent_log(
            "D",
            "aspin/executor.py:_type_with_sounds",
            "type start",
            {
                "chars": len(text),
                "key_sounds": bool(config.key_sounds),
                "interval": interval,
                "press_enter": press_enter,
                "focus": bool(_last_focus_ok),
            },
        )
        for char in text:
            _check_stop()
            if config.key_sounds:
                play_key_click("enter" if char in "\n\r " else "key")
            if char in "\n\r":
                pyautogui.press("enter")
            elif char == "\t":
                pyautogui.press("tab")
            else:
                pyautogui.write(char, interval=0)
            time.sleep(interval)
        if press_enter:
            if config.key_sounds:
                play_key_click("enter")
            pyautogui.press("enter")
        agent_log(
            "A",
            "aspin/executor.py:_type_with_sounds",
            "type done",
            {"chars": len(text), "elapsed_ms": int((time.perf_counter() - t0) * 1000), "fallback": False},
        )
    except Exception as exc:
        log(f"type fallback paste: {exc}")
        agent_log(
            "C",
            "aspin/executor.py:_type_with_sounds",
            "type fallback paste",
            {"error": str(exc), "elapsed_ms": int((time.perf_counter() - t0) * 1000)},
        )
        _paste_text(text, press_enter)
    finally:
        pyautogui.PAUSE = previous_pause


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
    import pyautogui

    webbrowser.open("https://www.google.com")
    _wait_for_titles(["Google", "Chrome", "Edge", "Firefox"], max(config.open_wait, 1.2) + 1.5)
    focused = _focus_browser(timeout=2.8)
    duration = _mouse_duration(config)
    browser_titles = ["Google", "Chrome", "Edge", "Firefox"]
    if not focused:
        for name in ("Address and search bar", "Omnibox", "Search", "q"):
            try:
                _click_named(name, duration, window_titles=browser_titles)
                focused = True
                break
            except Exception:
                continue
    if focused:
        time.sleep(0.25)
        _click_window_center("browser", duration)
        time.sleep(0.12)
        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.22)
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.08)
        _last_focus_ok = True
        _paste_text(query, press_enter=True)
        return f"typed google {query}"
    url = "https://www.google.com/search?q=" + quote_plus(query)
    webbrowser.open(url)
    _last_focus_ok = _focus_browser(timeout=1.5)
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


def _play_spotify(config: Config, query: str) -> str:
    global _last_focus_ok
    import pyautogui

    emit("will_do", text=f"Playing {query} on Spotify.", sticky=True)
    uri = "spotify:search:" + quote_plus(query)
    try:
        os.startfile(uri)  # type: ignore[attr-defined]
    except OSError:
        if get_spec("spotify") is None:
            message = "Hindi ko mabuksan ang Spotify. Is it installed?"
            log(message)
            emit("error", text=message)
            if not _quiet_errors:
                speak(config, message)
            return "spotify missing"
        launch_app("spotify")
        time.sleep(0.6)
        try:
            os.startfile(uri)  # type: ignore[attr-defined]
        except OSError:
            pass

    visible = False
    for _ in range(16):
        _check_stop()
        visible = focus_app_window("spotify", timeout=0.35)
        if visible:
            break
        time.sleep(0.2)
    if not visible:
        message = "Hindi ko mabuksan ang Spotify. Is it installed?"
        log(message)
        emit("error", text=message)
        if not _quiet_errors:
            speak(config, message)
        _last_focus_ok = False
        return "spotify not found"

    duration = _mouse_duration(config)
    titles = ["Spotify"]
    tracks: list[tuple[str, tuple[int, int, int, int]]] = []
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        _check_stop()
        tracks = find_matching_list_items(query, titles)
        if tracks:
            break
        time.sleep(0.25)

    clicked_row = False
    if tracks:
        name, rect = tracks[0]
        left, top, right, bottom = rect
        _click_xy((left + right) // 2, (top + bottom) // 2, duration, double=True)
        clicked_row = True
        time.sleep(0.4)
    else:
        message = f"Hindi ko nahanap ang '{query}' sa Spotify."
        log(message)
        emit("error", text=message)
        return f"spotify miss {query}"

    pause = find_ui_rect("Pause", window_titles=titles)
    if pause is None:
        pyautogui.press("space")
        time.sleep(0.2)
        pause = find_ui_rect("Pause", window_titles=titles)

    _last_focus_ok = True
    if pause is None and not clicked_row:
        message = f"Hindi ko nahanap ang '{query}' sa Spotify."
        log(message)
        emit("error", text=message)
        return f"spotify miss {query}"
    emit("will_do", text=f"Playing {query} on Spotify.", sticky=True)
    return f"spotify {query}"


def execute_action(config: Config, action: Action) -> str:
    global _last_focus_ok
    _check_stop()
    if isinstance(action, Wait):
        time.sleep(max(action.seconds, 0))
        return f"waited {action.seconds}s"
    if isinstance(action, OpenApp):
        if get_spec(action.app) is None:
            log(f"Unknown app '{action.app}' — skipping.")
            return f"skipped unknown {action.app}"
        from aspin.perceive import app_visible

        wait = open_wait_for(action.app, config.open_wait)
        if app_visible(action.app):
            focused = _ensure_app_focused(action.app, config)
            return f"focused {action.app} (already open)"
        launched = launch_app(action.app)
        time.sleep(wait)
        _check_stop()
        focused = _ensure_app_focused(action.app, config)
        if focused:
            _click_window_center(action.app, min(_mouse_duration(config), 0.18))
        else:
            log(f"Hindi ma-focus ang {action.app}.")
            emit("error", text=f"Hindi ma-focus ang {action.app}.")
        return f"opened {launched} (focused={focused})"
    if isinstance(action, TypeText):
        target = _last_app
        if target:
            if not _ensure_app_focused(target, config):
                raise RuntimeError(
                    f"Hindi ko ma-confirm ang {target} sa harap — hindi magta-type para hindi magkamali."
                )
        elif not _last_focus_ok:
            raise RuntimeError("Walang focused window — hindi magta-type para hindi magkamali.")
        _type_with_sounds(action.text, action.press_enter, config)
        return f"typed {len(action.text)} chars"
    if isinstance(action, PressKeys):
        import pyautogui

        if not action.keys:
            return "pressed nothing"
        if len(action.keys) == 1:
            vk = _VK_VOLUME.get(action.keys[0].lower())
            if vk is not None:
                press_virtual_key(vk)
                return f"pressed {action.keys[0]}"
        pyautogui.hotkey(*action.keys) if len(action.keys) > 1 else pyautogui.press(action.keys[0])
        return f"pressed {'+'.join(action.keys)}"
    if isinstance(action, Scroll):
        import pyautogui

        amount = action.amount if action.direction == "up" else -action.amount
        pyautogui.scroll(amount)
        return f"scroll {action.direction}"
    if isinstance(action, FocusApp):
        ok = _ensure_app_focused(action.app, config)
        return f"focus {action.app} ({ok})"
    if isinstance(action, CloseWindow):
        window = find_app_window(action.app)
        if window is None:
            return f"no window for {action.app}"
        close_window_hwnd(window.hwnd)
        return f"closed {action.app}"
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
        hwnd = find_hwnd_by_title([action.title])
        ok = bool(hwnd and force_foreground(hwnd))
        _last_focus_ok = ok
        return f"focus {action.title} ({ok})"
    if isinstance(action, SpawnWindow):
        if get_spec(action.app) is None:
            log(f"Unknown app '{action.app}' — skipping spawn.")
            return f"skipped unknown {action.app}"
        launched = launch_app(action.app)
        time.sleep(open_wait_for(action.app, config.open_wait))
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
        return _play_spotify(config, action.query)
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
