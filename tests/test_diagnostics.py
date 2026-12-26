from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from deskbuddy.app import App
from deskbuddy.carousel import CarouselOptions
from deskbuddy.alert_rules import Routing
from deskbuddy.codex_usage import UsageProbe, UsageReading, UsageTransition
from deskbuddy.comfyui import QueueReport
from deskbuddy.diagnostics import Feed, activity
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot
from deskbuddy.prism_settings import PrismSettings


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.model = Model(lambda: self.now)
        self.live_transition, self.test_transition = UsageTransition(), UsageTransition()

    def split(self, probe=UsageProbe(), **kwargs):
        return activity(self.model, probe, True, None, self.live_transition, self.test_transition, **kwargs)

    def test_live_pending_counts_and_sessions_are_independent(self):
        self.model.codex_event("Stop", "one", "1")
        self.now += 20
        self.model.codex_event("UserPromptSubmit", "two", "2")
        self.model.update_session("test", "Coding", 1, "question")
        self.model.test_name()
        live, preview = self.split()
        self.assertEqual(display_snapshot(live, False), ("CODEX WORKING", "N", 0, 0, 1, 1))
        self.assertEqual(display_snapshot(preview, False), ("NAME TEST", "N", 0, 0, 3, 1))
        self.model.clear_simulations()
        self.assertEqual(self.model.queue(), live.queue())
        self.assertEqual(self.model.sessions, live.sessions)

    def test_usage_and_service_outage_are_evaluated_without_test_work(self):
        self.model.update_session("test", "Coding", 1, "working")
        self.model.comfyui = QueueReport(False)
        live, preview = self.split(connection_preview="network")
        self.assertEqual(display_snapshot(live, False)[0], "COMFYUI OFFLINE")
        self.assertEqual(display_snapshot(preview, False)[0], "NO INTERNET")
        self.model.comfyui = None
        live, preview = self.split(UsageProbe(True, UsageReading("exhausted")),
                                   usage_preview=UsageReading("near", simulated=True))
        self.assertEqual(display_snapshot(live, False)[0], "CODEX OUT OF USAGE")
        self.assertEqual(display_snapshot(preview, False)[0], "WORKING / LOW TEST")
        live, preview = self.split(UsageProbe(True, UsageReading("ok", available=True)),
                                   usage_preview=UsageReading("exhausted", simulated=True))
        self.assertEqual(display_snapshot(live, False)[0], "USAGE RESTORED")
        self.assertEqual(display_snapshot(preview, False)[0], "WORKING / OUT TEST")

    def test_ten_second_test_does_not_save_or_replace_the_timer(self):
        app = App.__new__(App)
        app.model, app.started, app.diagnostic_timer, app.render = self.model, False, None, Mock()
        before = app.model.snapshot()
        app.quick_timer()
        live, preview = self.split(test_timer=app.diagnostic_timer)
        self.assertEqual(display_snapshot(live, False)[0], "IDLE")
        self.assertEqual(display_snapshot(preview, True)[:3], ("TIMER RUNNING", "RD", 10))
        self.now += 11
        app.tick_test_timer()
        app.tick_test_timer()
        self.assertEqual(app.model.snapshot(), before)
        self.assertEqual(len(app.model.alerts), 1)
        self.assertTrue(app.model.alerts[0].simulated)
        self.assertEqual(display_snapshot(self.split()[0], False)[0], "IDLE")
        app.reset_test_signals()
        app.started = True
        app.model.start_timer()
        app.quick_timer()
        self.assertIsNone(app.diagnostic_timer)
        self.assertTrue(app.model.timer.running)

    def test_routing_keeps_live_countdown_load_and_carousel(self):
        app = App.__new__(App)
        app.model = self.model
        app.model.carousel = CarouselOptions(True, ("idle", "main"), 5)
        app.room_rotations, app.room_routers = {}, {}
        app.view_mode = "character"
        app.active_section = "diagnostics"
        app.idle_delays = {}
        app.sync_prism_displays = Mock()
        app.diagnostic_title = Mock()
        app.prism_links = {key: Mock(status="Connected") for key in ("desk", "kitchen")}
        app.prism_devices = {key: SimpleNamespace(name=key, settings=PrismSettings(), routing=Routing()) for key in app.prism_links}
        app.diagnostic_target = "kitchen"
        self.model.start_timer()
        self.model.test_calendar()
        live, preview = self.split()
        actual = Feed.capture(live, True, live.attention(), 12, 2)
        test = Feed.capture(preview, True, preview.attention(), 12, 1)
        self.assertIsNotNone(actual.countdown)
        with patch("deskbuddy.app.time.monotonic", side_effect=[0, 6]):
            app.route_prisms(test, actual, 3, preview, live)
            rooms, *_ = app.route_prisms(test, actual, 3, preview, live)
        self.assertEqual(rooms["desk"].default, "main")
        desk, kitchen = app.prism_links.values()
        desk.set_snapshot.assert_called_with(actual.snapshot, countdown=actual.countdown, load_flags=2, queued_jobs=3)
        kitchen.set_snapshot.assert_called_with(test.snapshot, countdown=actual.countdown, load_flags=1, queued_jobs=3)
        for target, feed in (("desktop", actual), (None, test)):
            app.diagnostic_target = target
            app.route_prisms(test, actual, 3, preview, live)
            for link in (desk, kitchen):
                link.set_snapshot.assert_called_with(feed.snapshot, countdown=actual.countdown,
                                                     load_flags=feed.load, queued_jobs=3)
