from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aspin.config import Config
from aspin.logger import log_event
from aspin.types import TypeText


class LoggerTests(unittest.TestCase):
    def test_redacts_and_truncates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Config(log_dir=Path(tmp))
            path = log_event(
                config,
                command="type password: hunter2 please",
                actions=[TypeText(text="password: hunter2")],
                result="ok",
                planner_source="heuristic",
                extra={"raw": "api_key=sk-abcdefghijklmnopqrstuvwxyz"},
            )
            text = path.read_text(encoding="utf-8")
            self.assertIn("[redacted]", text)
            self.assertNotIn("hunter2", text)
            self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz", text)


if __name__ == "__main__":
    unittest.main()
