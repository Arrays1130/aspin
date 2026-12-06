from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.planner import heuristic_plan, plan_preview
from aspin.types import AskPopup, OpenApp, TypeText, Wait


class HeuristicPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        from aspin import planner
        from aspin.session import reset_session

        reset_session()
        planner._LAST_PLAN = None
        planner._LAST_SUCCESS_PLAN = None
        planner._MUSIC_CONTEXT = False
        vis = patch("aspin.planner.app_visible", return_value=False)
        vis.start()
        self.addCleanup(vis.stop)

    def test_open_terminal_hello_world(self) -> None:
        plan = heuristic_plan("open terminal and type Hello world!")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(len(plan.actions), 3)
        self.assertIsInstance(plan.actions[0], OpenApp)
        self.assertEqual(plan.actions[0].app, "terminal")
        self.assertIsInstance(plan.actions[1], Wait)
        self.assertIsInstance(plan.actions[2], TypeText)
        self.assertEqual(plan.actions[2].text, "echo Hello world!")
        self.assertTrue(plan.actions[2].press_enter)

    def test_open_notepad_type(self) -> None:
        plan = heuristic_plan("open notepad and type hello from aspin")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "notepad")
        self.assertEqual(plan.actions[2].text, "hello from aspin")
        self.assertFalse(plan.actions[2].press_enter)

    def test_tagalog_open_type(self) -> None:
        plan = heuristic_plan("buksan ang terminal at i-type Hello world!")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "terminal")
        self.assertEqual(plan.actions[2].text, "echo Hello world!")

    def test_spoken_tagalog_open_type(self) -> None:
        plan = heuristic_plan("buksan mo yung terminal at i-type Hello world")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "terminal")
        self.assertEqual(plan.actions[2].text, "echo Hello world!")

    def test_ram_question_popup(self) -> None:
        plan = heuristic_plan("ano ang RAM?")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(len(plan.actions), 1)
        self.assertIsInstance(plan.actions[0], AskPopup)
        self.assertIn("Random Access Memory", plan.actions[0].message)

    def test_president_question_popup(self) -> None:
        from aspin.choreography import PRESIDENT_MESSAGE

        plan = heuristic_plan("sino ang president ng pilipinas")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(len(plan.actions), 1)
        self.assertIsInstance(plan.actions[0], AskPopup)
        self.assertEqual(plan.actions[0].message, PRESIDENT_MESSAGE)

    def test_google_search(self) -> None:
        plan = heuristic_plan("search photos of dogs on google")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "search_web")
        self.assertEqual(plan.actions[0].query, "photos of dogs")

    def test_spotify_play(self) -> None:
        plan = heuristic_plan("play back in black on spotify")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "play_spotify")

    def test_open_spotify_then_play_title(self) -> None:
        plan = heuristic_plan("open spotify, play about you")
        self.assertIsNotNone(plan)
        assert plan is not None
        types = [a.type for a in plan.actions]
        self.assertIn("open_app", types)
        self.assertIn("play_spotify", types)
        open_apps = [a.app for a in plan.actions if a.type == "open_app"]
        self.assertEqual(open_apps, ["spotify"])
        queries = [a.query for a in plan.actions if a.type == "play_spotify"]
        self.assertEqual(len(queries), 1)
        self.assertIn("about you", queries[0].lower())

    def test_open_spotify_then_song_title(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import OpenApp, Plan

        remember_plan(Plan(actions=[OpenApp(app="spotify")], source="heuristic"))
        # Bare ambient titles must not auto-play — require an explicit play verb.
        for title in ("back in black", "yung die with a smile", "espresso"):
            plan = heuristic_plan(title)
            self.assertTrue(
                plan is None or not plan.actions or plan.actions[0].type != "play_spotify",
                title,
            )
        for phrase in ("play back in black", "patugtog espresso", "play die with a smile"):
            plan = heuristic_plan(phrase)
            self.assertIsNotNone(plan, phrase)
            assert plan is not None
            self.assertEqual(plan.actions[0].type, "play_spotify", phrase)

    def test_song_title_without_spotify_context_is_not_play(self) -> None:
        plan = heuristic_plan("back in black")
        self.assertTrue(plan is None or plan.actions[0].type != "play_spotify")

    def test_spotify_then_question_is_not_a_song(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import OpenApp, Plan

        remember_plan(Plan(actions=[OpenApp(app="spotify")], source="heuristic"))
        plan = heuristic_plan("ano ang ram")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "ask_popup")

    def test_tile_windows(self) -> None:
        plan = heuristic_plan("ilapit mo yung windows")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "tile_windows")

    def test_move_spotify_to_cursor(self) -> None:
        for phrase in (
            "move Spotify here",
            "I want you to move spotify here",
            "ilipat mo yung spotify dito",
            "ilagay mo yung spotify sa cursor",
            "i-move mo yung spotify kung saan naka tutok yung cursor ko",
            "e-move yung spotify kung saan naka tutok yung cursor",
        ):
            plan = heuristic_plan(phrase)
            self.assertIsNotNone(plan, phrase)
            assert plan is not None
            self.assertEqual(plan.actions[0].type, "move_window", phrase)
            self.assertEqual(plan.actions[0].where, "cursor", phrase)
            self.assertEqual(plan.actions[0].app, "spotify", phrase)

    def test_move_notepad_to_cursor(self) -> None:
        for phrase in (
            "move notepad here",
            "CAST move notepad here",
            "ilipat mo yung notepad dito",
            "move notepad kung saan naka tutok ang cursor ko",
            "e-move yung notepad kung saan naka tutuk yung cursor",
        ):
            plan = heuristic_plan(phrase)
            self.assertIsNotNone(plan, phrase)
            assert plan is not None
            self.assertEqual(plan.actions[0].type, "move_window", phrase)
            self.assertEqual(plan.actions[0].where, "cursor", phrase)
            self.assertEqual(plan.actions[0].app, "notepad", phrase)

    def test_open_spotify_then_move_here(self) -> None:
        plan = heuristic_plan("open spotify tapos ilipat mo dito")
        self.assertIsNotNone(plan)
        assert plan is not None
        types = [action.type for action in plan.actions]
        self.assertIn("open_app", types)
        self.assertIn("move_window", types)
        move = next(action for action in plan.actions if action.type == "move_window")
        self.assertEqual(move.where, "cursor")
        self.assertEqual(move.app, "spotify")

    def test_followup_move_here_uses_last_app(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import PlaySpotify, Plan

        remember_plan(Plan(actions=[PlaySpotify(query="sagip")], source="heuristic"))
        plan = heuristic_plan("ilipat mo dito")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "move_window")
        self.assertEqual(plan.actions[0].where, "cursor")
        self.assertEqual(plan.actions[0].app, "spotify")

    def test_move_terminal_to_cursor_taglish(self) -> None:
        plan = heuristic_plan("e-move yung terminal kung saan naka tutok yung cursor")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "move_window")
        self.assertEqual(plan.actions[0].where, "cursor")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_mufre_terminal_followup_moves_not_opens(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import OpenApp, Plan

        remember_plan(Plan(actions=[OpenApp(app="terminal")], source="heuristic"))
        plan = heuristic_plan("mufre terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "move_window")
        self.assertEqual(plan.actions[0].where, "cursor")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_cast_terminal_still_opens(self) -> None:
        plan = heuristic_plan("CAST terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_open_terminal_still_opens(self) -> None:
        plan = heuristic_plan("open terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_maximize_terminal(self) -> None:
        plan = heuristic_plan("i-full screen yung terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "move_window")
        self.assertEqual(plan.actions[0].where, "maximize")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_minimize_terminal(self) -> None:
        plan = heuristic_plan("i-minimize terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].where, "minimize")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_snap_terminal_left(self) -> None:
        plan = heuristic_plan("snap left terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].where, "left")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_click_dito(self) -> None:
        plan = heuristic_plan("click dito")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "click_at")
        self.assertTrue(plan.actions[0].at_cursor)

    def test_pindutin_dito(self) -> None:
        plan = heuristic_plan("pindutin dito")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "click_at")

    def test_ulitin_replays_last_success(self) -> None:
        from aspin.planner import remember_success
        from aspin.types import MoveWindow, Plan

        remember_success(
            Plan(actions=[MoveWindow(where="cursor", app="terminal")], source="heuristic")
        )
        plan = heuristic_plan("ulitin")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.reason, "repeat")
        self.assertEqual(plan.actions[0].type, "move_window")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_focus_terminal(self) -> None:
        plan = heuristic_plan("focus terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "focus_app")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_close_spotify(self) -> None:
        plan = heuristic_plan("close spotify")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "close_window")
        self.assertEqual(plan.actions[0].app, "spotify")

    def test_close_notepad(self) -> None:
        plan = heuristic_plan("close notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "close_window")
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_close_unknown_emits_title(self) -> None:
        with patch("aspin.planner.get_any_spec", return_value=None), patch(
            "aspin.planner.get_spec", return_value=None
        ), patch("aspin.planner.normalize_app", side_effect=lambda name: name.lower()):
            plan = heuristic_plan("close TotallyFakeAppXYZ")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "close_window")
        self.assertEqual(plan.actions[0].app, "")
        self.assertEqual(plan.actions[0].title, "TotallyFakeAppXYZ")

    def test_close_pronoun_uses_last_app(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import Plan

        remember_plan(Plan(actions=[OpenApp(app="notepad")], source="heuristic"))
        plan = heuristic_plan("close it")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "close_window")
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_scroll_down(self) -> None:
        plan = heuristic_plan("scroll down")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "scroll")
        self.assertEqual(plan.actions[0].direction, "down")

    def test_paste(self) -> None:
        plan = heuristic_plan("paste")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "press_keys")
        self.assertEqual(plan.actions[0].keys, ["ctrl", "v"])

    def test_undo_move(self) -> None:
        plan = heuristic_plan("ibalik yung window")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].where, "restore")

    def test_mute(self) -> None:
        plan = heuristic_plan("mute")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].keys, ["volumemute"])

    def test_video_demo_phrases(self) -> None:
        from aspin.choreography import PRESIDENT_MESSAGE, RAM_MESSAGE
        from aspin.safety import review_plan
        from aspin.types import AskPopup, Caption, PlaySpotify, TypeText

        for phrase in ("CAST demo", "Aspin demo", "gawin mo yung demo", "video demo", "aspen demo", "do the demo", "like the video"):
            plan = heuristic_plan(phrase)
            self.assertIsNotNone(plan)
            assert plan is not None
            self.assertEqual(plan.reason, "video-demo")
            self.assertIsNotNone(review_plan(phrase, plan))
            self.assertIsInstance(plan.actions[0], Caption)
            self.assertEqual(plan.actions[0].text, "SA KANYA NA")
            captions = [a.text for a in plan.actions if isinstance(a, Caption)]
            self.assertEqual(
                captions,
                [
                    "SA KANYA NA",
                    "EVERYTHING HAPPENS ON DEVICE",
                    "SIYANG UTUSAN NA",
                    "CAN ASK IT",
                    "Sino ang president ng Pilipinas?",
                    "Ano ang RAM?",
                    "Ano ang black hole?",
                    "AND THEN NILALAPIT",
                    "NAG SPAWN",
                ],
            )
            typed = next(a for a in plan.actions if isinstance(a, TypeText))
            self.assertEqual(typed.text, "echo Hello world!")
            spotify = next(a for a in plan.actions if isinstance(a, PlaySpotify))
            self.assertEqual(spotify.query, "Back in Black")
            asks = [a for a in plan.actions if isinstance(a, AskPopup)]
            self.assertEqual(len(asks), 3)
            self.assertEqual(asks[0].message, PRESIDENT_MESSAGE)
            self.assertEqual(asks[1].message, RAM_MESSAGE)
            self.assertIn("black hole", asks[2].message.lower())

    def test_multi_intent_google_spotify_tile(self) -> None:
        plan = heuristic_plan(
            "buksan google at spotify tapos patugtog back in black tapos ilapit"
        )
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.reason, "multi-intent")
        types = [action.type for action in plan.actions]
        self.assertIn("open_app", types)
        self.assertIn("play_spotify", types)
        self.assertIn("tile_windows", types)
        apps = [action.app for action in plan.actions if action.type == "open_app"]
        self.assertEqual(apps, ["browser", "spotify"])

    def test_does_not_split_open_and_type(self) -> None:
        plan = heuristic_plan("open terminal and type Hello world!")
        assert plan is not None
        self.assertEqual(plan.reason, "heuristic open+type")
        self.assertEqual(len(plan.actions), 3)

    def test_type_hello_world_in_terminal_with_wake_word(self) -> None:
        plan = heuristic_plan("CAST type hello world in terminal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "terminal")
        self.assertEqual(plan.actions[2].text, "echo Hello world!")

    def test_whisper_pillow_world_still_opens_terminal(self) -> None:
        plan = heuristic_plan("CAST pillow world in hormonal")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "terminal")
        self.assertEqual(plan.actions[2].text, "echo Hello world!")

    def test_preview_lists_actions(self) -> None:
        plan = heuristic_plan("open notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        preview = plan_preview(plan)
        self.assertIn("open_app", preview)

    def test_bare_app_name_opens(self) -> None:
        plan = heuristic_plan("notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_repeated_open_notepad_still_plans(self) -> None:
        plan = heuristic_plan("CAST Open Notepad. CAST Open Notepad. CAST Open Notepad.")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_open_arbitrary_start_menu_name(self) -> None:
        plan = heuristic_plan("open visual studio")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertIn("visual studio", plan.actions[0].app.lower())

    def test_open_spotify_whisper_butify(self) -> None:
        plan = heuristic_plan("Aspen opens butify")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "spotify")

    def test_open_terminal_and_notepad_hello_world(self) -> None:
        plan = heuristic_plan("Open terminal notepad hello world")
        self.assertIsNotNone(plan)
        assert plan is not None
        apps = [a.app for a in plan.actions if a.type == "open_app"]
        self.assertIn("terminal", apps)
        typed = [a.text for a in plan.actions if a.type == "type_text"]
        self.assertEqual(typed, ["echo Hello world!"])

    def test_open_notepad_hello_world_types(self) -> None:
        plan = heuristic_plan("open notepad hello world")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIn("open_app", [a.type for a in plan.actions])
        typed = [a for a in plan.actions if a.type == "type_text"]
        self.assertEqual(len(typed), 1)
        self.assertIn("hello world", typed[0].text.lower())
        self.assertFalse(typed[0].press_enter)

    def test_isulat_sa_notepad(self) -> None:
        plan = heuristic_plan("isulat hello world sa notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "notepad")
        typed = [a for a in plan.actions if a.type == "type_text"]
        self.assertTrue(typed)
        self.assertIn("hello world", typed[0].text.lower())

    def test_play_a_song(self) -> None:
        plan = heuristic_plan("Play a song sagip by January")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "play_spotify")
        self.assertIn("sagip", plan.actions[0].query.lower())

    def test_look_up_search(self) -> None:
        plan = heuristic_plan("look up photos of dogs")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "search_web")
        self.assertEqual(plan.actions[0].query, "photos of dogs")

    def test_open_calculator_and_youtube(self) -> None:
        calc = heuristic_plan("open calculator")
        assert calc is not None
        self.assertEqual(calc.actions[0].app, "calculator")
        yt = heuristic_plan("open youtube")
        assert yt is not None
        self.assertEqual(yt.actions[0].app, "youtube")

    def test_youtube_search_plan(self) -> None:
        plan = heuristic_plan("search YouTube for lo-fi beats")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "search_web")
        self.assertEqual(plan.actions[0].query, "yt:lo-fi beats")
        self.assertEqual(plan.source, "heuristic")
        suffix = heuristic_plan("search cats on youtube")
        assert suffix is not None
        self.assertEqual(suffix.actions[0].query, "yt:cats")

    def test_type_in_notepad_taglish(self) -> None:
        plan = heuristic_plan("type hello from aspin sa notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "notepad")
        self.assertEqual(plan.actions[2].text, "hello from aspin")

    def test_open_file_explorer_and_office(self) -> None:
        explorer = heuristic_plan("open file explorer")
        assert explorer is not None
        self.assertEqual(explorer.actions[0].app, "explorer")
        word = heuristic_plan("open microsoft word")
        assert word is not None
        self.assertEqual(word.actions[0].app, "word")
        excel = heuristic_plan("open excel")
        assert excel is not None
        self.assertEqual(excel.actions[0].app, "excel")

    def test_open_outlook_and_photos(self) -> None:
        mail = heuristic_plan("open outlook")
        assert mail is not None
        self.assertEqual(mail.actions[0].app, "outlook")
        alias = heuristic_plan("open mail")
        assert alias is not None
        self.assertEqual(alias.actions[0].app, "outlook")
        photos = heuristic_plan("open photos")
        assert photos is not None
        self.assertEqual(photos.actions[0].app, "photos")
        larawan = heuristic_plan("buksan ang larawan")
        assert larawan is not None
        self.assertEqual(larawan.actions[0].app, "photos")

    def test_unknown_app_is_planned(self) -> None:
        plan = heuristic_plan("open totally-unknown-app-xyz")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "totally-unknown-app-xyz")

    def test_open_pekines_resolves_notepad(self) -> None:
        plan = heuristic_plan("open pekines")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_open_resolves_dynamic_catalog(self) -> None:
        from aspin.apps import DynamicAppEntry

        fake = DynamicAppEntry(
            name="Figma",
            title_fragments=("Figma",),
            launch_target=r"C:\fake\Figma.lnk",
        )
        with (
            patch("aspin.planner_heuristic.resolve_spoken_app", return_value="Figma"),
            patch("aspin.planner.get_any_spec", return_value=fake),
        ):
            plan = heuristic_plan("open Figma")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "Figma")

    def test_followup_click_that(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import PlaySpotify, Plan

        remember_plan(Plan(actions=[PlaySpotify(query="sagip")], source="heuristic"))
        plan = heuristic_plan("click that")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "click_ui")
        self.assertEqual(plan.actions[0].name, "Play")

    def test_followup_type_in_last_app(self) -> None:
        from aspin.planner import remember_plan
        from aspin.session import get_session, reset_session
        from aspin.types import OpenApp, Plan, Wait

        reset_session()
        get_session().engage(90.0)
        remember_plan(
            Plan(actions=[OpenApp(app="notepad"), Wait(seconds=1.2)], source="heuristic")
        )
        get_session().remember_app("notepad")
        with patch("aspin.planner.app_visible", return_value=True):
            plan = heuristic_plan("type hello from aspin")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].app, "notepad")
        self.assertIn(plan.actions[0].type, {"open_app", "focus_app"})
        self.assertEqual(plan.actions[-1].text, "hello from aspin")
        self.assertEqual(plan.actions[-1].type, "type_text")

    def test_followup_type_hello_world_after_open_terminal(self) -> None:
        from aspin.config import Config
        from aspin.planner import plan_command, remember_plan, remember_success
        from aspin.session import get_session, reset_session
        from aspin.types import OpenApp, Plan

        reset_session()
        get_session().engage(90.0)
        open_plan = Plan(actions=[OpenApp(app="terminal")], reason="heuristic open", source="heuristic")
        remember_plan(open_plan)
        remember_success(open_plan)
        get_session().remember_app("terminal")
        with patch("aspin.perceive.app_visible", return_value=True), patch(
            "aspin.planner.app_visible", return_value=True
        ):
            plan = plan_command(Config(), "type hello world")
        self.assertTrue(plan.actions)
        self.assertEqual(plan.actions[-1].type, "type_text")
        self.assertIn("hello world", plan.actions[-1].text.lower())
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_followup_input_hello_world_reuses_terminal(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import OpenApp, Plan

        remember_plan(Plan(actions=[OpenApp(app="terminal")], source="heuristic"))
        with patch("aspin.planner.app_visible", return_value=True):
            plan = heuristic_plan("input hello world")
        self.assertIsNotNone(plan)
        assert plan is not None
        types = [action.type for action in plan.actions]
        self.assertIn("type_text", types)
        self.assertIn(plan.actions[0].type, {"open_app", "focus_app"})
        self.assertEqual(plan.actions[0].app, "terminal")
        self.assertIn("hello world", plan.actions[-1].text.lower())
        self.assertEqual(plan.actions[0].app, "terminal")
        self.assertEqual(plan.actions[-1].type, "type_text")
        self.assertEqual(plan.actions[-1].text, "echo Hello world!")

    def test_open_spotify_skips_ollama_available(self) -> None:
        import os

        from aspin.config import Config
        from aspin.planner import plan_command

        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.planner.ollama_available") as available,
            patch("aspin.planner.chat_json") as chat,
        ):
            plan = plan_command(Config(), "open spotify")
        available.assert_not_called()
        chat.assert_not_called()
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "spotify")

    def test_skip_ollama_env_returns_clarify_without_llm(self) -> None:
        import os
        from unittest.mock import patch

        from aspin.config import Config
        from aspin.planner import plan_command

        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}),
            patch("aspin.planner.chat_json") as chat,
            patch("aspin.planner.ollama_available") as available,
        ):
            plan = plan_command(Config(), "do a mysterious desktop thing please")
        chat.assert_not_called()
        available.assert_not_called()
        self.assertEqual(plan.actions[0].type, "ask_popup")
        self.assertIn("Ano ba talaga gusto", plan.actions[0].message)
        self.assertEqual(plan.source, "heuristic")

    def test_ollama_fallback_mocked(self) -> None:
        import os
        from unittest.mock import patch

        from aspin.config import Config
        from aspin.planner import plan_command

        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.planner.ollama_available", return_value=True),
            patch("aspin.planner_ollama.describe_desktop", return_value="Visible windows:\n- Notepad"),
            patch(
                "aspin.planner_ollama.describe_foreground_ui",
                return_value="Foreground: Notepad\nControls:\n- Button:Close",
            ),
            patch(
                "aspin.planner.chat_json",
                return_value={
                    "actions": [{"type": "open_app", "app": "notepad"}],
                    "reason": "open notepad",
                },
            ) as chat,
        ):
            plan = plan_command(Config(), "do a mysterious desktop thing please")
        chat.assert_called_once()
        user_prompt = chat.call_args.args[2]
        self.assertIn("do a mysterious desktop thing", user_prompt.lower())
        self.assertIn("Visible windows", user_prompt)
        self.assertIn("Foreground: Notepad", user_prompt)
        self.assertEqual(plan.source, "ollama")
        self.assertEqual(plan.actions[0].app, "notepad")
        self.assertIn("plan via ollama", plan_preview(plan))

    def test_ollama_keeps_unknown_app_open(self) -> None:
        import os
        from unittest.mock import patch

        from aspin.config import Config
        from aspin.planner import plan_command

        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.planner.ollama_available", return_value=True),
            patch("aspin.planner_ollama.describe_desktop", return_value="(no visible windows)"),
            patch("aspin.planner_ollama.describe_foreground_ui", return_value="(no UI tree)"),
            patch(
                "aspin.planner.chat_json",
                return_value={
                    "actions": [{"type": "open_app", "app": "not-a-real-app-xyz"}],
                },
            ),
        ):
            plan = plan_command(Config(), "do a mysterious desktop thing please")
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "not-a-real-app-xyz")
        self.assertEqual(plan.source, "ollama")

    def test_ollama_timeout_falls_back_to_qa(self) -> None:
        import os
        from unittest.mock import patch

        from aspin.config import Config
        from aspin.planner import plan_command
        from aspin.types import AskPopup, Plan

        qa_plan = Plan(
            actions=[AskPopup(title="CAST", message="Photosynthesis turns light into sugar.")],
            reason="ollama question",
            source="ollama",
        )
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.planner.ollama_available", return_value=True),
            patch("aspin.planner.describe_desktop", return_value="(no visible windows)"),
            patch("aspin.planner.describe_foreground_ui", return_value="(no UI tree)"),
            patch("aspin.planner.chat_json", return_value=None),
            patch("aspin.planner.qa_question_plan", return_value=qa_plan) as qa,
            patch("aspin.planner.emit"),
        ):
            plan = plan_command(Config(), "do a mysterious desktop thing please")
        qa.assert_called_once()
        self.assertEqual(plan.source, "ollama")
        self.assertIn("Photosynthesis", plan.actions[0].message)

    def test_preview_uses_plan_source(self) -> None:
        plan = heuristic_plan("open notepad")
        assert plan is not None
        self.assertIn("plan via heuristic", plan_preview(plan))

    def test_play_again_uses_session_query(self) -> None:
        from aspin.session import get_session
        from aspin.types import PlaySpotify

        get_session().remember_spotify_query("About You")
        plan = heuristic_plan("play that again")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsInstance(plan.actions[0], PlaySpotify)
        self.assertEqual(plan.actions[0].query, "About You")

    def test_ulitin_kanta_play_again(self) -> None:
        from aspin.session import get_session
        from aspin.types import PlaySpotify

        get_session().remember_spotify_query("Back in Black")
        plan = heuristic_plan("ulitin yung kanta")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsInstance(plan.actions[0], PlaySpotify)
        self.assertEqual(plan.actions[0].query, "Back in Black")

    def test_pause_next_prev_media_keys(self) -> None:
        from aspin.session import get_session

        get_session().remember_spotify_query("About You")
        for phrase, key in (
            ("pause", "playpause"),
            ("next", "nexttrack"),
            ("skip", "nexttrack"),
            ("previous", "prevtrack"),
        ):
            plan = heuristic_plan(phrase)
            self.assertIsNotNone(plan, phrase)
            assert plan is not None
            self.assertEqual(plan.actions[0].type, "press_keys", phrase)
            self.assertEqual(plan.actions[0].keys, [key], phrase)

    def test_maximize_pronoun(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import Plan

        remember_plan(Plan(actions=[OpenApp(app="spotify")], source="heuristic"))
        plan = heuristic_plan("maximize ito")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "move_window")
        self.assertEqual(plan.actions[0].where, "maximize")
        self.assertEqual(plan.actions[0].app, "spotify")

    def test_focus_pronoun(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import Plan

        remember_plan(Plan(actions=[OpenApp(app="terminal")], source="heuristic"))
        plan = heuristic_plan("focus it")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "focus_app")
        self.assertEqual(plan.actions[0].app, "terminal")

    def test_reopen_after_close(self) -> None:
        from aspin.session import get_session

        get_session().remember_closed_app("notepad")
        plan = heuristic_plan("reopen")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "notepad")
        plan_tl = heuristic_plan("buksan ulit")
        self.assertIsNotNone(plan_tl)
        assert plan_tl is not None
        self.assertEqual(plan_tl.actions[0].app, "notepad")
        plan_muli = heuristic_plan("buksan muli")
        self.assertIsNotNone(plan_muli)
        assert plan_muli is not None
        self.assertEqual(plan_muli.actions[0].app, "notepad")
        plan_open_ulit = heuristic_plan("open ulit")
        self.assertIsNotNone(plan_open_ulit)
        assert plan_open_ulit is not None
        self.assertEqual(plan_open_ulit.actions[0].app, "notepad")
        plan_undo = heuristic_plan("undo close")
        self.assertIsNotNone(plan_undo)
        assert plan_undo is not None
        self.assertEqual(plan_undo.actions[0].type, "open_app")

    def test_bare_close_and_focus_use_last_app(self) -> None:
        from aspin.session import get_session, reset_session

        reset_session()
        get_session().engage(90.0)
        get_session().remember_app("notepad")
        close = heuristic_plan("isara")
        self.assertIsNotNone(close)
        assert close is not None
        self.assertEqual(close.actions[0].type, "close_window")
        self.assertEqual(close.actions[0].app, "notepad")
        get_session().remember_app("spotify")
        focus = heuristic_plan("fokus")
        self.assertIsNotNone(focus)
        assert focus is not None
        self.assertEqual(focus.actions[0].type, "focus_app")
        self.assertEqual(focus.actions[0].app, "spotify")

    def test_fused_tagalog_open_close(self) -> None:
        plan = heuristic_plan("pakibukas notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "open_app")
        self.assertEqual(plan.actions[0].app, "notepad")
        closed = heuristic_plan("pakisara spotify")
        self.assertIsNotNone(closed)
        assert closed is not None
        self.assertEqual(closed.actions[0].type, "close_window")
        self.assertEqual(closed.actions[0].app, "spotify")

    def test_quit_spotify_variants(self) -> None:
        for phrase in ("quit mo spotify", "exit spotify", "patayin ang spotify"):
            plan = heuristic_plan(phrase)
            self.assertIsNotNone(plan, phrase)
            assert plan is not None
            self.assertEqual(plan.actions[0].type, "quit_app", phrase)
            self.assertEqual(plan.actions[0].app, "spotify", phrase)

    def test_close_clears_typing_target(self) -> None:
        from aspin.session import get_session, reset_session

        reset_session()
        get_session().remember_app("notepad")
        self.assertEqual(get_session().typing_target(), "notepad")
        get_session().remember_closed_app("notepad")
        self.assertIsNone(get_session().typing_target())
        self.assertEqual(get_session().last_closed_app, "notepad")

    def test_bare_app_in_session_focuses_last(self) -> None:
        from aspin.session import get_session, reset_session

        reset_session()
        get_session().engage(90.0)
        get_session().remember_app("notepad")
        plan = heuristic_plan("notepad")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "focus_app")
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_pause_muna_not_song_title(self) -> None:
        from aspin.planner import remember_plan
        from aspin.session import get_session
        from aspin.types import OpenApp, Plan, PlaySpotify

        remember_plan(
            Plan(
                actions=[OpenApp(app="spotify"), PlaySpotify(query="About You")],
                source="heuristic",
            )
        )
        get_session().remember_spotify_query("About You")
        plan = heuristic_plan("pause muna")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "press_keys")
        self.assertEqual(plan.actions[0].keys, ["playpause"])

    def test_minimize_yang_window_pronoun(self) -> None:
        from aspin.planner import remember_plan
        from aspin.types import Plan

        remember_plan(Plan(actions=[OpenApp(app="notepad")], source="heuristic"))
        plan = heuristic_plan("pwede bang i-minimize yang window")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "move_window")
        self.assertEqual(plan.actions[0].where, "minimize")
        self.assertEqual(plan.actions[0].app, "notepad")

    def test_natural_multi_step_spotify_taglish(self) -> None:
        plan = heuristic_plan("buksan mo yung Spotify tapos patugtugin About You")
        self.assertIsNotNone(plan)
        assert plan is not None
        types = [a.type for a in plan.actions]
        self.assertIn("open_app", types)
        self.assertIn("play_spotify", types)

    def test_desire_play_espresso(self) -> None:
        plan = heuristic_plan("gusto ko makinig ng espresso")
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.actions[0].type, "play_spotify")
        self.assertIn("espresso", plan.actions[0].query.lower())

    def test_sulatan_notepad(self) -> None:
        plan = heuristic_plan("sulatan mo sa notepad ng magandang umaga")
        self.assertIsNotNone(plan)
        assert plan is not None
        types = [a.type for a in plan.actions]
        self.assertIn("open_app", types)
        self.assertIn("type_text", types)
        typed = next(a for a in plan.actions if a.type == "type_text")
        self.assertIn("magandang umaga", typed.text.lower())

    def test_buksan_tapos_sulat(self) -> None:
        plan = heuristic_plan("buksan notepad tapos sulat mo hello")
        self.assertIsNotNone(plan)
        assert plan is not None
        types = [a.type for a in plan.actions]
        self.assertIn("open_app", types)
        self.assertIn("type_text", types)
        typed = next(a for a in plan.actions if a.type == "type_text")
        self.assertEqual(typed.text.lower().strip(), "hello")

    def test_rewrite_polite_open(self) -> None:
        from aspin.planner_rewrite import rewrite_conversational

        self.assertEqual(
            rewrite_conversational("pwede mo bang buksan notepad").lower(),
            "buksan notepad",
        )

    def test_session_last_intent_object_on_play(self) -> None:
        from aspin.planner import remember_plan
        from aspin.session import get_session, reset_session
        from aspin.types import Plan, PlaySpotify

        reset_session()
        remember_plan(
            Plan(
                actions=[PlaySpotify(query="espresso")],
                reason="heuristic spotify",
                source="heuristic",
            )
        )
        self.assertEqual(get_session().last_intent, "play_spotify")
        self.assertEqual(get_session().last_object, "espresso")

    def test_intent_upgrade_on_clarify_when_ollama_mocked(self) -> None:
        import os
        from unittest.mock import patch

        from aspin.config import Config
        from aspin.planner import plan_command
        from aspin.types import Plan, PlaySpotify

        routed = Plan(
            actions=[PlaySpotify(query="espresso")],
            reason="intent play",
            source="heuristic",
        )
        with (
            patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "0"}),
            patch("aspin.planner.heuristic_plan") as heur,
            patch("aspin.planner_intent.route_intent_to_plan", return_value=routed) as route,
            patch("aspin.planner.should_arbitrate", return_value=False),
            patch("aspin.planner.ollama_available", return_value=True),
        ):
            from aspin.types import AskPopup

            heur.return_value = Plan(
                actions=[AskPopup(title="CAST", message="clarify")],
                reason="clarify",
                source="heuristic",
            )
            plan = plan_command(Config(), "gusto ko makinig ng espresso")
        self.assertEqual(plan.actions[0].type, "play_spotify")
        route.assert_called_once()

    def test_rewrite_works_with_ollama_skipped(self) -> None:
        import os
        from unittest.mock import patch

        from aspin.config import Config
        from aspin.planner import plan_command

        with patch.dict(os.environ, {"ASPIN_SKIP_OLLAMA": "1"}):
            plan = plan_command(Config(), "gusto ko makinig ng espresso")
        self.assertEqual(plan.actions[0].type, "play_spotify")


if __name__ == "__main__":
    unittest.main()
