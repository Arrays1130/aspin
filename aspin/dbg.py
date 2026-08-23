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
