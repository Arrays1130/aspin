from __future__ import annotations

import json
import shutil
import ssl
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from aspin.config import Config
from aspin.phone_remote import lan_ips, remote_state, start_phone_remote, stop_phone_remote


def _ssl_ctx() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class PhoneRemoteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="aspin-phone-"))
        self._calls: list[str] = []
        self._stops = 0
        self._busy = False
        self._rewarm_ok = True

    def tearDown(self) -> None:
        stop_phone_remote()
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _start(self, *, port: int, rotate_token: bool = False) -> dict:
        def command(text: str) -> int:
            self._calls.append(text)
            remote_state().finish_job("ok")
            return 0

        def dictate(_path: Path) -> tuple[int, str, str]:
            return 0, "open notepad", "open notepad"

        def stop() -> None:
            self._stops += 1

        def rewarm() -> tuple[bool, str]:
            return self._rewarm_ok, "Voice ready" if self._rewarm_ok else "warmup_failed"

        info = start_phone_remote(
            port=port,
            log_dir=self._tmp,
            command_handler=command,
            dictate_handler=dictate,
            busy_checker=lambda: self._busy,
            stop_handler=stop,
            rewarm_handler=rewarm,
            rotate_token=rotate_token,
        )
        self.assertTrue(info["enabled"])
        self.assertTrue(info["https"])
        self.assertTrue(str(info["url"]).startswith("https://"))
        self.assertIn("/t/", str(info["url"]))
        self.assertIn("lan_ips", info)
        return info

    def test_status_requires_token(self) -> None:
        info = self._start(port=18766)
        token = info["token"]
        base = "https://127.0.0.1:18766"
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(base + "/api/status", context=_ssl_ctx(), timeout=2)
        self.assertEqual(401, err.exception.code)
        body = json.loads(err.exception.read().decode("utf-8"))
        self.assertEqual("invalid_token", body["error"])

        with urllib.request.urlopen(
            base + f"/api/status?token={token}", context=_ssl_ctx(), timeout=2
        ) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["offline"])
        self.assertTrue(payload["https"])
        self.assertIn("agent_status", payload)
        self.assertIn("hint", payload)
        self.assertIn("queue_depth", payload)
        self.assertIn("job_phase", payload)
        self.assertIn("last_result", payload)

    def test_persistent_token_across_restart(self) -> None:
        info1 = self._start(port=18770)
        token1 = info1["token"]
        stop_phone_remote(clear_token=False)
        info2 = self._start(port=18770)
        self.assertEqual(token1, info2["token"])
        info3 = self._start(port=18770, rotate_token=True)
        self.assertNotEqual(token1, info3["token"])

    def test_command_accepted(self) -> None:
        info = self._start(port=18767)
        token = info["token"]
        req = urllib.request.Request(
            f"https://127.0.0.1:18767/api/command?token={token}",
            data=json.dumps({"text": "open Spotify"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=2) as resp:
            self.assertEqual(202, resp.status)
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual("open Spotify", payload["heard"])
        self.assertEqual("open Spotify", payload["will"])
        self.assertIn("job_id", payload)
        for _ in range(50):
            if self._calls:
                break
            threading.Event().wait(0.02)
        self.assertEqual(["open Spotify"], self._calls)

    def test_stop_requires_token_and_works(self) -> None:
        info = self._start(port=18769)
        token = info["token"]
        with self.assertRaises(urllib.error.HTTPError) as err:
            req = urllib.request.Request(
                "https://127.0.0.1:18769/api/stop",
                data=b"{}",
                method="POST",
            )
            urllib.request.urlopen(req, context=_ssl_ctx(), timeout=2)
        self.assertEqual(401, err.exception.code)

        req = urllib.request.Request(
            f"https://127.0.0.1:18769/api/stop?token={token}",
            data=b"{}",
            method="POST",
        )
        with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=2) as resp:
            self.assertEqual(200, resp.status)
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["stopped"])
        self.assertEqual(1, self._stops)

    def test_busy_rejected_when_sync_pipeline(self) -> None:
        info = self._start(port=18768)
        self._busy = True
        token = info["token"]
        with patch(
            "aspin.config.load_config",
            return_value=Config(always_listen=False, presentation_mode=False),
        ):
            req = urllib.request.Request(
                f"https://127.0.0.1:18768/api/command?token={token}",
                data=json.dumps({"text": "open Terminal"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(req, context=_ssl_ctx(), timeout=2)
            self.assertEqual(409, err.exception.code)

    def test_help_and_rewarm(self) -> None:
        info = self._start(port=18771)
        token = info["token"]
        with urllib.request.urlopen(
            f"https://127.0.0.1:18771/api/help?token={token}",
            context=_ssl_ctx(),
            timeout=2,
        ) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["phrases"])
        self.assertIn("CAST open Spotify", payload["phrases"])

        req = urllib.request.Request(
            f"https://127.0.0.1:18771/api/rewarm?token={token}",
            data=b"{}",
            method="POST",
        )
        with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=2) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["rewarmed"])

    def test_events_stream_smoke(self) -> None:
        info = self._start(port=18772)
        token = info["token"]
        remote_state().set_phase("acting", will="open Spotify")
        req = urllib.request.Request(
            f"https://127.0.0.1:18772/api/events?token={token}",
            method="GET",
        )
        with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=3) as resp:
            # Read first event chunk
            chunk = resp.read(256).decode("utf-8", errors="ignore")
        self.assertTrue(chunk.startswith("data:") or chunk.startswith(":"))

    def test_lan_ips_returns_list(self) -> None:
        ips = lan_ips()
        self.assertIsInstance(ips, list)


if __name__ == "__main__":
    unittest.main()
