from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from deskbuddy.app import App
from deskbuddy.carousel import CarouselOptions
from deskbuddy.alert_rules import AlertRules, Routing
from deskbuddy.codex_usage import UsageProbe, UsageReading, UsageTransition
from deskbuddy.comfyui import QueueReport
from deskbuddy.diagnostics import Feed, activity
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot
from deskbuddy.prism_settings import PrismSettings
from deskbuddy.routing import RoomPlayback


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
        self.model.services.modes["comfyui"] = "stay"
        self.model.comfyui = QueueReport(False)
        live, preview = self.split(connection_preview="network")
        self.assertEqual(display_snapshot(live, False)[0], "COMFYUI OFFLINE")
        self.assertEqual(display_snapshot(preview, False)[0], "WORKING TEST")
        self.assertEqual(preview.service_badges, 1)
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

    def test_usage_returns_to_graph_and_rotates_without_restarting_closure(self):
        self.model.carousel = CarouselOptions(True, ("split", "idle", "main"), 5)
        room, fixed = RoomPlayback(), RoomPlayback()
        out = UsageReading("exhausted")

        def show(reading=out, *, desk=False):
            live, _ = self.split(UsageProbe(True, reading))
            feed = Feed.capture(live, False, live.attention(), 0, 0)
            prefs = PrismSettings(default="cpu" if desk else None, idle="keep")
            routing = Routing(rules=AlertRules(usage_seconds=5)) if desk else Routing()
            return (fixed if desk else room).frame(prefs, routing, "character", live, feed, 0, self.now)

        self.assertEqual(show().output.feed.snapshot[0], "CODEX OUT OF USAGE")
        self.now += 14
        self.assertEqual(show(desk=True).output.feed.snapshot[0], "IDLE")
        self.assertFalse(show().usage_parked)
        self.now += 1
        frame = show()
        self.assertEqual((frame.layout.default, frame.output.feed.snapshot[0]), ("split", "IDLE"))
        self.assertEqual(frame.output.model.mood(), "exhausted")
        self.now += 5
        frame = show()
        self.assertEqual((frame.layout.default, frame.output.feed.snapshot[0]), ("idle", "CODEX OUT OF USAGE"))
        self.assertFalse(frame.layout.motion)
        self.now += 5
        self.assertEqual(show().layout.default, "main")
        self.model.codex_event("QuestionOpened", "watched", "a")
        self.assertEqual(show().output.feed.snapshot[0], "INPUT NEEDED")
        self.model.dismiss_all()
        show(None)
        self.now += 60
        self.assertTrue(show().usage_parked)
        self.assertEqual(show(UsageReading("ok", available=True)).output.feed.snapshot[0], "USAGE RESTORED")
        self.model.codex_event("UserPromptSubmit", "watched", "turn")
        self.assertEqual(show().output.feed.snapshot[0], "WORKING / USAGE OUT")
        self.now += 15
        self.assertEqual(show().output.feed.snapshot[0], "CODEX WORKING")

    def paired_app(self):
        app = App.__new__(App)
        app.model = self.model
        app.model.carousel = CarouselOptions(True, ("idle", "main"), 5)
        app.playback, app.sample_rooms = {}, {}
        app.slide_preview = False
        app.usage_preview = app.load_preview = app.connection_preview = None
        app.view_mode = "character"
        app.sync_prism_displays = Mock()
        app.prism_links = {key: Mock(status="Connected") for key in ("desk", "kitchen")}
        app.prism_devices = {key: SimpleNamespace(name=key, settings=PrismSettings(), routing=Routing()) for key in app.prism_links}
        app.diagnostic_target = "desktop"
        return app

    def test_desktop_alert_does_not_pause_real_rotation_or_wake_a_sleeping_room(self):
        app = self.paired_app()
        app.prism_devices["kitchen"].settings = PrismSettings(default="idle", idle="blank", minutes=1)
        self.model.test_name()
        live, preview = self.split()
        actual = Feed.capture(live, False, live.attention(), 0, 0)
        test = Feed.capture(preview, False, preview.attention(), 0, 0)
        with patch("deskbuddy.app.time.monotonic", side_effect=[0, 66, 67]):
            app.route_prisms(test, actual, 0, preview, live)
            rooms, samples, _, testing = app.route_prisms(test, actual, 0, preview, live)
            self.assertTrue(testing)
            self.assertEqual(rooms["desk"].default, "main")
            self.assertEqual(samples["desk"].slide, 0)
            self.assertFalse(samples["kitchen"].idle_due)
            self.assertEqual(samples["kitchen"].output.feed.snapshot[0], "NAME TEST")
            for link in app.prism_links.values():
                self.assertTrue(all(call.args[0] == actual.snapshot for call in link.set_snapshot.call_args_list))
            _, frames, _, testing = app.route_prisms(actual, actual, 0, live, live)
            self.assertFalse(testing)
            self.assertTrue(frames["kitchen"].idle_due)
            self.assertEqual(frames["desk"].slide, 1)
            self.assertFalse(app.sample_rooms)

    def test_desktop_tiles_honor_independent_source_filters(self):
        app = self.paired_app()
        app.prism_devices["desk"].routing = Routing(("name", "comfyui"))
        self.model.test_name()
        live, preview = self.split()
        actual = Feed.capture(live, False, live.attention(), 0, 0)
        test = Feed.capture(preview, False, preview.attention(), 0, 0)
        _, tiles, _, _ = app.route_prisms(test, actual, 3, preview, live)
        self.assertEqual(tiles["desk"].output.feed.snapshot[0], "IDLE")
        self.assertEqual(tiles["desk"].output.queued, 0)
        self.assertEqual(tiles["kitchen"].output.feed.snapshot[0], "NAME TEST")
        self.assertEqual(tiles["kitchen"].output.queued, 3)

    def test_routing_keeps_live_countdown_load_and_carousel(self):
        app = self.paired_app()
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
            rooms, tiles, _, testing = app.route_prisms(test, actual, 3, preview, live)
            self.assertTrue(testing)
            self.assertEqual(tiles["desk"].output.feed.snapshot, test.snapshot)
            self.assertEqual(tiles["kitchen"].output.feed.snapshot, test.snapshot)
            for link in (desk, kitchen):
                link.set_snapshot.assert_called_with(feed.snapshot, countdown=actual.countdown,
                                                     load_flags=feed.load, queued_jobs=3)
