from __future__ import annotations

import threading
from collections.abc import Callable

from aspin.bus import log
from aspin.status import AgentStatus, set_status

_stop = threading.Event()
_listener = None


def is_stopped() -> bool:
    return _stop.is_set()


def request_stop() -> None:
    _stop.set()
    set_status(AgentStatus.STOPPED)
    try:
        from aspin.tts import stop_speech

        stop_speech()
    except Exception:
        pass
    log("Panic stop — automated input halted.")


def reset_stop() -> None:
    _stop.clear()


def start_listener(on_stop: Callable[[], None] | None = None) -> None:
    """Listen for panic hotkeys in a background thread.

    Ctrl+Shift+Esc is the planned panic combo. On Windows it also opens
    Task Manager, so Ctrl+Shift+F9 is registered as a usable alternative.
    """
    global _listener
    if _listener is not None:
        return

    def _panic() -> None:
        request_stop()
        if on_stop:
            on_stop()

    from pynput import keyboard

    _listener = keyboard.GlobalHotKeys(
        {
            "<ctrl>+<shift>+<esc>": _panic,
            "<ctrl>+<shift>+<f9>": _panic,
        }
    )
    _listener.daemon = True
    _listener.start()
