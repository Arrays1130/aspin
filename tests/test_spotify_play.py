from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from aspin.config import Config
from aspin.exec_input import execute_press_keys
from aspin.planner import heuristic_plan
from aspin.session import get_session, reset_session
from aspin.types import PressKeys


class SpotifyPlayPlanTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_session()

    def test_play_song_title(self) -> None:
        plan = heuristic_plan("play espresso on spotify")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "play_spotify")
        self.assertEqual(plan.actions[0].query.lower(), "espresso")

    def test_vague_play_song_resumes_last(self) -> None:
        get_session().remember_spotify_query("About You")
        plan = heuristic_plan("play song")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "play_spotify")
        self.assertEqual(plan.actions[0].query, "About You")

    def test_vague_play_music_playpause_without_history(self) -> None:
        plan = heuristic_plan("play music")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "press_keys")
        self.assertEqual(plan.actions[0].keys, ["playpause"])

    def test_sunod_and_ibalik(self) -> None:
        get_session().remember_spotify_query("Espresso")
        nxt = heuristic_plan("sunod")
        prev = heuristic_plan("ibalik")
        self.assertEqual(nxt.actions[0].keys, ["nexttrack"])
        self.assertEqual(prev.actions[0].keys, ["prevtrack"])

    def test_pause_with_opened_spotify_context(self) -> None:
        get_session().remember_app("spotify")
        plan = heuristic_plan("pause")
        self.assertEqual(plan.actions[0].keys, ["playpause"])


class SpotifyMediaFocusTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_session()

    def test_media_key_focuses_spotify_when_query_known(self) -> None:
        get_session().remember_spotify_query("About You")
        with (
            patch("aspin.exec_input._focus_spotify_for_media") as focus,
            patch("aspin.win32util.press_virtual_key") as press,
        ):
            result = execute_press_keys(Config(), PressKeys(keys=["nexttrack"]))
        focus.assert_called_once()
        press.assert_called_once()
        self.assertIn("nexttrack", result)

    def test_volume_key_does_not_focus_spotify(self) -> None:
        get_session().remember_spotify_query("About You")
        with (
            patch("aspin.exec_input._focus_spotify_for_media") as focus,
            patch("aspin.win32util.press_virtual_key") as press,
        ):
            execute_press_keys(Config(), PressKeys(keys=["volumeup"]))
        focus.assert_not_called()
        press.assert_called_once()


class SpotifyPlayExecTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_session()

    def test_keyboard_fallback_when_uia_empty(self) -> None:
        from aspin.exec_spotify import execute_play_spotify

        with (
            patch("aspin.exec_spotify.spotify_focus", return_value=True),
            patch("aspin.exec_spotify.spotify_uri_search", return_value=[]),
            patch("aspin.exec_spotify.spotify_library_search", return_value=[]),
            patch("aspin.exec_spotify._spotify_keyboard_pick_first") as pick,
            patch("aspin.exec_spotify._spotify_playing", side_effect=[False, True]),
            patch("aspin.exec_spotify._emit_play_will_do"),
            patch("aspin.exec_spotify.set_focus_state"),
            patch("pyautogui.press"),
        ):
            result = execute_play_spotify(
                Config(), "espresso", mouse_duration=0.1, quiet_errors=True
            )
        pick.assert_called_once()
        self.assertIn("playing", result)
        self.assertIn("espresso", result.lower())

    def test_keyboard_fallback_miss_without_pause(self) -> None:
        from aspin.exec_spotify import execute_play_spotify

        with (
            patch("aspin.exec_spotify.spotify_focus", return_value=True),
            patch("aspin.exec_spotify.spotify_uri_search", return_value=[]),
            patch("aspin.exec_spotify.spotify_library_search", return_value=[]),
            patch("aspin.exec_spotify._spotify_keyboard_pick_first"),
            patch("aspin.exec_spotify._spotify_playing", return_value=False),
            patch("aspin.exec_spotify._emit_play_will_do"),
            patch("aspin.exec_spotify.set_focus_state"),
            patch("aspin.exec_spotify.emit_bilingual_error"),
            patch("pyautogui.press"),
        ):
            result = execute_play_spotify(
                Config(), "unknown song xyz", mouse_duration=0.1, quiet_errors=True
            )
        self.assertIn("play-miss", result)


if __name__ == "__main__":
    unittest.main()
