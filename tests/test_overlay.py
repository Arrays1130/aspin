from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.choreography import RAM_MESSAGE
from aspin.overlay import show_ask, show_caption


class OverlayTests(unittest.TestCase):
    def test_ask_emits_orange_overlay(self) -> None:
        with patch("aspin.overlay.emit") as emit:
            show_ask("CAST", RAM_MESSAGE)
        emit.assert_called_once()
        self.assertEqual(emit.call_args.args[0], "overlay")
        kwargs = emit.call_args.kwargs
        self.assertEqual(kwargs["color"], "orange")
        self.assertEqual(kwargs["title"], "CAST")
        self.assertIn("Random Access Memory", kwargs["message"])

    def test_caption_emits_and_sleeps(self) -> None:
        with patch("aspin.overlay.emit") as emit, patch("aspin.overlay.time.sleep") as sleep:
            show_caption("SA KANYA NA", 1.5)
        emit.assert_called_once()
        self.assertEqual(emit.call_args.args[0], "caption")
        self.assertEqual(emit.call_args.kwargs["text"], "SA KANYA NA")
        sleep.assert_called_once()


if __name__ == "__main__":
    unittest.main()
