from io import StringIO
import json
from threading import Event
import unittest
from unittest.mock import MagicMock, patch

from deskbuddy.codex_usage import UsageProbe, UsageReading, UsageTransition, parse_usage, read_usage
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot, display_state


class CodexUsageTest(unittest.TestCase):
    def test_codex_connection_distinguishes_rpc_failure_from_usage_result(self):
        blocked = {"rateLimits": {"ordinaryUsageAllowed": False}}
        for response, expected in (
            ({"result": blocked}, UsageProbe(True, UsageReading("exhausted"))),
            ({"result": {}}, UsageProbe(True)),
            ({"error": {"code": -32603}}, UsageProbe(False)),
            (None, UsageProbe(False)),
        ):
            initial = json.dumps({"id": 1, "result": {}})
            lines = [initial] if response is None else [initial, json.dumps({"id": 2, **response})]
            process = MagicMock(stdin=StringIO(), stdout=lines)
            with self.subTest(response=response), patch("deskbuddy.codex_usage.subprocess.Popen") as popen:
                popen.return_value.__enter__.return_value = process
                self.assertEqual(read_usage("codex", Event()), expected)

    def test_tightest_active_general_window_drives_the_warning(self):
        reply = {"rateLimitsByLimitId": {
            "model": {"primary": {"usedPercent": 100}, "ordinaryUsageAllowed": False},
            "codex": {"primary": {"usedPercent": 89}, "secondary": {"usedPercent": 93, "resetsAt": 200}},
        }}
        self.assertEqual(parse_usage(reply, now=100), UsageReading("near", 7))
        self.assertEqual(parse_usage(reply, now=200), UsageReading("ok"))
        self.assertIsNone(parse_usage({"rateLimits": {"limitId": "model", "ordinaryUsageAllowed": False}}))

    def test_backend_blocks_take_precedence_and_credit_overflow_is_reported(self):
        bucket = {"primary": {"usedPercent": 100}, "credits": {"hasCredits": True}}
        self.assertEqual(parse_usage({"rateLimits": bucket}), UsageReading("near", 0, True))
        bucket["ordinaryUsageAllowed"] = False
        self.assertEqual(parse_usage({"rateLimits": bucket}), UsageReading("exhausted"))
        bucket["ordinaryUsageAllowed"] = True
        bucket["primary"] = {"usedPercent": 0}
        self.assertEqual(parse_usage({"rateLimits": bucket}), UsageReading("ok", available=True))

    def test_legacy_hard_cap_and_unknown_response(self):
        bucket = {"primary": {"usedPercent": 100}, "rateLimitReachedType": "rate_limit_reached"}
        self.assertEqual(parse_usage({"rateLimits": bucket}), UsageReading("exhausted"))
        bucket["credits"] = {"unlimited": True}
        self.assertEqual(parse_usage({"rateLimits": bucket}), UsageReading("near", 0, True))
        bucket["rateLimitReachedType"] = "workspace_owner_usage_limit_reached"
        self.assertEqual(parse_usage({"rateLimits": bucket}), UsageReading("exhausted"))
        self.assertIsNone(parse_usage({"rateLimits": {"primary": {"usedPercent": True}}}))
        self.assertIsNone(parse_usage(None))

    def test_usage_is_transient_and_yields_to_alerts_while_timer_continues(self):
        model = Model()
        model.codex_usage = UsageReading("near", 8, simulated=True)
        self.assertEqual(display_state(model), "USAGE LOW TEST")
        self.assertEqual(model.mood(), "idle")
        model.start_timer()
        model.codex_usage = UsageReading("exhausted", simulated=True)
        self.assertEqual(display_snapshot(model, True)[:2], ("USAGE OUT TEST", "RD"))
        self.assertEqual(model.mood(), "exhausted")
        model.test_name()
        self.assertEqual(display_state(model), "NAME TEST")
        self.assertEqual(model.mood(), "name")
        model.clear_simulations()
        self.assertEqual(model.mood(), "exhausted")
        self.assertEqual(len(model.attention().pending), 0)
        self.assertNotIn("codex_usage", model.snapshot())
        model.codex_usage = UsageReading("ok")
        self.assertEqual(display_state(model), "TIMER RUNNING")

    def test_low_artwork_tracks_idle_and_working_under_alert_priority(self):
        model = Model()
        model.codex_usage = UsageReading("near", 8)
        self.assertEqual(display_state(model), "CODEX NEAR LIMIT")
        model.codex_event("UserPromptSubmit", "watched", "one")
        self.assertEqual(display_state(model), "WORKING / USAGE LOW")
        model.codex_event("QuestionOpened", "watched", "one")
        self.assertEqual(display_state(model), "INPUT NEEDED")
        model.codex_event("QuestionResolved", "watched", "one")
        model.codex_usage = UsageReading("near", 8, simulated=True)
        self.assertEqual(display_state(model), "WORKING / LOW TEST")

    def test_recovery_needs_positive_usage_and_only_plays_once(self):
        usage = UsageTransition()
        self.assertFalse(usage.observe(UsageReading("exhausted"), True, 10))
        self.assertFalse(usage.observe(UsageReading("exhausted"), False, 11))
        self.assertIs(usage.closed_working, True)
        self.assertFalse(usage.observe(None, False, 12))
        self.assertFalse(usage.observe(UsageReading("ok"), False, 13))
        restored = UsageReading("near", 6, available=True)
        self.assertTrue(usage.observe(restored, False, 20))
        self.assertIsNone(usage.closed_working)
        self.assertTrue(usage.observe(restored, False, 21))
        self.assertFalse(usage.observe(restored, False, 24))
        self.assertFalse(usage.observe(restored, False, 25))

    def test_recovery_and_working_closure_are_separate_from_alerts(self):
        model = Model()
        model.codex_usage = UsageReading("exhausted", simulated=True)
        model.usage_closed_working = True
        self.assertEqual(display_state(model), "WORKING / OUT TEST")
        model.codex_usage = UsageReading("ok", simulated=True, available=True)
        model.usage_recovering = True
        self.assertEqual(model.mood(), "recovery")
        self.assertEqual(display_state(model), "RECOVERY TEST")
        self.assertEqual(model.status(), "Test · Codex usage restored")
        model.test_name()
        self.assertEqual(display_state(model), "NAME TEST")
