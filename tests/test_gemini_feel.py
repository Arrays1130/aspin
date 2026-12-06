from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.config import Config
from aspin.planner_intent import IntentRoute, _local_followup_plan, plan_from_route
from aspin.session import get_session, reset_session
from aspin.types import OpenApp, PlaySpotify, TypeText


class IntentRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_session()

    def test_plan_from_route_open_app(self) -> None:
        route = IntentRoute(intent="open_app", confidence=0.9, slots={"app": "notepad"})
        plan = plan_from_route(route, "buksan notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_low_confidence_clarifies(self) -> None:
        route = IntentRoute(
            intent="open_app",
            confidence=0.4,
            slots={},
            clarify="Aling app — Notepad o Chrome?",
        )
        plan = plan_from_route(route, "buksan yung")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.reason, "clarify")
        self.assertEqual(plan.actions[0].type, "ask_popup")
        self.assertIn("Aling app", plan.actions[0].message)

    def test_local_followup_hindi_chrome(self) -> None:
        plan = _local_followup_plan("hindi, chrome")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsInstance(plan.actions[0], OpenApp)
        self.assertEqual(plan.actions[0].app, "chrome")

    def test_local_followup_same_song(self) -> None:
        get_session().remember_spotify_query("About You")
        plan = _local_followup_plan("same lang")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsInstance(plan.actions[0], PlaySpotify)
        self.assertEqual(plan.actions[0].query, "About You")

    def test_pending_clarify_app_answer(self) -> None:
        get_session().set_pending_clarify("Aling app ang bubuksan?", "buksan")
        plan = _local_followup_plan("notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsInstance(plan.actions[0], OpenApp)

    def test_yung_una_picks_first_song(self) -> None:
        get_session().remember_spotify_query("About You")
        get_session().remember_choices(["About You", "Espresso"])
        plan = _local_followup_plan("yung una")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsInstance(plan.actions[0], PlaySpotify)
        self.assertEqual(plan.actions[0].query, "About You")

    def test_isa_pa_replays_search(self) -> None:
        get_session().last_search_query = "photos of dogs"
        plan = _local_followup_plan("isa pa")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "search_web")

    def test_plan_command_prefers_followup_over_heuristic(self) -> None:
        from aspin.planner import plan_command

        get_session().remember_spotify_query("About You")
        plan = plan_command(Config(), "same lang")
        self.assertEqual(plan.actions[0].type, "play_spotify")
        self.assertEqual(plan.actions[0].query, "About You")


class ArbitrationConfigTests(unittest.TestCase):
    def test_should_arbitrate_never(self) -> None:
        from aspin.planner_ollama import should_arbitrate
        from aspin.types import Plan

        plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        cfg = Config(planner_arbitration="never")
        self.assertFalse(should_arbitrate(cfg, plan, raw=None, cleaned="open notepad"))

    def test_high_confidence_skips_auto(self) -> None:
        from aspin.planner_ollama import heuristic_is_high_confidence, should_arbitrate
        from aspin.types import Plan

        plan = Plan(actions=[OpenApp(app="notepad")], reason="heuristic open", source="heuristic")
        self.assertTrue(heuristic_is_high_confidence(plan, raw=None, cleaned="open notepad"))
        cfg = Config(planner_arbitration="auto")
        self.assertFalse(should_arbitrate(cfg, plan, raw=None, cleaned="open notepad"))


class TimingHelperTests(unittest.TestCase):
    def test_stage_logs(self) -> None:
        from aspin.timing import stage

        with patch("aspin.timing.log") as logged:
            with stage("demo"):
                pass
        logged.assert_called()
        self.assertIn("timing demo=", logged.call_args[0][0])


class GoogleSearchDirectTests(unittest.TestCase):
    def test_search_google_opens_results_url(self) -> None:
        from aspin.executor import _search_google

        with (
            patch("aspin.executor.webbrowser.open") as opened,
            patch("aspin.executor._wait_for_titles", return_value=True),
            patch("aspin.executor._focus_browser", return_value=True),
            patch("aspin.executor._click_window_center"),
            patch("aspin.executor.time.sleep"),
        ):
            result = _search_google(Config(), "photos of dogs")
        opened.assert_called()
        url = opened.call_args[0][0]
        self.assertIn("google.com/search?q=", url)
        self.assertIn("photos", url)
        self.assertIn("searched", result)


class SpotifyUriFirstTests(unittest.TestCase):
    def test_clean_query_uri_first(self) -> None:
        from aspin.exec_spotify import _clean_spotify_query, execute_play_spotify

        self.assertTrue(_clean_spotify_query("About You"))
        self.assertFalse(_clean_spotify_query("???"))
        with (
            patch("aspin.exec_spotify.spotify_focus", return_value=True),
            patch("aspin.exec_spotify.spotify_uri_search", return_value=[(1, "About You", (0, 0, 10, 10))]) as uri,
            patch("aspin.exec_spotify.spotify_library_search") as lib,
            patch("aspin.exec_spotify.ambiguous_track_names", return_value=[]),
            patch("aspin.exec_spotify.find_ui_rect", return_value=(0, 0, 1, 1)),
            patch("aspin.exec_spotify._click_xy"),
            patch("aspin.exec_spotify._emit_play_will_do"),
            patch("aspin.exec_spotify.time.sleep"),
            patch("aspin.exec_spotify.set_focus_state"),
        ):
            result = execute_play_spotify(Config(), "About You", mouse_duration=0.1)
        uri.assert_called_once()
        lib.assert_not_called()
        self.assertIn("spotify playing", result)


if __name__ == "__main__":
    unittest.main()
