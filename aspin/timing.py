"""Lightweight stage timing for latency tuning."""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Iterator

from aspin.bus import log
from aspin.dbg import agent_log


@contextmanager
def stage(name: str) -> Iterator[None]:
    """Log elapsed ms for a named pipeline stage."""
    t0 = time.perf_counter()
    try:
        yield
    finally:
        ms = int((time.perf_counter() - t0) * 1000)
        log(f"timing {name}={ms}ms")
        agent_log("D", "aspin/timing.py:stage", name, {"ms": ms})


def elapsed_ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def log_ms(name: str, ms: int) -> None:
    log(f"timing {name}={ms}ms")
    agent_log("D", "aspin/timing.py:log_ms", name, {"ms": ms})
