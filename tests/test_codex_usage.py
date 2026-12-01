import unittest

from deskbuddy.codex_usage import UsageReading, parse_usage
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot, display_state


class CodexUsageTest(unittest.TestCase):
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
        self.assertEqual(parse_usage({"rateLimits": bucket}), UsageReading("ok"))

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
