#!/usr/bin/env python3
"""Gemini-like natural command dry-run (session-continuous).

Simulates a voice conversation: wake once, then natural EN/Taglish
follow-ups without resetting session between lines.

Usage (from repo root):
  py scripts/gemini_rehearsal.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("ASPIN_SKIP_OLLAMA", "1")

from aspin.config import load_config
from aspin.planner import plan_command, remember_plan, remember_success
from aspin.safety import review_plan
from aspin.session import get_session, reset_session


# Natural lines you would say to Gemini — Taglish + English mix.
# Session carries across lines (follow-ups / pronouns / play-again).
SCRIPT: list[tuple[str, set[str]]] = [
    # (utterance, required action types — any subset match OK if non-empty expected)
    ("CAST buksan mo yung Spotify tapos patugtugin About You", {"open_app", "play_spotify"}),
    ("pause muna", {"press_keys"}),
    ("ulitin yung kanta", {"play_spotify"}),
    ("next na lang", {"press_keys"}),
    ("buksan ang notepad at i-type hello from cast", {"open_app", "type_text"}),
    ("maximize ito", {"move_window"}),
    ("isara mo yan", {"close_window"}),
    ("buksan ulit", {"open_app"}),
    ("ano ang RAM?", {"ask_popup"}),
    ("CAST open terminal and type hello world", {"open_app", "type_text"}),
    ("focus it", {"focus_app"}),
    ("pwede bang i-minimize yang window", {"move_window"}),
]


def _types(plan) -> list[str]:
    return [a.type for a in plan.actions]


def _ok(required: set[str], types: list[str]) -> bool:
    if not types:
        return False
    return required.issubset(set(types))


def run_once(*, label: str) -> int:
    config = load_config()
    reset_session()
    failed = 0
    print(f"=== CAST Gemini rehearsal ({label}) ===\n")
    for utterance, required in SCRIPT:
        plan = plan_command(config, utterance, raw=utterance)
        safe = review_plan(utterance, plan)
        types = _types(safe) if safe else []
        ok = safe is not None and _ok(required, types)
        status = "OK" if ok else "FAIL"
        if not ok:
            failed += 1
        detail = types or (safe.reason if safe else plan.reason)
        print(f"  [{status}] {utterance!r}")
        print(f"         need={sorted(required)} got={detail}")
        # Remember success so follow-ups / pronouns mirror live use.
        if ok and safe is not None:
            remember_plan(safe)
            remember_success(safe)
            get_session().remember_plan_summary(safe)
    print()
    if failed:
        print(f"Rehearsal FAILED ({failed}/{len(SCRIPT)}). Fix planner before live voice.")
        return 1
    print(f"Rehearsal OK — {len(SCRIPT)} natural lines planned.")
    return 0


def main() -> int:
    # Two passes = “twice in a row” dry-run validation.
    first = run_once(label="pass 1")
    if first != 0:
        return first
    print()
    return run_once(label="pass 2")


if __name__ == "__main__":
    raise SystemExit(main())
