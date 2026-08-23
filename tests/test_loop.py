from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

from aspin.config import Config
from aspin.executor import execute_action
from aspin.loop import run_plan
from aspin.types import Caption, OpenApp, PlaySpotify, SearchWeb, TypeText


class LoopTests(unittest.TestCase):
    def test_retries_when_focus_verify_fails(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action", return_value="opened") as execute,
            patch("aspin.loop.app_visible", return_value=False),
            patch("aspin.loop.time.sleep"),
            patch("aspin.loop.speak"),
            patch("aspin.loop.show_caption"),
        ):
            results = run_plan(config, [OpenApp(app="notepad")], dry_run=False)
        self.assertEqual(execute.call_count, 2)
        self.assertTrue(any("retried" in item for item in results))

    def test_captions_skip_executor(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action") as execute,
            patch("aspin.loop.show_caption") as caption,
            patch("aspin.loop.speak"),
        ):
            results = run_plan(config, [Caption(text="SA KANYA NA")], dry_run=False)
        caption.assert_called_once()
        execute.assert_not_called()
        self.assertEqual(results, ["caption SA KANYA NA"])

    def test_fail_soft_skips_then_continues(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch(
                "aspin.loop.execute_action",
                side_effect=[RuntimeError("no focus"), RuntimeError("no focus"), "opened"],
            ) as execute,
            patch("aspin.loop.app_visible", return_value=True),
            patch("aspin.loop.time.sleep"),
            patch("aspin.loop.speak"),
            patch("aspin.loop.show_caption"),
            patch("aspin.loop._prepare_type"),
        ):
            results = run_plan(
                config,
                [TypeText(text="echo Hello world!", press_enter=True), OpenApp(app="notepad")],
                dry_run=False,
                fail_soft=True,
            )
        self.assertEqual(execute.call_count, 3)
        self.assertTrue(any(item.startswith("skip type_text") for item in results))
        self.assertIn("opened", results)

    def test_deadline_skips_remaining_actions(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action") as execute,
            patch("aspin.loop.speak"),
            patch("aspin.loop.show_caption"),
            patch("aspin.loop.emit"),
            patch("aspin.loop.log"),
        ):
            results = run_plan(
                config,
                [OpenApp(app="notepad")],
                dry_run=False,
                deadline=time.monotonic() - 1,
            )
        execute.assert_not_called()
        self.assertIn("timeout", results)


class ExecutorGuardTests(unittest.TestCase):
    def test_open_app_focuses_existing_window(self) -> None:
        with (
            patch("aspin.perceive.app_visible", return_value=True),
            patch("aspin.executor.focus_app_window", return_value=True) as focus,
            patch("aspin.executor.launch_app") as launch,
            patch("aspin.executor._click_window_center") as click,
        ):
            result = execute_action(Config(), OpenApp(app="terminal"))
        launch.assert_not_called()
        click.assert_not_called()
        focus.assert_called()
        self.assertIn("already open", result)

    def test_skips_unknown_app(self) -> None:
        result = execute_action(Config(), OpenApp(app="not-a-real-app-xyz"))
        self.assertIn("skipped unknown", result)
        import aspin.executor as executor

        executor._last_focus_ok = False
        with self.assertRaises(RuntimeError):
            execute_action(Config(), TypeText(text="echo Hello world!", press_enter=True))

    def test_youtube_search_opens_results_url(self) -> None:
        with (
            patch("aspin.executor.webbrowser.open") as open_web,
            patch("aspin.executor.time.sleep"),
            patch("aspin.executor.find_hwnd_by_title", return_value=1),
            patch("aspin.executor.force_foreground", return_value=True),
            patch("aspin.executor.focus_app_window", return_value=True),
            patch("aspin.executor._click_window_center"),
        ):
            result = execute_action(Config(), SearchWeb(query="yt:lo-fi beats"))
        self.assertIn("youtube", result)
        url = open_web.call_args.args[0]
        self.assertIn("youtube.com/results", url)
        self.assertIn("search_query=", url)

    def test_google_search_falls_back_to_url_without_focus(self) -> None:
        with (
            patch("aspin.executor.webbrowser.open") as open_web,
            patch("aspin.executor.time.sleep"),
            patch("aspin.executor.find_hwnd_by_title", return_value=None),
            patch("aspin.executor.force_foreground", return_value=False),
            patch("aspin.executor.focus_app_window", return_value=False),
            patch("aspin.executor._click_named", side_effect=RuntimeError("no uia")),
            patch("aspin.executor._click_window_center"),
        ):
            result = execute_action(Config(), SearchWeb(query="photos of dogs"))
        self.assertIn("searched", result)
        urls = [call.args[0] for call in open_web.call_args_list]
        self.assertTrue(any("google.com/search" in url for url in urls))

    def test_spawn_unknown_app_skipped(self) -> None:
        from aspin.types import SpawnWindow

        result = execute_action(Config(), SpawnWindow(app="not-a-real-app-xyz"))
        self.assertIn("skipped unknown", result)

    def test_moves_named_window_to_cursor(self) -> None:
        from aspin.types import MoveWindow
        from aspin.win32util import WindowInfo

        window = WindowInfo(
            hwnd=7,
            title="Spotify",
            left=100,
            top=80,
            width=800,
            height=600,
            process_name="Spotify.exe",
        )
        with (
            patch("aspin.executor.find_app_window", return_value=window),
            patch("aspin.executor.app_has_window", return_value=True),
            patch("aspin.executor.cursor_pos", return_value=(400, 300)),
            patch("aspin.executor.screen_size", return_value=(1920, 1080)),
            patch("aspin.executor.force_foreground", return_value=True),
            patch("aspin.executor.prepare_window_for_move"),
            patch("aspin.executor.time.sleep"),
            patch("aspin.executor._drag_window_with_cursor") as drag,
        ):
            result = execute_action(Config(), MoveWindow(where="cursor", app="spotify"))
        drag.assert_called_once()
        dragged_window, hwnd, grab_x, grab_y, dest_x, dest_y = drag.call_args.args
        self.assertIs(dragged_window, window)
        self.assertEqual(hwnd, 7)
        self.assertEqual((dest_x, dest_y), (400, 300))
        self.assertGreater(grab_x, window.left)
        self.assertGreater(grab_y, window.top)
        self.assertIn("moved Spotify", result)

    def test_move_terminal_does_not_launch_when_process_window_exists(self) -> None:
        from aspin.types import MoveWindow
        from aspin.win32util import WindowInfo

        window = WindowInfo(
            hwnd=9,
            title=r"C:\Users\PERSONAL\Projects\aspin",
            left=50,
            top=50,
            width=900,
            height=600,
            process_name="WindowsTerminal.exe",
            class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        )
        with (
            patch("aspin.executor.find_app_window", return_value=window),
            patch("aspin.executor.app_has_window", return_value=True),
            patch("aspin.executor.launch_app") as launch,
            patch("aspin.executor.cursor_pos", return_value=(400, 300)),
            patch("aspin.executor.screen_size", return_value=(1920, 1080)),
            patch("aspin.executor.force_foreground", return_value=True),
            patch("aspin.executor.prepare_window_for_move"),
            patch("aspin.executor.time.sleep"),
            patch("aspin.executor._drag_window_with_cursor"),
        ):
            result = execute_action(Config(), MoveWindow(where="cursor", app="terminal"))
        launch.assert_not_called()
        self.assertIn("moved", result)

    def test_play_spotify_double_clicks_matching_row(self) -> None:
        from aspin.executor import execute_action

        with (
            patch("aspin.executor.os.startfile"),
            patch("aspin.executor.focus_app_window", return_value=True),
            patch(
                "aspin.executor.find_matching_list_items",
                return_value=[("Back in Black", (10, 20, 210, 48))],
            ),
            patch("aspin.executor._click_xy") as click,
            patch("aspin.executor.find_ui_rect", return_value=(1, 1, 8, 8)),
            patch("aspin.executor.emit"),
            patch("aspin.executor.time.sleep"),
            patch("pyautogui.press") as press,
        ):
            result = execute_action(Config(), PlaySpotify(query="Back in Black"))
        click.assert_called_once()
        self.assertTrue(click.call_args.kwargs.get("double"))
        press.assert_not_called()
        self.assertEqual(result, "spotify Back in Black")

    def test_play_spotify_reports_miss(self) -> None:
        from aspin.executor import execute_action

        with (
            patch("aspin.executor.os.startfile"),
            patch("aspin.executor.focus_app_window", return_value=True),
            patch("aspin.executor.find_matching_list_items", return_value=[]),
            patch("aspin.executor.find_ui_rect", return_value=None),
            patch("aspin.executor.emit") as emit,
            patch("aspin.executor.log"),
            patch("aspin.executor.time.sleep"),
            patch("pyautogui.press"),
        ):
            result = execute_action(Config(), PlaySpotify(query="unknown song xyz"))
        self.assertIn("miss", result)
        emit.assert_any_call("error", text="Hindi ko nahanap ang 'unknown song xyz' sa Spotify.")


class SpotifyMatchTests(unittest.TestCase):
    def test_scores_song_over_section_headers(self) -> None:
        from aspin.perceive import score_track_name

        self.assertGreater(score_track_name("Back in Black", "back in black"), 90)
        self.assertEqual(score_track_name("Songs", "back in black"), 0)
        self.assertEqual(score_track_name("Playlists", "espresso"), 0)
        self.assertGreater(score_track_name("Espresso", "espresso"), 0)


if __name__ == "__main__":
    unittest.main()
