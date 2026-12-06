"""Allowlisted app quit actions (Spotify only)."""

from __future__ import annotations

import subprocess
import time

from aspin.apps import app_process_running, normalize_app
from aspin.bus import emit_bilingual_error, emit_will_do, log
from aspin.config import Config
from aspin.types import QuitApp

_ALLOWED: dict[str, list[str]] = {
    "spotify": ["Spotify.exe"],
}


def execute_quit_app(config: Config, action: QuitApp) -> str:
    app = normalize_app(action.app)
    processes = _ALLOWED.get(app)
    if not processes:
        emit_bilingual_error(
            f"Quit is only supported for Spotify right now.",
            "Quit ay para sa Spotify lang sa ngayon.",
            command=app,
            code="quit_unsupported",
            hint_en="Say quit Spotify to exit from the tray.",
            hint_tl="Sabihin: quit Spotify para lumabas sa tray.",
        )
        return f"quit unsupported {app}"

    killed = False
    for proc in processes:
        try:
            result = subprocess.run(
                ["taskkill", "/IM", proc, "/F", "/T"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if result.returncode == 0:
                killed = True
                log(f"quit {app}: taskkill {proc} ok")
        except Exception as exc:
            log(f"quit {app} failed for {proc}: {exc}")

    time.sleep(0.25)
    if not killed and not app_process_running(app):
        killed = True

    if killed:
        emit_will_do(
            "Spotify quit — no longer in the tray.",
            "Spotify quit — hindi na naka-tray.",
            sticky=True,
        )
        return f"quit {app}"

    emit_bilingual_error(
        "Couldn't quit Spotify completely.",
        "Hindi natapos ang quit ng Spotify.",
        command=app,
        code="quit_fail",
        hint_en="Close Spotify from the tray icon manually.",
        hint_tl="I-close ang Spotify sa tray icon manually.",
    )
    return f"quit failed {app}"
