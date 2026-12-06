from __future__ import annotations

import threading
import time
import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin import tts


class TtsSpeakingFlagTests(unittest.TestCase):
    def setUp(self) -> None:
        tts.stop_speech()
        tts._engine = None  # noqa: SLF001
        tts._speaking = False  # noqa: SLF001
        tts._last_speech_end = 0.0  # noqa: SLF001

    def test_is_speaking_false_when_idle(self) -> None:
        self.assertFalse(tts.is_speaking())

    def test_is_speaking_true_while_blocking_speak(self) -> None:
        seen: list[bool] = []
        event = threading.Event()

        def fake_run_and_wait() -> None:
            seen.append(tts.is_speaking())
            event.set()
            time.sleep(0.05)

        engine = type(
            "Engine",
            (),
            {
                "say": lambda self, _text: None,
                "runAndWait": lambda self: fake_run_and_wait(),
                "stop": lambda self: None,
            },
        )()

        with patch("aspin.tts._tts", return_value=engine):
            thread = threading.Thread(
                target=tts.speak,
                args=(Config(speak_replies=True), "hello"),
                daemon=True,
            )
            thread.start()
            event.wait(timeout=1.0)
            thread.join(timeout=1.0)
        self.assertTrue(seen)
        self.assertTrue(seen[0])
        self.assertFalse(tts.is_speaking())

    def test_wait_mic_cooldown_blocks_while_speaking(self) -> None:
        from aspin.voice import MicSession

        session = MicSession()
        tts._speaking = True  # noqa: SLF001
        started = time.monotonic()

        def clear_speaking() -> None:
            time.sleep(0.12)
            tts._speaking = False  # noqa: SLF001

        threading.Thread(target=clear_speaking, daemon=True).start()
        with patch("aspin.tts.seconds_since_speech", return_value=float("inf")):
            session._wait_mic_cooldown(Config())
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.1)


if __name__ == "__main__":
    unittest.main()
