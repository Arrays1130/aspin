from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from aspin.bus import emit, emit_error, log
from aspin.config import Config
from aspin.hotkeys import is_stopped, reset_stop
from aspin.logger import log_event
from aspin.loop import set_reply_lang
from aspin.qa import detect_reply_lang
from aspin.safety import review_plan
from aspin.status import AgentStatus, set_status
from aspin.transcript import Transcript
from aspin.plan_runner import execute_safe_plan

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
    with _lock:
        return _acting or _queue.qsize() > 0


def queue_depth() -> int:
    return _queue.qsize()


def _refresh_idle_status(config: Config | None = None) -> None:
    if is_stopped():
        set_status(AgentStatus.STOPPED, presentation_mode=config.presentation_mode if config else None)
        return
    depth_raw = _queue.qsize()
    depth = depth_raw if isinstance(depth_raw, int) else 0
    if depth > 0:
        set_status(
            AgentStatus.QUEUED,
            presentation_mode=config.presentation_mode if config else None,
            queue_depth=depth,
        )
        return
    set_status(
        AgentStatus.LISTENING,
        presentation_mode=config.presentation_mode if config else None,
        queue_depth=0,
    )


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
            safe = review_plan(job.command, job.safe)
            if safe is None:
                message = "Refused before execute — destructive plan."
                emit_error(
                    message,
                    code="refused",
                    hint="Choose a safer command.",
                )
                log_event(
                    job.config,
                    command=job.command,
                    actions=job.safe.actions,
                    result="refused",
                    planner_source=job.safe.source,
                    extra={"raw": job.transcript.raw if job.transcript else job.command, "queued": True},
                )
                continue
            lang = detect_reply_lang(job.command)
            set_reply_lang(lang)
            reset_stop()
            with _lock:
                _acting = True
            set_status(
                AgentStatus.ACTING,
                presentation_mode=job.config.presentation_mode,
                queue_depth=queue_depth(),
            )
            try:
                from aspin.phone_remote import remote_state

                remote_state().set_phase("acting")
            except Exception:  # noqa: BLE001
                pass
            try:
                result = execute_safe_plan(
                    job.config,
                    command=job.command,
                    safe=safe,
                    transcript=job.transcript,
                    video_demo=job.video_demo,
                    queued=True,
                    deadline=time.monotonic() + _JOB_SECONDS,
                )
                if result.code not in {0, 130} and result.outcome not in {"ok", "stopped"}:
                    emit_error(
                        "Hindi natapos ang queued command.",
                        code="partial",
                        hint="Sabihin CAST stop kung stuck, tapos ulitin."
                        if lang == "tl"
                        else "Say CAST stop if stuck, then retry.",
                        lang=lang,
                    )
            finally:
                with _lock:
                    _acting = False
                _refresh_idle_status(job.config)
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
    if queue_depth() >= _MAX_QUEUE:
        emit_error(
            "Puno ang pila — hintayin munang matapos yung last commands.",
            code="busy",
            hint="Say CAST stop to clear, or wait a moment.",
        )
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
    depth = queue_depth()
    if not _acting:
        set_status(AgentStatus.QUEUED, presentation_mode=config.presentation_mode, queue_depth=depth)
    else:
        set_status(AgentStatus.ACTING, presentation_mode=config.presentation_mode, queue_depth=depth)
    try:
        from aspin.phone_remote import remote_state

        remote_state().set_phase("queued")
    except Exception:  # noqa: BLE001
        pass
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
