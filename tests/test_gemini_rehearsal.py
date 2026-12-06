from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class GeminiRehearsalTests(unittest.TestCase):
    def test_gemini_rehearsal_script_two_passes(self) -> None:
        env = os.environ.copy()
        env["ASPIN_SKIP_OLLAMA"] = "1"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "gemini_rehearsal.py")],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            msg=f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}",
        )
        self.assertIn("pass 2", proc.stdout.lower())
        self.assertIn("rehearsal ok", proc.stdout.lower())


if __name__ == "__main__":
    unittest.main()
