from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

from aspin.config import Config
from aspin.executor import execute_action
from aspin.loop import run_plan
from aspin.types import Caption, ClickAt, ClickUi, MoveWindow, OpenApp, PlaySpotify, SearchWeb, TypeText


class LoopTests(unittest.TestCase):
    def test_failure_hint_handles_click_and_move(self) -> None:
        from aspin.loop import _failure_hint

        self.assertIn("button", _failure_hint(ClickUi(name="OK")).lower())
        self.assertIn("click", _failure_hint(ClickAt(x=10, y=10)).lower())
        self.assertIn("window", _failure_hint(MoveWindow(app="notepad")).lower())

    def test_retries_when_focus_verify_fails(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action", return_value="opened") as execute,
            patch("aspin.loop.app_visible", return_value=False),
            patch("aspin.loop.app_process_running", return_value=False),
            patch("aspin.loop.ensure_app_focused", return_value=False) as focus,
            patch("aspin.loop.time.sleep"),
            patch("aspin.loop.speak_async"),
            patch("aspin.loop.show_caption"),
            patch("aspin.loop.emit_error"),
        ):
            run = run_plan(config, [OpenApp(app="notepad")], dry_run=False)
        # OpenApp verify fail: focus-only retry (no second launch/execute).
        self.assertEqual(execute.call_count, 1)
        focus.assert_called()
        self.assertFalse(run.ok)
        self.assertEqual(run.outcome, "verify_failed")
        self.assertTrue(any(item.startswith("verify-fail") for item in run.results))

    def test_captions_skip_executor(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action") as execute,
            patch("aspin.loop.show_caption") as caption,
            patch("aspin.loop.speak_async"),
        ):
            run = run_plan(config, [Caption(text="SA KANYA NA")], dry_run=False)
        caption.assert_called_once()
        execute.assert_not_called()
        self.assertTrue(run.ok)
        self.assertEqual(run.results, ["caption SA KANYA NA"])

    def test_ask_popup_speaks_even_in_always_listen(self) -> None:
        from aspin.types import AskPopup

        config = Config(always_listen=True, speak_replies=True)
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action") as execute,
            patch("aspin.loop.show_caption"),
            patch("aspin.loop.show_ask"),
            patch("aspin.loop.speak_async") as speak,
        ):
            run = run_plan(
                config,
                [AskPopup(title="CAST", message="RAM is short-term memory for open apps.")],
                dry_run=False,
            )
        execute.assert_not_called()
        speak.assert_called_once()
        self.assertTrue(run.ok)
        self.assertEqual(run.results, ["overlay ask"])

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
            patch("aspin.loop.speak_async"),
            patch("aspin.loop.show_caption"),
            patch("aspin.loop._prepare_type"),
        ):
            run = run_plan(
                config,
                [TypeText(text="echo Hello world!", press_enter=True), OpenApp(app="notepad")],
                dry_run=False,
                fail_soft=True,
            )
        self.assertEqual(execute.call_count, 3)
        self.assertFalse(run.ok)
        self.assertEqual(run.outcome, "partial")
        self.assertTrue(any(item.startswith("skip type_text") for item in run.results))
        self.assertIn("opened", run.results)

    def test_deadline_skips_remaining_actions(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action") as execute,
            patch("aspin.loop.speak_async"),
            patch("aspin.loop.show_caption"),
            patch("aspin.loop.emit"),
            patch("aspin.loop.log"),
        ):
            run = run_plan(
                config,
                [OpenApp(app="notepad")],
                dry_run=False,
                deadline=time.monotonic() - 1,
            )
        execute.assert_not_called()
        self.assertEqual(run.outcome, "timeout")
        self.assertIn("timeout", run.results)

    def test_verify_fail_open_app_after_retry(self) -> None:
        config = Config()
        with (
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop.execute_action", return_value="opened"),
            patch("aspin.loop.app_visible", return_value=False),
            patch("aspin.loop.app_process_running", return_value=False),
            patch("aspin.loop.time.sleep"),
            patch("aspin.bus.emit_bilingual_error") as emit_error,
            patch("aspin.loop.log"),
        ):
            run = run_plan(config, [OpenApp(app="notepad")], dry_run=False, fail_soft=True)
        self.assertEqual(run.outcome, "verify_failed")
        emit_error.assert_called()


class ExecutorGuardTests(unittest.TestCase):
    def test_open_app_focuses_existing_window(self) -> None:
        with (
            patch("aspin.exec_apps.app_visible", return_value=True),
            patch("aspin.exec_apps.ensure_app_focused", return_value=True) as focus,
            patch("aspin.executor.launch_app") as launch,
            patch("aspin.executor._click_window_center") as click,
        ):
            result = execute_action(Config(), OpenApp(app="terminal"))
        launch.assert_not_called()
        click.assert_not_called()
        focus.assert_called()
        self.assertIn("already open", result)

    def test_open_app_relaunches_when_existing_focus_fails(self) -> None:
        with (
            patch("aspin.exec_apps.app_visible", return_value=True),
            patch("aspin.exec_apps.ensure_app_focused", side_effect=[False, True]),
            patch("aspin.exec_apps.launch_app", return_value="notepad") as launch,
        ):
            result = execute_action(Config(), OpenApp(app="notepad"))
        launch.assert_called_once()
        self.assertIn("already open", result)

    def test_launches_unknown_app(self) -> None:
        from aspin.session import reset_session

        reset_session()
        with (
            patch("aspin.exec_apps.launch_app", return_value="not-a-real-app-xyz"),
            patch("aspin.exec_apps.ensure_app_focused", return_value=True),
            patch("aspin.exec_apps.app_visible", return_value=False),
        ):
            result = execute_action(Config(), OpenApp(app="not-a-real-app-xyz"))
        self.assertIn("opened not-a-real-app-xyz", result)
        import aspin.exec_focus as exec_focus
        import aspin.executor as executor

        reset_session()
        exec_focus._last_focus_ok = False
        exec_focus._last_app = None
        executor._last_focus_ok = False
        executor._last_app = None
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

    def test_spawn_unknown_app_launches(self) -> None:
        from aspin.types import SpawnWindow

        with patch("aspin.executor.launch_app", return_value="not-a-real-app-xyz"):
            result = execute_action(Config(), SpawnWindow(app="not-a-real-app-xyz"))
        self.assertIn("spawned not-a-real-app-xyz", result)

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
            patch("aspin.exec_spotify.spotify_focus", return_value=True),
            patch(
                "aspin.exec_spotify.spotify_uri_search",
                return_value=[(100, "Back in Black", (10, 20, 210, 48))],
            ) as uri_search,
            patch("aspin.exec_spotify.spotify_library_search") as lib_search,
            patch("aspin.exec_spotify._click_xy") as click,
            patch("aspin.exec_spotify.find_ui_rect", return_value=(1, 1, 8, 8)),
            patch("aspin.exec_spotify.emit"),
            patch("aspin.exec_spotify.time.sleep"),
            patch("pyautogui.press") as press,
        ):
            result = execute_action(Config(), PlaySpotify(query="Back in Black"))
        uri_search.assert_called_once()
        lib_search.assert_not_called()
        click.assert_called_once()
        self.assertTrue(click.call_args.kwargs.get("double"))
        press.assert_not_called()
        self.assertEqual(result, "spotify playing Back in Black")

    def test_play_spotify_uri_fallback_after_library_miss(self) -> None:
        from aspin.executor import execute_action

        with (
            patch("aspin.exec_spotify.spotify_focus", return_value=True),
            patch("aspin.exec_spotify.spotify_uri_search", return_value=[]),
            patch(
                "aspin.exec_spotify.spotify_library_search",
                return_value=[(100, "About You", (10, 20, 210, 48))],
            ) as lib_search,
            patch("aspin.exec_spotify._click_xy") as click,
            patch("aspin.exec_spotify.find_ui_rect", return_value=(1, 1, 8, 8)),
            patch("aspin.exec_spotify.emit"),
            patch("aspin.exec_spotify.time.sleep"),
            patch("pyautogui.press"),
        ):
            result = execute_action(Config(), PlaySpotify(query="about you"))
        lib_search.assert_called_once()
        click.assert_called_once()
        self.assertEqual(result, "spotify playing About You")

    def test_play_spotify_reports_miss(self) -> None:
        from aspin.executor import execute_action

        with (
            patch("aspin.exec_spotify.spotify_focus", return_value=True),
            patch("aspin.exec_spotify.spotify_library_search", return_value=[]),
            patch("aspin.exec_spotify.spotify_uri_search", return_value=[]),
            patch("aspin.exec_spotify.find_ui_rect", return_value=None),
            patch("aspin.exec_spotify.emit_bilingual_error") as emit_error,
            patch("aspin.exec_spotify.log"),
            patch("aspin.exec_spotify.time.sleep"),
            patch("pyautogui.press"),
        ):
            result = execute_action(Config(), PlaySpotify(query="unknown song xyz"))
        self.assertIn("play-miss", result)
        emit_error.assert_called()
        self.assertIn("unknown song xyz", emit_error.call_args.args[0])

    def test_verify_open_app_accepts_running_process(self) -> None:
        from aspin.loop import _verify

        with (
            patch("aspin.loop.app_visible", return_value=False),
            patch("aspin.loop.app_process_running", return_value=True),
        ):
            self.assertTrue(_verify(OpenApp(app="spotify")))
        with (
            patch("aspin.loop.app_visible", return_value=False),
            patch("aspin.loop.app_process_running", return_value=False),
        ):
            self.assertFalse(_verify(OpenApp(app="spotify")))

    def test_open_spotify_tray_skips_focus_wait(self) -> None:
        with (
            patch("aspin.exec_apps.app_visible", return_value=False),
            patch("aspin.exec_apps.app_process_running", return_value=True),
            patch("aspin.exec_apps.launch_app", return_value="spotify") as launch,
            patch("aspin.exec_apps.ensure_app_focused") as focus,
            patch("aspin.exec_apps._poll_open_ready", return_value=True),
        ):
            result = execute_action(Config(), OpenApp(app="spotify"))
        launch.assert_called_once()
        focus.assert_not_called()
        self.assertIn("opened spotify", result)
        self.assertIn("focused=False", result)

    def test_verify_play_spotify_requires_pause(self) -> None:
        from aspin.loop import _verify

        with (
            patch("aspin.loop.app_visible", return_value=True),
            patch("aspin.loop.find_ui_rect", return_value=None),
        ):
            self.assertFalse(_verify(PlaySpotify(query="x")))
        with (
            patch("aspin.loop.app_visible", return_value=True),
            patch("aspin.loop.find_ui_rect", return_value=(1, 1, 2, 2)),
        ):
            self.assertTrue(_verify(PlaySpotify(query="x")))

    def test_verify_play_spotify_soft_ok_when_playing(self) -> None:
        from aspin.loop import run_plan
        from aspin.types import PlaySpotify

        with (
            patch("aspin.loop.execute_action", return_value="spotify playing About You"),
            patch("aspin.loop._verify", return_value=False) as verify,
            patch("aspin.loop.configure_mouse"),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop._live_caption"),
            patch("aspin.loop.time.sleep"),
        ):
            result = run_plan(Config(), [PlaySpotify(query="about you")], fail_soft=True)
        self.assertTrue(result.ok)
        self.assertTrue(any("spotify playing" in item for item in result.results))
        verify.assert_not_called()

    def test_emit_error_includes_code_and_hint(self) -> None:
        from aspin.bus import emit_error
        from aspin.ui_events import EngineError

        with patch("aspin.bus.emit_ui") as emit_ui:
            emit_error("fail", code="focus_fail", hint="Focus the window.")
        emit_ui.assert_called_once()
        event = emit_ui.call_args.args[0]
        self.assertIsInstance(event, EngineError)
        self.assertEqual(event.code, "focus_fail")
        self.assertEqual(event.hint, "Focus the window.")

    def test_close_window_falls_back_to_title(self) -> None:
        from aspin.executor import execute_action
        from aspin.types import CloseWindow

        with patch(
            "aspin.executor.close_app_window",
            return_value=(True, "closed Settings", None),
        ) as close:
            result = execute_action(Config(), CloseWindow(title="Settings"))
        close.assert_called_once_with(None, title="Settings", allow_foreground=False)
        self.assertIn("Settings", result)


class SpotifyMatchTests(unittest.TestCase):
    def test_scores_song_over_section_headers(self) -> None:
        from aspin.perceive import score_track_name

        self.assertGreater(score_track_name("Back in Black", "back in black"), 90)
        self.assertEqual(score_track_name("Songs", "back in black"), 0)
        self.assertEqual(score_track_name("Playlists", "espresso"), 0)
        self.assertGreater(score_track_name("Espresso", "espresso"), 0)
        # About You must not be skipped by "about" chrome filter.
        self.assertGreater(score_track_name("About You", "about you"), 90)
        # Fuzzy token coverage ≥0.6 still scores.
        self.assertGreaterEqual(score_track_name("About You - The 1975", "about you"), 18)

    def test_ambiguous_track_names_within_margin(self) -> None:
        from aspin.perceive import ambiguous_track_names

        box = (0, 0, 100, 20)
        scored = [
            (50, "About You", box),
            (45, "About You (Live)", box),
            (10, "Something Else", box),
        ]
        names = ambiguous_track_names(scored, margin=10)
        self.assertIsNotNone(names)
        assert names is not None
        self.assertEqual(len(names), 2)
        self.assertIn("About You", names[0])
        clear = ambiguous_track_names(
            [(80, "Back in Black", box), (40, "Black", box)],
            margin=10,
        )
        self.assertIsNone(clear)

    def test_close_window_remembers_app(self) -> None:
        from aspin.session import get_session, reset_session
        from aspin.types import CloseWindow

        reset_session()
        with patch(
            "aspin.executor.close_app_window",
            return_value=(True, "closed notepad", "notepad"),
        ):
            execute_action(Config(), CloseWindow(app="notepad"))
        self.assertEqual(get_session().last_closed_app, "notepad")

    def test_open_app_verify_focus_only_retry(self) -> None:
        from aspin.loop import run_plan
        from aspin.types import OpenApp

        calls = {"launch": 0, "focus": 0}

        def fake_execute(config, action):
            return f"opened {action.app} (focused=False)"

        def fake_verify(action):
            # Fail first verify, succeed after focus retry.
            if calls["focus"] == 0:
                return False
            return True

        def fake_focus(app, config):
            calls["focus"] += 1
            return True

        with (
            patch("aspin.loop.execute_action", side_effect=fake_execute),
            patch("aspin.loop._verify", side_effect=fake_verify),
            patch("aspin.loop.ensure_app_focused", side_effect=fake_focus),
            patch("aspin.loop.take_screenshot"),
            patch("aspin.loop._live_caption"),
            patch("aspin.loop.emit_error"),
            patch("aspin.loop.configure_mouse"),
        ):
            result = run_plan(Config(always_listen=True), [OpenApp(app="notepad")], fail_soft=True)
        self.assertEqual(calls["focus"], 1)
        self.assertTrue(any("verify-retry" in row for row in result.results))


if __name__ == "__main__":
    unittest.main()
