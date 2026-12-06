from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


class DaemonSubprocessTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "subprocess bridge test runs on Windows CI/dev")
    def test_serve_ready_shutdown_subprocess(self) -> None:
        root = _repo_root()
        env = os.environ.copy()
        env["PYTHONPATH"] = str(root)
        env["PYTHONUNBUFFERED"] = "1"
        env["ASPIN_SKIP_OLLAMA"] = "1"
        env["ASPIN_SKIP_VOICE_WARMUP"] = "1"

        proc = subprocess.Popen(
            [sys.executable, "-m", "aspin", "--serve"],
            cwd=root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            assert proc.stdin is not None
            assert proc.stdout is not None

            ready = False
            for _ in range(40):
                line = proc.stdout.readline()
                if not line:
                    break
                line = line.strip()
                if not line.startswith("{"):
                    continue
                event = json.loads(line)
                if event.get("type") == "ready":
                    ready = True
                    break

            self.assertTrue(ready, "daemon did not emit ready within timeout")

            proc.stdin.write('{"op":"shutdown","id":"sub-1"}\n')
            proc.stdin.flush()

            saw_bye = False
            for _ in range(80):
                line = proc.stdout.readline()
                if not line:
                    break
                line = line.strip()
                if not line.startswith("{"):
                    continue
                event = json.loads(line)
                if event.get("type") == "bye":
                    saw_bye = True
                    break
                if event.get("type") == "response" and event.get("op") == "shutdown":
                    continue

            self.assertTrue(saw_bye, "daemon did not emit bye after shutdown")
        finally:
            try:
                if proc.stdin is not None and not proc.stdin.closed:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                if proc.stdout is not None and not proc.stdout.closed:
                    proc.stdout.close()
            except OSError:
                pass
            try:
                if proc.stderr is not None and not proc.stderr.closed:
                    proc.stderr.close()
            except OSError:
                pass
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
