from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from aspin.config import Config
from aspin.executor import _type_with_sounds, execute_action
from aspin.types import TypeText


class KeySoundTests(unittest.TestCase):
    def test_builds_wav_file(self) -> None:
        from aspin.keysound import _wav_path

        path = _wav_path("key")
        data = path.read_bytes()
        self.assertGreater(len(data), 44)
        self.assertTrue(data.startswith(b"RIFF"))

    def test_play_uses_sounddevice(self) -> None:
        from aspin.keysound import play_key_click

        with patch("aspin.keysound._play_sounddevice", return_value="Speakers") as play:
            play_key_click("key")
        play.assert_called_once()

    def test_play_falls_back_to_winsound(self) -> None:
        from aspin.keysound import play_key_click

        mock_ws = MagicMock()
        mock_ws.SND_FILENAME = 0x20000
        mock_ws.SND_ASYNC = 0x1
        mock_ws.SND_NODEFAULT = 0x2
        with (
            patch("aspin.keysound._play_sounddevice", side_effect=RuntimeError("no out")),
            patch.dict("sys.modules", {"winsound": mock_ws}),
        ):
            play_key_click("key")
        mock_ws.PlaySound.assert_called()
        path, flags = mock_ws.PlaySound.call_args.args
        self.assertTrue(str(path).endswith("aspin-key-hp-key.wav"))
        self.assertTrue(flags & mock_ws.SND_ASYNC)

    def test_mechanical_click_is_audible(self) -> None:
        from aspin.keysound import _click_samples

        samples = _click_samples("key")
        peak = float(np.max(np.abs(samples)))
        self.assertGreater(peak, 0.7)
        self.assertGreater(float(np.mean(np.abs(samples[:400]))), 0.02)

    def test_types_one_click_per_character(self) -> None:
        with (
            patch("aspin.keysound.play_key_click") as click,
            patch("pyautogui.write") as write,
            patch("pyautogui.press") as press,
            patch("aspin.executor.time.sleep"),
        ):
            _type_with_sounds("ab", press_enter=True, config=Config(key_sounds=True, type_interval=0.03))
        self.assertEqual(click.call_count, 3)
        self.assertEqual(click.call_args_list[0].args[0], "key")
        self.assertEqual(click.call_args_list[1].args[0], "key")
        self.assertEqual(click.call_args_list[2].args[0], "enter")
        self.assertEqual(write.call_count, 2)
        press.assert_called_with("enter")

    def test_key_sounds_can_be_disabled(self) -> None:
        with (
            patch("aspin.keysound.play_key_click") as click,
            patch("pyautogui.write"),
            patch("pyautogui.press"),
            patch("aspin.executor.time.sleep"),
        ):
            _type_with_sounds("hi", press_enter=False, config=Config(key_sounds=False))
        click.assert_not_called()

    def test_execute_action_types_when_focused(self) -> None:
        import aspin.executor as executor

        executor._last_focus_ok = True
        executor._last_app = None
        with patch("aspin.executor._type_with_sounds") as typed:
            result = execute_action(Config(), TypeText(text="hello", press_enter=False))
        typed.assert_called_once()
        self.assertIn("typed 5 chars", result)
        executor._last_focus_ok = False
        executor._last_app = None


if __name__ == "__main__":
    unittest.main()
