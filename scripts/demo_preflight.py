#!/usr/bin/env python3
"""Demo rehearsal checklist + dry-run of core CAST plans.

Usage (from repo root):
  py scripts/demo_preflight.py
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
from aspin.planner import plan_command
from aspin.safety import review_plan
from aspin.session import reset_session


CHECKLIST = [
    "Airplane mode ON (no internet)",
    "Spotify Offline ON + downloaded demo tracks (About You / Back in Black)",
    "presentation_mode: true  OR  say: CAST demo mode on",
    "Optional: Ollama running locally for freestyle Q&A (else stick to FAQ topics)",
    "Panic stop: Ctrl+Shift+F9",
    "HUD status LISTENING before starting",
]

COMMANDS = [
    "open spotify, play About You",
    "open notepad",
    "ano ang RAM?",
    "ano ang black hole?",
    "sino ang president ng pilipinas?",
    "CAST demo",
    "play that again",
    "pause",
]


def main() -> int:
    print("=== CAST demo preflight ===\n")
    print("Checklist:")
    for item in CHECKLIST:
        print(f"  [ ] {item}")
    print()

    config = load_config()
    print(f"presentation_mode = {config.presentation_mode}")
    print(f"speak_replies     = {config.speak_replies}")
    print(f"qa_provider       = {config.qa_provider}  (offline exam: use ollama/FAQ, not gemini)")
    print()

    from aspin.session import get_session

    failed = 0
    print("Dry-run plans:")
    for command in COMMANDS:
        reset_session()
        # Seed session so play-again / pause dry-runs mirror a live demo.
        if command in {"play that again", "pause"}:
            get_session().remember_spotify_query("About You")
        plan = plan_command(config, command, raw=command)
        safe = review_plan(command, plan)
        ok = safe is not None and bool(safe.actions)
        types = [a.type for a in (safe.actions if safe else [])]
        status = "OK" if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"  [{status}] {command!r} -> {types or plan.reason}")

    print()
    if failed:
        print(f"Preflight FAILED ({failed} plan(s)). Fix planner/normalize before presenting.")
        return 1
    print("Preflight OK — rehearse once offline, then present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
