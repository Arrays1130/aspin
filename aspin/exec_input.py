"""Keyboard input actions extracted from executor."""

from __future__ import annotations

import time

from aspin.apps import foreground_matches_app, open_wait_for
from aspin.bus import log
from aspin.config import Config, runtime_policy
from aspin.dbg import agent_log
from aspin.exec_focus import ensure_app_focused, last_focus_ok, last_focused_app
from aspin.hotkeys import is_stopped
from aspin.messages import focus_fail
from aspin.session import get_session
from aspin.types import PressKeys, Scroll, TypeText


class StoppedError(RuntimeError):
    pass


def _check_stop() -> None:
    if is_stopped():
        raise StoppedError("Panic stop")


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
            "aspin/exec_input.py:_type_with_sounds",
            "type start",
            {
                "chars": len(text),
                "key_sounds": bool(config.key_sounds),
                "interval": interval,
                "press_enter": press_enter,
                "focus": bool(last_focus_ok()),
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
            "aspin/exec_input.py:_type_with_sounds",
            "type done",
            {"chars": len(text), "elapsed_ms": int((time.perf_counter() - t0) * 1000), "fallback": False},
        )
    except Exception as exc:
        log(f"type fallback paste: {exc}")
        agent_log(
            "C",
            "aspin/exec_input.py:_type_with_sounds",
            "type fallback paste",
            {"error": str(exc), "elapsed_ms": int((time.perf_counter() - t0) * 1000)},
        )
        _paste_text(text, press_enter)
    finally:
        pyautogui.PAUSE = previous_pause


_VK_VOLUME = {
    "volumeup": 0xAF,
    "volumedown": 0xAE,
    "volumemute": 0xAD,
    "playpause": 0xB3,
    "nexttrack": 0xB0,
    "prevtrack": 0xB1,
}
_SPOTIFY_MEDIA_KEYS = frozenset({"playpause", "nexttrack", "prevtrack"})


def _should_focus_spotify_for_media() -> bool:
    session = get_session()
    if session.last_spotify_query:
        return True
    if session.typing_target() == "spotify":
        return True
    if session.last_focused_app == "spotify" or session.last_opened_app == "spotify":
        return True
    try:
        from aspin.apps import app_process_running

        focused = (session.last_focused_app or "").strip().lower()
        return bool(app_process_running("spotify")) and focused in ("", "spotify")
    except Exception:
        return False


def _focus_spotify_for_media(config: Config) -> None:
    if not _should_focus_spotify_for_media():
        return
    try:
        from aspin.exec_spotify import spotify_focus

        spotify_focus(config)
    except Exception as exc:
        log(f"spotify focus before media key skipped: {exc}")


def _click_target_for_caret(target: str, config: Config) -> None:
    """Click the window client area so Notepad/Terminal actually receive keystrokes."""
    try:
        from aspin.apps import find_app_window, focus_app_window

        if not focus_app_window(target, timeout=0.85):
            return
        window = find_app_window(target)
        if window is None:
            return
        cx = window.left + max(window.width // 2, 40)
        # Slightly above center — title bars / ribbons sit higher; caret sits in body.
        cy = window.top + max(int(window.height * 0.45), 50)
        duration = min(max(float(config.mouse_duration), 0.04), 0.12)
        import pyautogui

        pyautogui.moveTo(cx, cy, duration=duration)
        pyautogui.click()
        time.sleep(0.04)
    except Exception as exc:  # noqa: BLE001
        log(f"type caret click skipped: {exc}")


def _ensure_typing_focus(target: str | None, config: Config) -> None:
    if not target:
        if not last_focus_ok():
            focus_fail("type", target or "window")
            raise RuntimeError("Walang focused window — hindi magta-type para hindi magkamali.")
        return

    if ensure_app_focused(target, config) and foreground_matches_app(target):
        _click_target_for_caret(target, config)
        return

    policy = runtime_policy(config)
    open_wait_for(
        target,
        config.open_wait,
        fast=False,  # typing must wait for the real window — never use tiny fast waits
        policy=policy,
    )
    ensure_app_focused(target, config)
    if foreground_matches_app(target):
        _click_target_for_caret(target, config)
        return
    # Second retry after a short settle — common when a window is still animating / HUD steals focus.
    time.sleep(0.18 if policy.action_fast else 0.28)
    ensure_app_focused(target, config)
    if foreground_matches_app(target):
        _click_target_for_caret(target, config)
        return

    # Last chance: window exists and focus API returned True even if title check flaked.
    try:
        from aspin.apps import find_app_window, focus_app_window

        if find_app_window(target) is not None and focus_app_window(target, timeout=1.2):
            _click_target_for_caret(target, config)
            get_session().remember_app(target, focused=True)
            return
    except Exception as exc:  # noqa: BLE001
        log(f"type focus fallback skipped: {exc}")

    focus_fail(f"type in {target}", target)
    raise RuntimeError(
        f"Hindi ko ma-confirm ang {target} sa harap — hindi magta-type para hindi magkamali."
    )


def execute_type_text(config: Config, action: TypeText) -> str:
    # Always prefer the app we opened in-session (Notepad/Terminal), never a stale focus.
    target = get_session().typing_target() or last_focused_app()
    if not target:
        # Last-ditch: if Notepad/Terminal is visible, use it for hello-world demos.
        try:
            from aspin.apps import app_has_window

            for candidate in ("notepad", "terminal", "powershell"):
                if app_has_window(candidate):
                    target = candidate
                    get_session().remember_app(candidate)
                    break
        except Exception as exc:  # noqa: BLE001
            log(f"type target probe skipped: {exc}")
    _ensure_typing_focus(target, config)
    if target:
        get_session().remember_app(target, focused=True)
        from aspin.exec_focus import set_focus_state

        set_focus_state(ok=True, app=target)
    _type_with_sounds(action.text, action.press_enter, config)
    return f"typed {len(action.text)} chars"


def execute_press_keys(config: Config, action: PressKeys) -> str:
    import pyautogui

    from aspin.win32util import press_virtual_key

    if not action.keys:
        return "pressed nothing"
    if len(action.keys) == 1:
        key = action.keys[0].lower()
        vk = _VK_VOLUME.get(key)
        if vk is not None:
            if key in _SPOTIFY_MEDIA_KEYS:
                _focus_spotify_for_media(config)
            press_virtual_key(vk)
            return f"pressed {action.keys[0]}"
    if len(action.keys) > 1:
        pyautogui.hotkey(*action.keys)
    else:
        pyautogui.press(action.keys[0])
    return f"pressed {'+'.join(action.keys)}"


def execute_scroll(action: Scroll) -> str:
    import pyautogui

    amount = action.amount if action.direction == "up" else -action.amount
    pyautogui.scroll(amount)
    return f"scroll {action.direction}"


# Test aliases
paste_text = _paste_text
type_with_sounds = _type_with_sounds
