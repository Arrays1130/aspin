"""Spotify play/search actions extracted from executor."""

from __future__ import annotations

import os
import time
from urllib.parse import quote_plus

from aspin.apps import app_process_running, focus_app_window, get_spec, launch_app
from aspin.bus import emit, emit_bilingual_error, emit_error, log
from aspin.config import Config
from aspin.exec_focus import set_focus_state
from aspin.hotkeys import is_stopped
from aspin.overlay import show_ask
from aspin.perceive import (
    ambiguous_track_names,
    app_visible,
    clear_uia_cache,
    find_matching_list_items,
    find_ui_rect,
)
from aspin.session import get_session
from aspin.speech import speakable_status
from aspin.tts import speak
from aspin.types import AskPopup, PlaySpotify


class StoppedError(RuntimeError):
    pass


def _check_stop() -> None:
    if is_stopped():
        raise StoppedError("Panic stop")


def _click_xy(x: int, y: int, duration: float, *, double: bool = False) -> None:
    import pyautogui

    pyautogui.moveTo(int(x), int(y), duration=min(max(duration, 0.05), 0.4), tween=pyautogui.easeOutQuad)
    if double:
        pyautogui.doubleClick()
    else:
        pyautogui.click()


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


def spotify_focus(config: Config) -> bool:
    """Open Spotify if needed and bring it to the foreground."""
    if not app_visible("spotify"):
        try:
            os.startfile("spotify:")  # type: ignore[attr-defined]
        except OSError:
            if get_spec("spotify") is None:
                return False
            try:
                launch_app("spotify")
            except ValueError:
                return False
        time.sleep(0.35)
        if not app_visible("spotify") and app_process_running("spotify"):
            try:
                os.startfile("spotify:")  # type: ignore[attr-defined]
            except OSError:
                pass
            time.sleep(0.35)
    for _ in range(20):
        _check_stop()
        if focus_app_window("spotify", timeout=0.35):
            return True
        time.sleep(0.2)
    return False


def _spotify_poll_tracks(
    query: str, titles: list[str], seconds: float = 3.0
) -> list[tuple[int, str, tuple[int, int, int, int]]]:
    tracks: list[tuple[int, str, tuple[int, int, int, int]]] = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        _check_stop()
        tracks = find_matching_list_items(query, titles)
        if tracks:
            return tracks
        time.sleep(0.2)
    return tracks


def _spotify_click_filter(duration: float, titles: list[str]) -> None:
    for label in ("Downloaded", "Your Library", "Songs"):
        rect = find_ui_rect(label, window_titles=titles)
        if rect is None:
            continue
        left, top, right, bottom = rect
        _click_xy((left + right) // 2, (top + bottom) // 2, duration, double=False)
        time.sleep(0.28)
        clear_uia_cache()
        return


def spotify_library_search(
    query: str, duration: float, titles: list[str]
) -> list[tuple[int, str, tuple[int, int, int, int]]]:
    import pyautogui

    pyautogui.hotkey("ctrl", "k")
    time.sleep(0.25)
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.05)
    _paste_text(query, press_enter=False)
    time.sleep(0.08)
    pyautogui.press("enter")
    time.sleep(0.45)
    clear_uia_cache()
    _spotify_click_filter(duration, titles)
    return _spotify_poll_tracks(query, titles, seconds=3.0)


def spotify_uri_search(
    query: str, titles: list[str]
) -> list[tuple[int, str, tuple[int, int, int, int]]]:
    uri = "spotify:search:" + quote_plus(query)
    try:
        os.startfile(uri)  # type: ignore[attr-defined]
    except OSError as exc:
        log(f"spotify search uri failed: {exc}")
        return []
    time.sleep(0.4)
    focus_app_window("spotify", timeout=1.2)
    clear_uia_cache()
    return _spotify_poll_tracks(query, titles, seconds=2.8)


def _clean_spotify_query(query: str) -> bool:
    """True when the query looks like a clear song/artist (URI-first)."""
    text = query.strip()
    if len(text) < 2 or len(text) > 80:
        return False
    if any(ch in text for ch in "?!;"):
        return False
    words = text.split()
    return 1 <= len(words) <= 8


def _spotify_lang_hint(query: str) -> str:
    try:
        from aspin.loop import reply_lang

        return reply_lang() or query
    except Exception:
        return query


def _emit_play_will_do(query: str) -> None:
    try:
        from aspin.loop import reply_lang

        line = speakable_status(PlaySpotify(query=query), reply_lang())
    except Exception:
        line = ""
    if not line:
        line = f"Playing {query} on Spotify."
    emit("will_do", text=line, sticky=True)


def _spotify_keyboard_pick_first() -> None:
    """When UIA list rows are missing, pick the first search hit via keyboard."""
    import pyautogui

    # Search page: move into results, take the top hit.
    for _ in range(2):
        pyautogui.press("tab")
        time.sleep(0.08)
    pyautogui.press("down")
    time.sleep(0.12)
    pyautogui.press("enter")
    time.sleep(0.35)


def _spotify_playing(titles: list[str]) -> bool:
    return find_ui_rect("Pause", window_titles=titles) is not None


def execute_play_spotify(
    config: Config,
    query: str,
    *,
    mouse_duration: float,
    quiet_errors: bool = False,
) -> str:
    import pyautogui

    _emit_play_will_do(query)
    get_session().remember_spotify_query(query)
    if not spotify_focus(config):
        message_tl = "Hindi ko mabuksan ang Spotify. Naka-install ba?"
        log(message_tl)
        emit_bilingual_error(
            "Couldn't open Spotify. Is it installed?",
            message_tl,
            command=_spotify_lang_hint(query),
            code="open_fail",
            hint_en="Install Spotify or say CAST open Spotify.",
            hint_tl="I-install ang Spotify o sabihin: CAST buksan ang Spotify.",
        )
        if not quiet_errors:
            speak(config, message_tl)
        set_focus_state(ok=False)
        return "spotify not found"

    duration = mouse_duration
    titles = ["Spotify"]
    tracks: list[tuple[int, str, tuple[int, int, int, int]]] = []

    # Clear song/artist queries: URI search first (faster than Ctrl+K library).
    if _clean_spotify_query(query):
        try:
            tracks = spotify_uri_search(query, titles)
        except Exception as exc:  # noqa: BLE001
            log(f"spotify uri search failed: {exc}")

    if not tracks:
        try:
            tracks = spotify_library_search(query, duration, titles)
        except Exception as exc:  # noqa: BLE001
            log(f"spotify library search failed: {exc}")

    if not tracks and not _clean_spotify_query(query):
        try:
            tracks = spotify_uri_search(query, titles)
        except Exception as exc:  # noqa: BLE001
            log(f"spotify uri search failed: {exc}")

    clicked_name = ""
    used_keyboard = False
    if tracks:
        ambiguous = ambiguous_track_names(tracks)
        if ambiguous:
            get_session().remember_choices(list(ambiguous))
            choices = " or ".join(ambiguous)
            message = f"Which song: {choices}? Sabihin 'yung una' o 'yung pangalawa'."
            show_ask("CAST", message)
            set_focus_state(ok=True, app="spotify")
            return f"spotify ambiguous {choices}"
        _score, name, rect = tracks[0]
        left, top, right, bottom = rect
        _click_xy((left + right) // 2, (top + bottom) // 2, duration, double=True)
        clicked_name = name
        time.sleep(0.4)
    else:
        # UIA often misses Spotify search rows — still try first keyboard result.
        log(f"spotify UIA miss for {query!r} — keyboard first result")
        try:
            # Re-open search URI so keyboard nav lands on results even when UIA is empty.
            spotify_uri_search(query, titles)
            _spotify_keyboard_pick_first()
            used_keyboard = True
            clicked_name = query
        except Exception as exc:  # noqa: BLE001
            log(f"spotify keyboard pick failed: {exc}")
            message_tl = (
                f"Hindi ko nahanap ang '{query}' sa Spotify. "
                "I-download muna ang kanta at i-on ang Offline mode."
            )
            log(message_tl)
            emit_bilingual_error(
                f"Couldn't find '{query}' on Spotify. Download the song and enable Offline mode.",
                message_tl,
                command=_spotify_lang_hint(query),
                code="play_miss",
                hint_en="Download the song in Spotify, then retry.",
                hint_tl="I-download muna ang kanta at i-on ang Offline mode.",
            )
            set_focus_state(ok=False)
            return f"spotify play-miss {query}"

    pause = None
    pause_deadline = time.monotonic() + 1.4
    while time.monotonic() < pause_deadline:
        if _spotify_playing(titles):
            pause = True
            break
        time.sleep(0.15)
    if pause is None:
        # Optimistic: press space once, accept play without long Pause wait.
        pyautogui.press("space")
        time.sleep(0.25)
        if _spotify_playing(titles):
            pause = True

    if pause is None:
        # Soft success only when UIA actually clicked a row (Pause label varies by locale).
        # Keyboard-only fallback must confirm Pause or report miss — avoid fake "playing".
        if clicked_name and not used_keyboard:
            set_focus_state(ok=True, app="spotify")
            label = clicked_name or query
            _emit_play_will_do(label)
            return f"spotify playing {label}"
        message_tl = (
            f"Hindi ko ma-confirm ang playback ng '{query}' sa Spotify. "
            "I-download muna ang kanta at i-on ang Offline mode."
        )
        log(message_tl)
        emit_bilingual_error(
            f"Couldn't confirm playback of '{query}' on Spotify.",
            message_tl,
            command=_spotify_lang_hint(query),
            code="play_miss",
            hint_en="Download the song in Spotify, then retry.",
            hint_tl="I-download muna ang kanta at i-on ang Offline mode.",
        )
        set_focus_state(ok=True, app="spotify")
        return f"spotify play-miss {query}"

    set_focus_state(ok=True, app="spotify")
    label = clicked_name or query
    _emit_play_will_do(label)
    return f"spotify playing {label}"


# Backward-compatible aliases for tests patching executor module paths
_spotify_focus = spotify_focus
_spotify_library_search = spotify_library_search
_spotify_uri_search = spotify_uri_search
_play_spotify = execute_play_spotify
