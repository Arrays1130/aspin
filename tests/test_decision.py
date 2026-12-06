from __future__ import annotations

import unittest
from unittest.mock import patch

from aspin.decision import Decision, Effect, deny_heard, publish, wait_cast
from aspin.normalize import cleanup_transcript
from aspin.transcript import Transcript


def _tx(raw: str) -> Transcript:
    return Transcript(raw=raw, cleaned=cleanup_transcript(raw))


class DecisionTests(unittest.TestCase):
    def test_deny_heard_includes_what_was_heard(self) -> None:
        decision = deny_heard("random ambient speech")
        self.assertEqual(decision.effect, Effect.DENY)
        self.assertIn("random ambient speech", decision.reason)
        self.assertIn("CAST open notepad", decision.reason)

    def test_publish_emits_heard_and_will(self) -> None:
        calls: list[tuple] = []

        def emitter(kind: str, **fields: object) -> None:
            calls.append((kind, fields))

        with patch("aspin.decision.log"):
            publish(deny_heard("spotify"), raw="spotify", emitter=emitter)
        kinds = [kind for kind, _ in calls]
        self.assertEqual(kinds, ["heard", "will_do"])
        self.assertEqual(calls[0][1]["text"], "spotify")
        self.assertTrue(calls[1][1]["sticky"])
        self.assertIn("spotify", calls[1][1]["text"])

    def test_act_shows_deny_on_will_when_not_a_command(self) -> None:
        from aspin.__main__ import _act_on_transcript

        emit = patch("aspin.__main__.emit")
        with (
            patch("aspin.__main__.load_config"),
            patch("aspin.__main__.get_pending", return_value=None),
            patch("aspin.__main__.expire_pending_if_stale", return_value=None),
            patch("aspin.__main__.run_once") as run_once,
            patch("aspin.__main__.log"),
            emit as emit_mock,
        ):
            code = _act_on_transcript(
                _tx("random ambient speech"),
                dry_run=False,
                require_wake=True,
                follow_up=False,
            )
        self.assertEqual(code, 0)
        run_once.assert_not_called()
        will = [
            kwargs
            for args, kwargs in [
                (c.args, c.kwargs) for c in emit_mock.call_args_list
            ]
            if args and args[0] == "will_do"
        ]
        self.assertTrue(will)
        reason = next(item["text"] for item in will if item.get("text"))
        self.assertIn("random ambient speech", reason)
        self.assertIn("hindi utos", reason)

    def test_wait_cast_is_not_sticky(self) -> None:
        self.assertEqual(wait_cast("CAST").effect, Effect.WAIT)


if __name__ == "__main__":
    unittest.main()
