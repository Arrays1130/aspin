from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from aspin.bus import emit, log
from aspin.config import Config
from aspin.executor import StoppedError
from aspin.hotkeys import is_stopped, reset_stop
from aspin.logger import log_event
from aspin.loop import run_plan
from aspin.planner import remember_success
from aspin.status import AgentStatus, set_status
from aspin.transcript import Transcript

if TYPE_CHECKING:
    from aspin.types import Plan

_MAX_QUEUE = 8
_JOB_SECONDS = 18.0


@dataclass
class QueuedJob:
    config: Config
    command: str
    safe: Plan
    transcript: Transcript | None
    video_demo: bool


_queue: queue.Queue[QueuedJob | None] = queue.Queue()
_worker: threading.Thread | None = None
_lock = threading.Lock()
_acting = False


def is_busy() -> bool:
    return _acting or _queue.qsize() > 0


def _worker_loop() -> None:
    global _acting
    while True:
        job = _queue.get()
        try:
            if job is None:
                return
            if is_stopped():
                log_event(
                    job.config,
                    command=job.command,
                    actions=job.safe.actions,
                    result="stopped",
                    planner_source=job.safe.source,
                    extra={"raw": job.transcript.raw if job.transcript else job.command, "queued": True},
                )
                continue
            reset_stop()
            _acting = True
            set_status(AgentStatus.ACTING)
            try:
                results = run_plan(
                    job.config,
                    job.safe.actions,
                    dry_run=False,
                    fail_soft=True,
                    quiet=job.video_demo,
                    deadline=time.monotonic() + _JOB_SECONDS,
                )
                skipped = [item for item in results if item.startswith("skip ") or item == "timeout"]
                if skipped:
                    emit("error", text="Hindi natapos: " + "; ".join(skipped[:3]))
                remember_success(job.safe)
                log_event(
                    job.config,
                    command=job.command,
                    actions=job.safe.actions,
                    result="timeout" if "timeout" in results else "ok",
                    planner_source=job.safe.source,
                    extra={
                        "results": results,
                        "raw": job.transcript.raw if job.transcript else job.command,
                        "queued": True,
                    },
                )
            except StoppedError:
                log("Stopped before finishing the plan.")
                log_event(
                    job.config,
                    command=job.command,
                    actions=job.safe.actions,
                    result="stopped",
                    planner_source=job.safe.source,
                    extra={"raw": job.transcript.raw if job.transcript else job.command, "queued": True},
                )
            except Exception as exc:  # noqa: BLE001
                log(f"Error: {exc}")
                emit("error", text=str(exc))
                log_event(
                    job.config,
                    command=job.command,
                    actions=job.safe.actions,
                    result="error",
                    planner_source=job.safe.source,
                    extra={
                        "results": [str(exc)],
                        "raw": job.transcript.raw if job.transcript else job.command,
                        "queued": True,
                    },
                )
            finally:
                _acting = False
                if not is_stopped():
                    set_status(AgentStatus.LISTENING)
        finally:
            _queue.task_done()


def _ensure_worker() -> None:
    global _worker
    with _lock:
        if _worker is not None and _worker.is_alive():
            return
        _worker = threading.Thread(target=_worker_loop, daemon=True, name="cast-action-queue")
        _worker.start()


def enqueue_plan(
    config: Config,
    *,
    command: str,
    safe: Plan,
    transcript: Transcript | None,
    video_demo: bool,
) -> bool:
    if _queue.qsize() >= _MAX_QUEUE:
        emit("error", text="Puno ang pila — hintayin munang matapos yung last commands.")
        return False
    _ensure_worker()
    _queue.put(
        QueuedJob(
            config=config,
            command=command,
            safe=safe,
            transcript=transcript,
            video_demo=video_demo,
        )
    )
    return True


def cancel_all() -> int:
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


def queue_depth() -> int:
    return _queue.qsize()
