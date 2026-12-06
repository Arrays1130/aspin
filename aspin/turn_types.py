from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TurnResult:
    code: int
    outcome: str = ""
    planner_source: str = ""
