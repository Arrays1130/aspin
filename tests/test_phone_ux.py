from __future__ import annotations

import unittest

from aspin.phone_ux import humanize_result, listening_hint, prompt_snapshot, recovery_ctas
from aspin.session import get_session, reset_session
from aspin.types import OpenApp, Plan


class PhoneUxTests(unittest.TestCase):
    def tearDown(self) -> None:
        reset_session()

    def test_listening_hint(self) -> None:
        self.assertIn("CAST", listening_hint(in_session=False))
        self.assertIn("Follow-up", listening_hint(in_session=True))

    def test_humanize_ok(self) -> None:
        self.assertEqual("Tapos na.", humanize_result("ok"))
        self.assertIn("Binuksan", humanize_result("ok: opened spotify"))
        self.assertIn("pila", humanize_result("busy queue", error=True).lower())
        self.assertIn("Busy", humanize_result("still busy now", error=True))

    def test_prompt_confirm(self) -> None:
        plan = Plan(actions=[OpenApp(app="spotify")], reason="test", source="heuristic")
        get_session().set_pending(plan, "close Spotify", "Isara ang Spotify?")
        snap = prompt_snapshot()
        self.assertEqual("confirm", snap["kind"])
        self.assertEqual(2, len(snap["choices"]))

    def test_prompt_clarify(self) -> None:
        get_session().set_pending_clarify("Aling app?", "buksan")
        get_session().remember_choices(["Spotify", "Chrome"])
        snap = prompt_snapshot()
        self.assertEqual("clarify", snap["kind"])
        self.assertGreaterEqual(len(snap["choices"]), 2)

    def test_recovery_ctas(self) -> None:
        ctas = recovery_ctas(agent_status="DEGRADED", last_error="", busy=False)
        self.assertTrue(any(c["id"] == "rewarm" for c in ctas))


if __name__ == "__main__":
    unittest.main()
