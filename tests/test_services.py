import json
from queue import Queue
import unittest
from unittest.mock import patch

from deskbuddy.alert_rules import AlertRules, Routing
from deskbuddy.codex_usage import UsageProbe, UsageTransition
from deskbuddy.comfyui import QueueReport
from deskbuddy.diagnostics import Feed, activity
from deskbuddy.model import Model
from deskbuddy.prism import PrismLink
from deskbuddy.routing import RoomRouter
from deskbuddy.services import ServiceOptions


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.model = Model(lambda: self.now)
        self.live, self.test = UsageTransition(), UsageTransition()

    def room(self, muted=(), *, blocked=False, internet=True, studio=None, codex=True):
        model, _ = activity(self.model, UsageProbe(codex), internet, studio, self.live, self.test)
        feed = Feed.capture(model, model.timer.running, model.attention(), 0, 0)
        rules = AlertRules(("connection",)) if blocked else None
        return RoomRouter().project(model, feed, model.comfyui.queued if model.comfyui else 0,
                                    Routing(muted, rules), True, self.now).feed

    def test_saved_preferences_only_not_live_outages(self):
        self.model.services = ServiceOptions({"codex": "robot"}, {"comfyui": "badge"})
        self.room(internet=False)
        data = json.loads(json.dumps(self.model.snapshot()))
        restored = Model.restore(data)
        self.assertEqual(restored.services, self.model.services)
        self.assertEqual(restored.outages.since, {})
        del data["services"]
        self.assertEqual(Model.restore(data).services.mode("comfyui"), "silent")
        for invalid in (None, {"pets": {"other": "robot"}}, {"modes": {"timer": "silent"}},
                        {"modes": {"codex": []}}, {"pets": {"codex": "unknown"}}):
            with self.assertRaises(ValueError):
                ServiceOptions.restore(invalid)

    def test_silent_closed_then_queued_work_and_closed(self):
        self.model.services.pets["comfyui"] = "robot"
        for report, state, pet in ((QueueReport(False), "IDLE", "default"),
                                    (QueueReport(True, 0, 3), "COMFYUI QUEUED", "robot"),
                                    (QueueReport(True, 1, 2), "COMFYUI WORKING", "robot"),
                                    (QueueReport(False), "IDLE", "default")):
            self.model.comfyui = report
            feed = self.room()
            self.assertEqual((feed.snapshot[0], feed.pet, feed.badges), (state, pet, 0))

    def test_brief_once_then_badge_and_rearm_only_after_recovery(self):
        self.model.services.modes["comfyui"] = "brief"
        self.model.comfyui = QueueReport(False)
        self.assertEqual(self.room().snapshot[0], "COMFYUI OFFLINE")
        self.now = 4.9
        self.assertEqual(self.room().snapshot[0], "COMFYUI OFFLINE")
        self.assertEqual(self.room(blocked=True).badges, 4)
        self.now = 5
        feed = self.room()
        self.assertEqual((feed.snapshot[0], feed.badges), ("IDLE", 4))
        self.now = 100
        self.assertEqual(self.room(("comfyui",)).badges, 0)
        self.assertEqual(self.room().badges, 4)
        self.model.comfyui = QueueReport(True)
        self.assertEqual(self.room().badges, 0)
        self.model.comfyui = QueueReport(False)
        self.assertEqual(self.room().snapshot[0], "COMFYUI OFFLINE")

    def test_coincident_work_is_resolved_independently_per_room(self):
        self.model.services.pets = {"codex": "diogenes", "comfyui": "robot", "claude": "robot",
                                    "calendar": "robot", "name": "diogenes"}
        self.model.codex_event("UserPromptSubmit", "a", "1")
        self.model.comfyui = QueueReport(True, 1, 3)
        self.assertEqual(self.room().pet, "diogenes")
        self.assertEqual(self.room(("codex",)).pet, "robot")
        self.model.claude_event("UserPromptSubmit", "b")
        self.assertEqual(self.room(("codex",)).snapshot[0], "CLAUDE WORKING")
        self.model.notify("calendar:a", "calendar", "Event", "")
        self.model.heard_name()
        self.assertEqual(self.room().pet, "robot")
        self.assertEqual(self.room(("calendar",)).pet, "diogenes")
        self.assertEqual(self.room(("calendar", "name"), internet=False).badges, 1)

    def test_persistent_and_simultaneous_badges_yield_to_activity(self):
        self.model.services.modes = {"comfyui": "stay", "codex": "badge"}
        self.model.comfyui = QueueReport(False)
        self.room()
        self.now = 60
        self.assertEqual(self.room().snapshot[0], "COMFYUI OFFLINE")
        self.model.codex_event("UserPromptSubmit", "a", "1")
        feed = self.room(studio="Offline", codex=False)
        self.assertEqual((feed.snapshot[0], feed.badges), ("CODEX WORKING", 14))
        self.assertEqual(self.room(("comfyui", "studio"), studio="Offline", codex=False).badges, 2)
        self.assertEqual(self.room(("codex",)).snapshot[0], "COMFYUI OFFLINE")

    def test_v13_is_transient_and_old_firmware_receives_compatible_status(self):
        for supported in (True, False):
            messages = Queue()

            def exchange(link, message):
                fields = message.strip().split("\t")
                if fields[1].startswith("V"):
                    messages.put(fields)
                    return b"OK"
                return {"CAPS": b"OK V6", "CAPS SOURCE": b"OK V13" if supported else b"ERR",
                        "CAPS COMFY": b"OK V12"}.get(fields[1], b"ERR")

            with patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.1", "a"*32)
                try:
                    def next_message(state):
                        while True:
                            fields = messages.get(timeout=2)
                            if fields[2] == state:
                                return fields
                    Feed(("COMFYUI WORKING", "N", 0, 0, 0, 0), None, 2, pet="robot", badges=8).send(link, 3)
                    fields = next_message("COMFYUI WORKING")
                    self.assertEqual(fields[1], "V13" if supported else "V12")
                    self.assertEqual(fields[17:], ["2", "0", "3"] + (["24"] if supported else []))
                    link.set_snapshot(("IDLE", "N", 0, 0, 0, 0))
                    fields = next_message("IDLE")
                    self.assertEqual(fields[-1], "0")
                finally:
                    link.close()
                    link.thread.join(2)
