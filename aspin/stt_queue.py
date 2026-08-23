from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from aspin.bus import emit
from aspin.config import Config

_MAX_PENDING = 4


@dataclass
class SttJob:
    config: Config
    wav_path: Path
    require_wake: bool
    follow_up: bool
    dry_run: bool


_queue: queue.Queue[SttJob | None] = queue.Queue()
_worker: threading.Thread | None = None
_lock = threading.Lock()
_handler: Callable[[SttJob], None] | None = None


def set_utterance_handler(handler: Callable[[SttJob], None]) -> None:
    global _handler
    _handler = handler


def drain() -> int:
    drained = 0
    while True:
        try:
            job = _queue.get_nowait()
        except queue.Empty:
            break
        if job is None:
            _queue.put(None)
            break
        drained += 1
        _queue.task_done()
    return drained


def enqueue_utterance(
    config: Config,
    wav_path: Path,
    *,
    require_wake: bool,
    follow_up: bool,
    dry_run: bool,
) -> bool:
    if _queue.qsize() >= _MAX_PENDING:
        emit("error", text="Hinuhusgahan pa yung last command — sandali.")
        return False
    _ensure_worker()
    _queue.put(
        SttJob(
            config=config,
            wav_path=wav_path,
            require_wake=require_wake,
            follow_up=follow_up,
            dry_run=dry_run,
        )
    )
    return True


def _ensure_worker() -> None:
    global _worker
    with _lock:
        if _worker is not None and _worker.is_alive():
            return
        _worker = threading.Thread(target=_worker_loop, daemon=True, name="cast-stt-queue")
        _worker.start()


def _worker_loop() -> None:
    while True:
        job = _queue.get()
        try:
            if job is None:
                return
            handler = _handler
            if handler is not None:
                handler(job)
        finally:
            _queue.task_done()
