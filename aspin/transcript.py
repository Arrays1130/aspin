from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Transcript:
    raw: str
    cleaned: str
    avg_logprob: float = 0.0
    no_speech: float = 0.0
