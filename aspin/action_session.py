from __future__ import annotations

import threading

_generation = 0
_local = threading.local()


def bump_generation() -> int:
    global _generation
    _generation += 1
    return _generation


def current_generation() -> int:
    return _generation


def is_current(generation: int) -> bool:
    return generation == _generation


def set_worker_generation(generation: int | None) -> None:
    _local.generation = generation


def worker_generation() -> int | None:
    return getattr(_local, "generation", None)


def should_show_overlay() -> bool:
    from aspin.hotkeys import is_stopped

    if is_stopped():
        return False
    gen = worker_generation()
    if gen is None:
        return True
    return is_current(gen)
