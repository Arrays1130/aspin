from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from aspin.url_guard import is_loopback_url

_ENABLED = os.environ.get("ASPIN_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}
_PATH = Path(__file__).resolve().parent.parent / "debug-aspin.log"
_SESSION_DEBUG_PATH = Path(__file__).resolve().parent.parent / "debug-2f789b.log"
_SESSION_DEBUG_ID = "2f789b"
_SESSION_DEBUG_INGEST = "http://127.0.0.1:7247/ingest/7926b838-379a-4c5e-bec9-78e3a7bd0517"
_INGEST = os.environ.get("ASPIN_DEBUG_INGEST", "").strip()


def _validated_ingest_url() -> str:
    if not _INGEST:
        return ""
    if not is_loopback_url(_INGEST):
        return ""
    return _INGEST


def _post_ingest(line: str) -> None:
    ingest = _validated_ingest_url()
    if not ingest:
        return
    try:
        request = urllib.request.Request(
            ingest,
            data=line.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Debug-Session-Id": os.environ.get("ASPIN_DEBUG_SESSION", "local"),
            },
            method="POST",
        )
        urllib.request.urlopen(request, timeout=0.2)
    except (urllib.error.URLError, TimeoutError, OSError):
        return


def session_debug(
    hypothesis_id: str,
    location: str,
    message: str,
    data: dict | None = None,
    *,
    run_id: str = "pre-fix",
) -> None:
    """Debug-mode telemetry for session 2f789b (always writes to debug-2f789b.log)."""
    payload = {
        "sessionId": _SESSION_DEBUG_ID,
        "runId": run_id,
        "hypothesisId": hypothesis_id,
        "location": location,
        "message": message,
        "data": data or {},
        "timestamp": int(time.time() * 1000),
    }
    line = json.dumps(payload, ensure_ascii=False)
    try:
        with _SESSION_DEBUG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    try:
        request = urllib.request.Request(
            _SESSION_DEBUG_INGEST,
            data=line.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Debug-Session-Id": _SESSION_DEBUG_ID,
            },
            method="POST",
        )
        urllib.request.urlopen(request, timeout=0.2)
    except (urllib.error.URLError, TimeoutError, OSError):
        pass


def agent_log(hypothesis_id: str, location: str, message: str, data: dict | None = None) -> None:
    """Optional debug telemetry. No-op unless ASPIN_DEBUG=1."""
    if not _ENABLED:
        return
    payload = {
        "sessionId": os.environ.get("ASPIN_DEBUG_SESSION", "local"),
        "runId": os.environ.get("ASPIN_DEBUG_RUN", "debug"),
        "hypothesisId": hypothesis_id,
        "location": location,
        "message": message,
        "data": data or {},
        "timestamp": int(time.time() * 1000),
    }
    line = json.dumps(payload, ensure_ascii=False)
    try:
        with _PATH.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    if _validated_ingest_url():
        threading.Thread(target=_post_ingest, args=(line,), daemon=True).start()
    try:
        from aspin.bus import log

        log(f"dbg {hypothesis_id}: {message}")
    except Exception:
        pass
