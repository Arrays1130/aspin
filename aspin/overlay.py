from __future__ import annotations

import time

from aspin.bus import emit, log


def show_caption(text: str, duration: float = 1.5, *, wait: bool = True) -> None:
    emit("caption", text=text, duration=duration)
    log(f"CAPTION: {text}")
    if wait:
        time.sleep(min(max(duration, 0.4), 2.2))


def show_ask(title: str, message: str) -> None:
    emit("overlay", title=title, message=message, color="orange")
    log(f"{title}: {message}")
