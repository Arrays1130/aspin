from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from aspin.artifacts import prune_artifact_dir, touch_artifact
from aspin.confirm import expire_pending_if_stale, get_pending, set_pending
from aspin.session import PendingConfirm, get_session, reset_session
from aspin.types import OpenApp, Plan
from aspin.voice import cleanup_utterance_wav
from aspin.url_guard import is_loopback_url, require_loopback_url


class UrlGuardTests(unittest.TestCase):
    def test_loopback_urls(self) -> None:
        self.assertTrue(is_loopback_url("http://127.0.0.1:11434"))
        self.assertTrue(is_loopback_url("http://localhost:8080"))
        self.assertFalse(is_loopback_url("http://example.com"))

    def test_require_loopback_blocks_remote(self) -> None:
        with self.assertRaises(ValueError):
            require_loopback_url("http://example.com", label="ollama_url")


class ConfigRemoteLlmTests(unittest.TestCase):
    def test_remote_url_blocked_by_default(self) -> None:
        from pydantic import ValidationError

        from aspin.config import Config

        with self.assertRaises(ValidationError):
            Config(ollama_url="http://example.com:11434")

    def test_remote_url_allowed_when_flag_set(self) -> None:
        from aspin.config import Config

        config = Config(allow_remote_llm=True, ollama_url="http://example.com:11434")
        self.assertEqual(config.ollama_url, "http://example.com:11434")
        self.assertTrue(config.allow_remote_llm)


class ConfirmExpiryTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_session()

    def test_pending_confirm_expires(self) -> None:
        set_pending(Plan(actions=[OpenApp(app="notepad")], source="heuristic"), "open notepad", "go?", ttl_seconds=1.0)
        with patch("aspin.session.time.monotonic", return_value=time.monotonic() + 2.0):
            message = expire_pending_if_stale()
            self.assertIsNotNone(message)
            self.assertIsNone(get_pending())


class ArtifactPruneTests(unittest.TestCase):
    def test_prune_keeps_newest_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            paths = []
            for index in range(5):
                path = directory / f"file-{index}.wav"
                path.write_bytes(b"x" * 10)
                paths.append(path)
                time.sleep(0.01)
            prune_artifact_dir(directory, max_files=2)
            remaining = sorted(directory.iterdir())
            self.assertEqual(2, len(remaining))
            self.assertEqual(paths[-2].name, remaining[0].name)
            self.assertEqual(paths[-1].name, remaining[1].name)

    def test_touch_artifact_prunes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for index in range(3):
                (directory / f"a-{index}.png").write_bytes(b"x")
            latest = directory / "latest.png"
            latest.write_bytes(b"x")
            touch_artifact(latest)
            self.assertLessEqual(len(list(directory.iterdir())), 200)


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_session()

    def test_engage_and_reset(self) -> None:
        session = get_session()
        session.engage(30.0)
        self.assertTrue(session.in_session())
        set_pending(Plan(actions=[OpenApp(app="notepad")], source="heuristic"), "open notepad", "go?")
        reset_session()
        self.assertFalse(get_session().in_session())
        self.assertIsNone(get_pending())

    def test_pending_lives_on_session(self) -> None:
        plan = Plan(actions=[OpenApp(app="notepad")], source="heuristic")
        set_pending(plan, "open notepad", "go?")
        pending = get_pending()
        self.assertIsNotNone(pending)
        assert pending is not None
        self.assertEqual("open notepad", pending.command)
        self.assertIs(get_session().pending, pending)

    def test_expire_pending_if_stale(self) -> None:
        session = get_session()
        session.pending = PendingConfirm(
            plan=Plan(actions=[OpenApp(app="notepad")], source="heuristic"),
            command="open notepad",
            message="go?",
            created_at=time.monotonic() - 120.0,
            ttl_seconds=45.0,
        )
        message = expire_pending_if_stale()
        self.assertIsNotNone(message)
        self.assertIsNone(get_pending())

    def test_ttl_override_is_honored(self) -> None:
        set_pending(
            Plan(actions=[OpenApp(app="notepad")], source="heuristic"),
            "open notepad",
            "go?",
            ttl_seconds=120.0,
        )
        pending = get_session().pending
        self.assertIsNotNone(pending)
        assert pending is not None
        pending.created_at = time.monotonic() - 10.0
        # Stored TTL is 120s (not expired), but override of 1s should expire.
        self.assertIsNone(get_pending(ttl_seconds=1.0))

        set_pending(
            Plan(actions=[OpenApp(app="notepad")], source="heuristic"),
            "open notepad",
            "go?",
            ttl_seconds=120.0,
        )
        pending = get_session().pending
        assert pending is not None
        pending.created_at = time.monotonic() - 10.0
        message = expire_pending_if_stale(ttl_seconds=1.0)
        self.assertIsNotNone(message)


class TempWavPrivacyTests(unittest.TestCase):
    def test_cleanup_removes_ephemeral_wav(self) -> None:
        from aspin.config import Config

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "utterance.wav"
            path.write_bytes(b"RIFF")
            config = Config(save_audio_artifacts=False, log_dir=Path(tmp) / "logs")
            cleanup_utterance_wav(config, path)
            self.assertFalse(path.exists())

    def test_cleanup_keeps_saved_artifacts(self) -> None:
        from aspin.config import Config

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "utterance.wav"
            path.write_bytes(b"RIFF")
            config = Config(save_audio_artifacts=True, log_dir=Path(tmp) / "logs")
            cleanup_utterance_wav(config, path)
            self.assertTrue(path.exists())


class UiaCacheTests(unittest.TestCase):
    def test_describe_foreground_uses_cache(self) -> None:
        import sys
        import types

        from aspin import perceive

        perceive.clear_uia_cache()
        calls = {"n": 0}

        class FakeWindow:
            def window_text(self) -> str:
                return "Notepad"

            def children(self):
                return []

        class FakeDesktop:
            def __init__(self, backend: str) -> None:
                self.backend = backend

            def windows(self):
                calls["n"] += 1
                return [FakeWindow()]

        fake = types.ModuleType("pywinauto")
        fake.Desktop = FakeDesktop  # type: ignore[attr-defined]
        with patch.dict(sys.modules, {"pywinauto": fake}):
            first = perceive.describe_foreground_ui()
            second = perceive.describe_foreground_ui()
        self.assertIn("Notepad", first)
        self.assertEqual(first, second)
        self.assertEqual(1, calls["n"])

    def test_find_ui_rect_respects_budget(self) -> None:
        import sys
        import types

        from aspin import perceive

        perceive.clear_uia_cache()

        class SlowWindow:
            def window_text(self) -> str:
                return "App"

            def child_window(self, **_kwargs):  # noqa: ANN003
                time.sleep(0.05)

                class Child:
                    def exists(self, timeout: float = 0) -> bool:
                        return False

                return Child()

            def rectangle(self):
                raise RuntimeError("no rect")

        class FakeDesktop:
            def __init__(self, backend: str) -> None:
                pass

            def windows(self):
                return [SlowWindow() for _ in range(20)]

        fake = types.ModuleType("pywinauto")
        fake.Desktop = FakeDesktop  # type: ignore[attr-defined]
        with patch.dict(sys.modules, {"pywinauto": fake}), patch(
            "aspin.perceive._UIA_BUDGET_SECONDS", 0.08
        ):
            started = time.monotonic()
            result = perceive.find_ui_rect("Missing")
            elapsed = time.monotonic() - started
        self.assertIsNone(result)
        self.assertLess(elapsed, 0.35)


class ConfigIoTests(unittest.TestCase):
    def test_apply_config_updates_roundtrip(self) -> None:
        from aspin import config_io

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "aspin.yaml"
            path.write_text("whisper_model: small\nalways_listen: true\n", encoding="utf-8")
            with patch("aspin.config_io._config_path", return_value=path), patch(
                "aspin.config._config_path", return_value=path
            ):
                config = config_io.apply_config_updates(
                    {"whisper_model": "base", "presentation_mode": True}
                )
                self.assertEqual("base", config.whisper_model)
                self.assertTrue(config.presentation_mode)
                text = path.read_text(encoding="utf-8")
                self.assertIn("whisper_model: base", text)


class DynamicCatalogTests(unittest.TestCase):
    def test_normalize_resolves_dynamic_entry(self) -> None:
        from aspin.apps import DynamicAppEntry, get_dynamic_spec, normalize_app

        fake = {
            "figma": DynamicAppEntry(
                name="Figma",
                title_fragments=("Figma",),
                launch_target=r"C:\fake\Figma.lnk",
            )
        }
        with (
            patch("aspin.apps.refresh_dynamic_catalog", return_value=fake),
            patch("aspin.apps.get_dynamic_catalog", return_value=fake),
            patch("aspin.apps._dynamic_catalog", fake),
            patch("aspin.apps._catalog_loaded_at", time.monotonic()),
        ):
            self.assertEqual(normalize_app("figma"), "Figma")
            self.assertEqual(normalize_app("Figma"), "Figma")
            entry = get_dynamic_spec("figma")
            self.assertIsNotNone(entry)
            assert entry is not None
            self.assertEqual(entry.launch_target, r"C:\fake\Figma.lnk")

    def test_find_apps_includes_catalog(self) -> None:
        from aspin.apps import DynamicAppEntry, find_apps

        fake = {
            "notion": DynamicAppEntry(
                name="Notion",
                title_fragments=("Notion",),
                launch_target=r"C:\fake\Notion.lnk",
            )
        }
        with (
            patch("aspin.apps.get_dynamic_catalog", return_value=fake),
            patch("aspin.apps.refresh_dynamic_catalog", return_value=fake),
        ):
            found = find_apps("please open notion now")
        self.assertIn("Notion", found)

    def test_launch_dynamic_uses_startfile(self) -> None:
        from aspin.apps import DynamicAppEntry, launch_app

        fake_entry = DynamicAppEntry(
            name="Figma",
            title_fragments=("Figma",),
            launch_target=r"C:\fake\Figma.lnk",
        )
        with (
            patch("aspin.apps.get_spec", return_value=None),
            patch("aspin.apps.get_dynamic_spec", return_value=fake_entry),
            patch("aspin.apps.os.startfile") as startfile,
        ):
            name = launch_app("Figma")
        self.assertEqual(name, "Figma")
        startfile.assert_called_once_with(r"C:\fake\Figma.lnk")

    def test_unknown_app_uses_windows_start(self) -> None:
        from aspin.apps import launch_app

        with (
            patch("aspin.apps.get_spec", return_value=None),
            patch("aspin.apps.get_dynamic_spec", return_value=None),
            patch("aspin.apps.get_dynamic_catalog", return_value={}),
            patch("aspin.apps._find_start_menu_launch", return_value=None),
            patch("aspin.apps.sys.platform", "win32"),
            patch("aspin.apps.subprocess.Popen") as popen,
        ):
            name = launch_app("visual studio")
        self.assertEqual(name.lower(), "visual studio")
        popen.assert_called_once()
        self.assertEqual(popen.call_args[0][0][:4], ["cmd", "/c", "start", ""])
        self.assertEqual(popen.call_args[0][0][4], "visual studio")

    def test_unknown_app_rejects_shell_metacharacters(self) -> None:
        from aspin.apps import launch_app

        with (
            patch("aspin.apps.get_spec", return_value=None),
            patch("aspin.apps.get_dynamic_spec", return_value=None),
            patch("aspin.apps._find_start_menu_launch", return_value=None),
            patch("aspin.apps.subprocess.Popen") as popen,
        ):
            with self.assertRaises(ValueError):
                launch_app("calc & notepad")
        popen.assert_not_called()

    def test_launch_apps_folder_uses_explorer(self) -> None:
        from aspin.apps import DynamicAppEntry, launch_app

        fake_entry = DynamicAppEntry(
            name="WhatsApp",
            title_fragments=("WhatsApp",),
            launch_target=r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
        )
        with (
            patch("aspin.apps.get_spec", return_value=None),
            patch("aspin.apps.get_dynamic_spec", return_value=fake_entry),
            patch("aspin.apps.subprocess.Popen") as popen,
        ):
            name = launch_app("WhatsApp")
        self.assertEqual(name, "WhatsApp")
        popen.assert_called_once_with(
            ["explorer.exe", fake_entry.launch_target],
        )

    def test_pekines_resolves_to_notepad(self) -> None:
        from aspin.apps import normalize_app

        self.assertEqual(normalize_app("pekines"), "notepad")
        self.assertEqual(normalize_app("open pekines"), "notepad")

    def test_launch_spotify_prefers_uri(self) -> None:
        from aspin.apps import launch_app

        with (
            patch("aspin.apps.os.startfile") as startfile,
            patch("aspin.apps.subprocess.Popen") as popen,
        ):
            name = launch_app("spotify")
        self.assertEqual(name, "spotify")
        startfile.assert_called_once_with("spotify:")
        popen.assert_not_called()

    def test_first_launchable_skips_windowsapps_stub(self) -> None:
        from aspin.apps import _first_launchable, _is_stub_launch_path

        with tempfile.TemporaryDirectory() as tmp:
            apps = Path(tmp) / "WindowsApps"
            apps.mkdir()
            stub = apps / "Spotify.exe"
            stub.write_bytes(b"")
            real = Path(tmp) / "Spotify.exe"
            real.write_bytes(b"x" * 20000)
            self.assertTrue(_is_stub_launch_path(str(stub)))
            self.assertFalse(_is_stub_launch_path(str(real)))
            chosen = _first_launchable([[str(stub)], [str(real)]])
        self.assertEqual(chosen, [str(real)])


if __name__ == "__main__":
    unittest.main()
