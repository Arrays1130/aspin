from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.apps import close_app_window
from aspin.config import Config
from aspin.executor import execute_action
from aspin.types import CloseWindow
from aspin.win32util import WindowInfo


class CloseSpotifyTests(unittest.TestCase):
    def test_close_spotify_uses_alt_f4_when_wm_close_fails(self) -> None:
        window = WindowInfo(
            hwnd=42,
            title="About You • Spotify",
            left=0,
            top=0,
            width=800,
            height=600,
            process_name="Spotify.exe",
        )
        with (
            patch("aspin.apps.find_app_window", return_value=window),
            patch("aspin.win32util.force_foreground", return_value=True),
            patch("aspin.win32util.close_window_hwnd", return_value=True),
            patch("aspin.win32util.hwnd_still_open", side_effect=[True, False]),
            patch("aspin.win32util.get_foreground_hwnd", return_value=42),
            patch("aspin.apps.foreground_matches_app", return_value=True),
            patch("aspin.apps.time.sleep"),
            patch("pyautogui.hotkey") as hotkey,
        ):
            ok, message, closed_app = close_app_window("spotify")
        self.assertTrue(ok)
        self.assertIn("closed", message)
        self.assertIn("tray", message.lower())
        self.assertEqual(closed_app, "spotify")
        hotkey.assert_called_once_with("alt", "f4")

    def test_close_spotify_skips_alt_f4_when_foreground_wrong(self) -> None:
        window = WindowInfo(
            hwnd=42,
            title="Spotify",
            left=0,
            top=0,
            width=800,
            height=600,
            process_name="Spotify.exe",
        )
        with (
            patch("aspin.apps.find_app_window", return_value=window),
            patch("aspin.win32util.force_foreground", return_value=True),
            patch("aspin.win32util.close_window_hwnd", return_value=True),
            patch("aspin.win32util.hwnd_still_open", return_value=True),
            patch("aspin.win32util.get_foreground_hwnd", return_value=99),
            patch("aspin.apps.foreground_matches_app", return_value=False),
            patch("aspin.apps.time.sleep"),
            patch("pyautogui.hotkey") as hotkey,
        ):
            ok, message, _closed = close_app_window("spotify")
        self.assertFalse(ok)
        hotkey.assert_not_called()
        self.assertIn("Hindi ma-close", message)

    def test_close_spotify_does_not_close_foreground_when_missing(self) -> None:
        with patch("aspin.apps.find_app_window", return_value=None):
            ok, message, _closed = close_app_window("spotify", allow_foreground=False)
        self.assertFalse(ok)
        self.assertIn("spotify", message.lower())

    def test_foreground_close_skips_cast_hud(self) -> None:
        with (
            patch("aspin.win32util.get_foreground_hwnd", return_value=100),
            patch("aspin.win32util.get_window_title", return_value="CAST"),
            patch("aspin.win32util._process_name_for_hwnd", return_value="Aspin.Desktop.exe"),
        ):
            ok, message, _closed = close_app_window(None, title="", allow_foreground=True)
        self.assertFalse(ok)
        self.assertIn("CAST", message)

    def test_execute_close_spotify(self) -> None:
        with patch(
            "aspin.executor.close_app_window",
            return_value=(True, "closed Spotify", "spotify"),
        ) as close:
            result = execute_action(Config(), CloseWindow(app="spotify"))
        close.assert_called_once_with("spotify", title=None, allow_foreground=False)
        self.assertEqual(result, "closed Spotify")


if __name__ == "__main__":
    unittest.main()
