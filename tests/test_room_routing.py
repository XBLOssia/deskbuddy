import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from deskbuddy.alert_rules import AlertRules, INTERRUPTS, Routing
from deskbuddy.carousel import CarouselOptions, CarouselRotation
from deskbuddy.codex_usage import UsageReading
from deskbuddy.comfyui import QueueReport
from deskbuddy.connectivity import ConnectionIssue
from deskbuddy.diagnostics import Feed
from deskbuddy.model import Model
from deskbuddy.prism import PrismLink
from deskbuddy.prism_devices import PrismDevices
from deskbuddy.quiet_hours import QuietHours
from deskbuddy.routing import RoomRouter


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.model = Model(lambda: self.now)
        self.router = RoomRouter()

    def output(self, muted=(), rules=None, carousel=True):
        model = self.model
        feed = Feed.capture(model, model.timer.running or model.timer.finished, model.attention(),
                            model.timer_reading(), 3)
        return self.router.project(model, feed, 4, Routing(muted, rules), carousel, self.now)

    def test_source_isolation_and_fallback(self):
        self.model.codex_event("UserPromptSubmit", "a", "1")
        self.model.codex_event("QuestionOpened", "a", "q")
        self.model.claude_event("UserPromptSubmit", "b")
        self.model.comfyui = QueueReport(True, 1, 4)
        self.model.codex_usage = UsageReading("near", remaining=6)
        self.assertEqual(self.output().feed.snapshot[0], "INPUT NEEDED")
        kitchen = self.output(("codex", "load"))
        self.assertEqual(kitchen.feed.snapshot, ("CLAUDE WORKING", "N", 0, 0, 0, 0))
        self.assertEqual((kitchen.queued, kitchen.feed.load), (4, 0))
        self.assertEqual(self.output(("codex", "claude")).feed.snapshot[0], "COMFYUI WORKING")
        office = self.output(("codex", "claude", "comfyui"))
        self.assertEqual((office.feed.snapshot[0], office.queued), ("IDLE", 0))
        self.assertEqual(self.model.attention().foreground.kind, "input")
        self.assertEqual(self.model.counts()[0], 2)

    def test_interrupt_allowlist_with_lower_priority_and_badge(self):
        self.model.codex_event("QuestionOpened", "a", "q")
        self.model.codex_event("Stop", "b", "r")
        self.model.heard_name()
        self.model.notify("calendar:a", "calendar", "Event", "")
        none = AlertRules(tuple(INTERRUPTS))
        self.assertEqual(self.output(rules=none).feed.snapshot, ("IDLE", "N", 0, 0, 1, 1))
        self.assertEqual(self.output(rules=none, carousel=False).feed.snapshot[0], "NAME ALERT")
        only_event = AlertRules(tuple(k for k in INTERRUPTS if k != "calendar"))
        self.assertEqual(self.output(rules=only_event).feed.snapshot[0], "CALENDAR EVENT")
        self.assertEqual(self.output(("calendar",), only_event).feed.snapshot[0], "IDLE")
        self.assertEqual(len(self.model.queue()), 4)

    def test_room_rechecks_service_availability_after_filtering_work(self):
        self.model.codex_event("UserPromptSubmit", "a", "1")
        self.model.comfyui = QueueReport(False)
        self.model.service_health = (("comfyui", "stay"), ("studio", "stay"))
        self.assertEqual(self.output().feed.snapshot[0], "CODEX WORKING")
        self.assertEqual(self.output(("codex",)).feed.snapshot[0], "COMFYUI OFFLINE")
        self.assertEqual(self.output(("codex", "comfyui")).feed.snapshot[0], "LM STUDIO OFFLINE")
        self.assertEqual(self.output(("codex", "comfyui", "studio")).feed.snapshot[0], "IDLE")

    def test_successive_notices_with_same_label_start_separate_pulses(self):
        rules = AlertRules(effects=(("calendar", "twice"),))
        self.model.notify("calendar:a", "calendar", "First", "")
        self.model.notify("calendar:b", "calendar", "Second", "")
        first = self.output(rules=rules).feed
        self.now += 3
        second = self.output(rules=rules).feed
        self.assertEqual(first.snapshot[0], second.snapshot[0])
        self.assertNotEqual(first.alternate_brief, second.alternate_brief)
        self.assertEqual(second, self.output(rules=rules).feed)
        self.now += 3
        self.assertEqual(self.output(rules=rules).feed.snapshot[0], "IDLE")

    def test_approval_can_interrupt_while_question_is_silent(self):
        self.model.codex_event("QuestionOpened", "a", "q")
        self.model.codex_event("ApprovalOpened", "b", "task")
        self.model.alert_rules = AlertRules(("question",))
        self.assertEqual(self.output().attention.foreground.key, "codex:b:approval")
        self.model.codex_event("ApprovalResolved", "b", "task")
        self.assertEqual(self.output().feed.snapshot[0], "IDLE")
        self.assertEqual(self.output(rules=AlertRules()).feed.snapshot[0], "INPUT NEEDED")

    def test_question_timeouts_are_per_call_and_per_room(self):
        self.model.codex_event("QuestionOpened", "a", "old")
        self.now += 599
        self.assertEqual(self.model.status(), "Input needed")
        self.assertEqual(self.output().feed.snapshot[0], "INPUT NEEDED")
        self.assertEqual(self.output(rules=AlertRules(question_minutes=1)).feed.snapshot,
                         ("IDLE", "N", 0, 0, 1, 1))
        self.now += 1
        self.assertIsNone(self.model.attention().foreground)
        self.assertEqual(self.model.mood(), "idle")
        self.assertEqual(self.model.counts(), (0, 1, 0))
        self.assertEqual(self.output().feed.snapshot, ("IDLE", "N", 0, 0, 1, 1))
        self.assertEqual(self.output(rules=AlertRules(effects=(("question", "repeat"),))).feed.snapshot[0],
                         "INPUT NEEDED")
        self.model.codex_event("QuestionOpened", "a", "fresh")
        self.assertEqual(self.output().attention.foreground.key, "codex:a:question:fresh")
        self.model.codex_event("QuestionResolved", "a", "old")
        self.assertEqual(self.output().feed.snapshot[4:], (1, 0))
        self.model.codex_event("UserPromptSubmit", "b", "turn")
        self.now += 600
        self.assertEqual(self.output().feed.snapshot, ("CODEX WORKING", "N", 0, 0, 1, 1))
        self.model.codex_event("QuestionResolved", "a", "fresh")
        self.assertEqual(self.output().feed.snapshot[4:], (0, 0))

    def test_simulated_question_parks_without_resolving_the_test(self):
        self.model.update_session("Test", "Test", 1, "question")
        self.now += 601
        self.assertEqual(self.output().feed.snapshot, ("IDLE", "N", 0, 0, 1, 1))
        self.assertTrue(self.model.dismiss_all())
        self.assertEqual(self.output().feed.snapshot[0], "IDLE")
        self.assertTrue(self.model.resolve_test_input("Test"))
        self.assertEqual(self.output().feed.snapshot[0], "WORKING TEST")

    def test_twice_begins_on_first_foreground_and_rearms_on_new_notice(self):
        self.model.heard_name()
        self.model.notify("calendar:a", "calendar", "Event", "")
        rules = AlertRules(effects=(("calendar", "twice"),))
        self.assertEqual(self.output(rules=rules).feed.snapshot[0], "NAME ALERT")
        self.now += 10
        self.model.acknowledge("live:name")
        self.assertEqual(self.output(rules=rules).feed.effect, "twice")
        self.now += 2.3
        self.assertEqual(self.output(rules=rules).feed.snapshot[0], "CALENDAR EVENT")
        self.now += .2
        self.assertEqual(self.output(rules=rules).feed.snapshot[0], "IDLE")
        self.assertEqual(len(self.model.queue()), 1)
        self.model.notify("calendar:a", "calendar", "Event", "")
        self.assertEqual(self.output(rules=rules).feed.effect, "twice")

    def test_repeat_reply_holds_until_read_and_twice_parks(self):
        self.model.codex_event("Stop", "t", "r")
        twice = AlertRules(effects=(("reply", "twice"),))
        self.assertEqual(self.output(rules=twice).feed.effect, "twice")
        self.now += 3
        self.assertEqual(self.output(rules=twice).feed.snapshot[4:], (1, 1))
        self.now += 20
        repeat = AlertRules(effects=(("reply", "repeat"),))
        self.assertEqual(self.output(rules=repeat).feed.snapshot[0], "CODEX READY")
        self.assertEqual(self.output(rules=AlertRules(effects=(("reply", "off"),))).feed.snapshot[4:], (0, 0))
        self.model.codex_event("ReplyRead", "t", "r")
        self.assertEqual(self.output(rules=repeat).feed.snapshot[0], "IDLE")

    def test_timer_exclusion_and_armed_non_interrupting_countdown(self):
        self.model.start_timer()
        self.model.alert_rules = AlertRules(("timer",))
        room = self.output()
        self.assertEqual(room.feed.timer_effect, "hold")
        self.assertIsNotNone(room.feed.countdown)
        hidden = self.output(("timer",))
        self.assertIsNone(hidden.feed.countdown)
        self.assertEqual(hidden.feed.snapshot[1], "N")
        self.model.finish_countdown(self.model.countdown_run)
        self.assertEqual(self.output().feed.snapshot[0], "IDLE")
        self.assertEqual(self.output(carousel=False).feed.snapshot[0], "TIMER DONE")
        self.assertEqual(self.output(("timer",)).feed.snapshot[4], 0)

    def test_no_interruptions_includes_background_status_and_demo_input(self):
        self.model.update_session("Coding", "Coding", 1, "approval")
        self.model.connection_issue = ConnectionIssue("LM Studio")
        self.model.codex_usage = UsageReading("exhausted")
        self.model.claude_event("UserPromptSubmit", "b")
        self.model.claude_event("Interrupt", "b")
        self.assertEqual(self.output(rules=AlertRules(tuple(INTERRUPTS))).feed.snapshot[0], "IDLE")
        self.assertEqual(self.output(("codex", "studio")).feed.snapshot[0], "CLAUDE INTERRUPTED")

    def test_saved_rules_and_legacy_defaults(self):
        self.assertEqual(AlertRules.restore({"blocked": [], "effects": []}), AlertRules())
        for key, bad in (("usage_seconds", 601), ("usage_seconds", 0), ("question_minutes", False),
                         ("question_minutes", 1441), ("question_minutes", 1.5)):
            with self.assertRaises(ValueError):
                AlertRules.restore({key: bad})
        rules = AlertRules(("calendar",), (("reply", "twice"),), 5, 60)
        self.model.alert_rules = rules
        data = json.loads(json.dumps(self.model.snapshot()))
        self.assertEqual(Model.restore(data).alert_rules, rules)
        del data["alert_rules"]
        self.assertEqual(Model.restore(data).alert_rules, AlertRules())
        with TemporaryDirectory() as directory:
            store = PrismDevices(Path(directory))
            key = store.add("Desk", "192.0.2.90", "a"*32, "COM7", "00:00:00:00:00:01")
            self.assertEqual(store.read()[key].routing, Routing())
            route = Routing(("timer", "studio"), rules)
            store.set_routing(key, route)
            store.rename(key, "Office")
            self.assertEqual(store.read()[key].routing, route)
        for invalid in ({"muted": ["oops"]}, {"rules": {"blocked": [False]}},
                        {"rules": {"effects": [["reply", "oops"]]}}):
            with self.assertRaises(ValueError):
                Routing.restore(invalid)

    def test_per_view_timing_preserves_remaining_seconds(self):
        config = CarouselOptions(True, ("idle", "main", "gpu"), 15, (5, 8, 10))
        self.model.carousel = config
        self.assertEqual(Model.restore(json.loads(json.dumps(self.model.snapshot()))).carousel, config)
        rotation = CarouselRotation()
        self.assertEqual(rotation.view(config, 0), "idle")
        self.assertEqual(rotation.view(config, 6, paused=True), "idle")
        self.assertEqual(rotation.view(config, 36), "main")
        self.assertEqual(rotation.view(config, 43), "gpu")
        self.assertEqual(rotation.view(config, 53), "idle")
        with self.assertRaises(ValueError):
            CarouselOptions(True, ("idle", "main"), 15, (5,))

    def test_extended_effect_codes_are_negotiated_and_respect_quiet_hours(self):
        for capability in (True, False):
            sent = Queue()

            def exchange(link, message):
                cmd = message.split("\t")[1].strip()
                if cmd.startswith("V"):
                    sent.put(message.strip().split("\t"))
                return {"CAPS": b"OK V6", "CAPS FLASH": b"OK FLASH" if capability else b"ERR",
                        "CAPS TIMER": b"OK V9", "CAPS CALENDAR": b"OK CALENDAR"}.get(cmd, b"OK")

            with patch.object(PrismLink, "exchange", exchange), patch.object(QuietHours, "active_at", return_value=False):
                link = PrismLink("192.0.2.1", "a"*32)
                try:
                    def send(kind):
                        link.set_snapshot(("CALENDAR TEST", "RD", 20, 1000, 1, 0),
                                          countdown=("0000000000000001", 200, 20000), effects=(kind, "hold"))
                        while True:
                            fields = sent.get(timeout=2)
                            if fields[2] == "CALENDAR TEST":
                                return fields[9], fields[-1]
                    self.assertEqual(send("twice"), ("3", "5") if capability else ("0", "0"))
                    self.assertEqual(send("steady"), ("0", "5") if capability else ("0", "0"))
                    with patch.object(QuietHours, "active_at", return_value=True):
                        self.assertEqual(send("repeat")[0], "0")
                finally:
                    link.close()
                    link.thread.join(2)
