from __future__ import annotations

import io
import json
import os
import sys
import unittest
from unittest.mock import patch

from aspin.config import Config


def _parse_events(stdout: str) -> list[dict]:
    events: list[dict] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


class DaemonProtocolTests(unittest.TestCase):
    def tearDown(self) -> None:
        from aspin.hotkeys import reset_stop
        from aspin.session import reset_session
        from aspin.voice import reset_listen_cancel

        reset_stop()
        reset_listen_cancel()
        reset_session()

    def _run_serve(self, stdin_lines: list[str], *, warmup_ok: bool = True) -> list[dict]:
        from aspin.__main__ import serve
        from aspin.hotkeys import reset_stop
        from aspin.voice import reset_listen_cancel

        reset_stop()
        reset_listen_cancel()
        stdin = io.StringIO("\n".join(stdin_lines) + "\n")
        stdout = io.StringIO()
        config = Config(key_sounds=False, always_listen=False, presentation_mode=False)
        warmup = (lambda _cfg: None) if warmup_ok else (lambda _cfg: (_ for _ in ()).throw(RuntimeError("warmup fail")))

        with (
            patch.dict(
                os.environ,
                {"ASPIN_SKIP_OLLAMA": "1", "ASPIN_SKIP_VOICE_WARMUP": "0"},
                clear=False,
            ),
            patch("aspin.__main__.start_listener"),
            patch("aspin.__main__.load_config", return_value=config),
            patch("aspin.__main__.warmup", side_effect=warmup),
            patch("aspin.__main__.warmup_transcribe", return_value=None),
            patch("aspin.__main__.set_utterance_handler"),
            patch("aspin.__main__.emit_mic"),
            patch("aspin.__main__.active_mic_label", return_value="test-mic (0)"),
            patch("aspin.__main__.listen_once", return_value=0),
            patch.object(sys, "stdin", stdin),
            patch.object(sys, "stdout", stdout),
        ):
            code = serve()
        self.assertEqual(0, code)
        reset_stop()
        reset_listen_cancel()
        return _parse_events(stdout.getvalue())

    def test_ready_then_shutdown(self) -> None:
        events = self._run_serve(['{"op":"shutdown","id":"s1"}'], warmup_ok=True)
        types = [event.get("type") for event in events]
        self.assertIn("ready", types)
        self.assertIn("response", types)
        self.assertIn("bye", types)
        shutdown = next(event for event in events if event.get("type") == "response" and event.get("op") == "shutdown")
        self.assertEqual("ok", shutdown.get("status"))

    def test_not_ready_when_warmup_fails(self) -> None:
        events = self._run_serve(['{"op":"shutdown"}'], warmup_ok=False)
        types = [event.get("type") for event in events]
        self.assertIn("not_ready", types)
        self.assertNotIn("ready", types)

    def test_invalid_json_response(self) -> None:
        events = self._run_serve(["{not-json", '{"op":"shutdown"}'], warmup_ok=True)
        responses = [event for event in events if event.get("type") == "response"]
        self.assertTrue(any(event.get("error") == "invalid_json" for event in responses))

    def test_stop_envelope(self) -> None:
        events = self._run_serve(['{"op":"stop","id":"x"}', '{"op":"shutdown"}'], warmup_ok=True)
        stop = next(event for event in events if event.get("type") == "response" and event.get("op") == "stop")
        self.assertEqual("ok", stop.get("status"))
        self.assertEqual("x", stop.get("id"))

    def test_listen_rejected_when_not_ready(self) -> None:
        events = self._run_serve(
            ['{"op":"listen","id":"L1","wake":true}', '{"op":"shutdown"}'],
            warmup_ok=False,
        )
        listen = next(
            event
            for event in events
            if event.get("type") == "response" and event.get("op") == "listen"
        )
        self.assertEqual("error", listen.get("status"))
        self.assertEqual("not_ready", listen.get("error"))
        self.assertEqual(1, listen.get("code"))
        done = next(event for event in events if event.get("type") == "done")
        self.assertEqual(1, done.get("code"))

    def test_rewarm_recovers_from_degraded(self) -> None:
        from aspin.__main__ import serve
        from aspin.hotkeys import reset_stop
        from aspin.voice import reset_listen_cancel

        reset_stop()
        reset_listen_cancel()
        stdin = io.StringIO('{"op":"rewarm","id":"r1"}\n{"op":"shutdown"}\n')
        stdout = io.StringIO()
        config = Config(key_sounds=False, always_listen=False)
        calls = {"n": 0}

        def warmup(_cfg) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("first fail")

        with (
            patch.dict(
                os.environ,
                {"ASPIN_SKIP_OLLAMA": "1", "ASPIN_SKIP_VOICE_WARMUP": "0"},
                clear=False,
            ),
            patch("aspin.__main__.start_listener"),
            patch("aspin.__main__.load_config", return_value=config),
            patch("aspin.__main__.warmup", side_effect=warmup),
            patch("aspin.__main__.warmup_transcribe", return_value=None),
            patch("aspin.__main__.set_utterance_handler"),
            patch("aspin.__main__.emit_mic"),
            patch("aspin.__main__.active_mic_label", return_value="test-mic (0)"),
            patch("aspin.__main__.listen_once", return_value=0),
            patch.object(sys, "stdin", stdin),
            patch.object(sys, "stdout", stdout),
        ):
            serve()
        reset_stop()
        reset_listen_cancel()
        events = _parse_events(stdout.getvalue())
        types = [event.get("type") for event in events]
        self.assertIn("not_ready", types)
        self.assertIn("ready", types)
        rewarm = next(event for event in events if event.get("type") == "response" and event.get("op") == "rewarm")
        self.assertEqual("ok", rewarm.get("status"))

    def test_command_op_runs_text(self) -> None:
        from aspin.__main__ import serve
        from aspin.hotkeys import reset_stop
        from aspin.voice import reset_listen_cancel

        reset_stop()
        reset_listen_cancel()
        stdin = io.StringIO('{"op":"command","text":"open notepad","id":"c1"}\n{"op":"shutdown"}\n')
        stdout = io.StringIO()
        config = Config(key_sounds=False, always_listen=False, presentation_mode=False, phone_remote=False)
        calls: list[str] = []

        def fake_run(text: str, dry_run: bool = False, **_kwargs):
            calls.append(text)
            return 0

        with (
            patch.dict(
                os.environ,
                {"ASPIN_SKIP_OLLAMA": "1", "ASPIN_SKIP_VOICE_WARMUP": "1"},
                clear=False,
            ),
            patch("aspin.__main__.start_listener"),
            patch("aspin.__main__.load_config", return_value=config),
            patch("aspin.__main__.warmup", return_value=None),
            patch("aspin.__main__.warmup_transcribe", return_value=None),
            patch("aspin.__main__.set_utterance_handler"),
            patch("aspin.__main__.emit_mic"),
            patch("aspin.__main__.active_mic_label", return_value="test-mic (0)"),
            patch("aspin.__main__.run_once", side_effect=fake_run),
            patch.object(sys, "stdin", stdin),
            patch.object(sys, "stdout", stdout),
        ):
            serve()
        reset_stop()
        reset_listen_cancel()
        events = _parse_events(stdout.getvalue())
        # Allow worker thread to finish
        import time

        for _ in range(50):
            if any(e.get("op") == "command" and e.get("type") == "response" for e in events):
                break
            time.sleep(0.02)
            events = _parse_events(stdout.getvalue())
        self.assertEqual(["open notepad"], calls)
        cmd = next(e for e in events if e.get("type") == "response" and e.get("op") == "command")
        self.assertEqual("ok", cmd.get("status"))


if __name__ == "__main__":
    unittest.main()
