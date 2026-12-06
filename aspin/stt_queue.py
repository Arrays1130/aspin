from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from aspin.messages import busy, stt_fail, timeout_fail
from aspin.config import Config
from aspin.status import AgentStatus, set_status

_MAX_PENDING = 8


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
    from aspin.voice import cleanup_utterance_wav

    drained = 0
    while True:
        try:
            job = _queue.get_nowait()
        except queue.Empty:
            break
        if job is None:
            _queue.put(None)
            break
        cleanup_utterance_wav(job.config, job.wav_path)
        drained += 1
        _queue.task_done()
    return drained


def pending_count() -> int:
    return _queue.qsize()


def enqueue_utterance(
    config: Config,
    wav_path: Path,
    *,
    require_wake: bool,
    follow_up: bool,
    dry_run: bool,
) -> bool:
    if _queue.qsize() >= _MAX_PENDING:
        busy()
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
            if handler is None:
                continue
            set_status(AgentStatus.TRANSCRIBING, presentation_mode=job.config.presentation_mode)
            try:
                handler(job)
            except Exception as exc:  # noqa: BLE001
                stt_fail(str(exc))
                try:
                    from aspin.voice import cleanup_utterance_wav

                    cleanup_utterance_wav(job.config, job.wav_path)
                except Exception:
                    pass
                set_status(AgentStatus.LISTENING, presentation_mode=job.config.presentation_mode)
        finally:
            _queue.task_done()
