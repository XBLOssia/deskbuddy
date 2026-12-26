from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from deskbuddy.app import App
from deskbuddy.idle_graphs import EMPTY_HISTORY
from deskbuddy.model import Model
from deskbuddy.prism_devices import PrismDevices
from deskbuddy.prism_settings import PrismSettings
from deskbuddy.quiet_hours import QuietHours


class PrismSettingsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = PrismDevices(Path(directory.name))
        self.first = self.store.add("Desk", "192.0.2.1", "a"*32, "COM7", "00:00:00:00:00:01")
        self.second = self.store.add("Kitchen", "192.0.2.2", "b"*32, "COM8", "00:00:00:00:00:02")

    def test_sparse_settings_survive_rename_and_follow_changed_defaults(self):
        custom = PrismSettings(brightness=0, quiet=QuietHours(True), pulses=False, motion=False)
        self.store.set_display(self.first, custom)
        self.store.rename(self.first, "Office")
        devices = self.store.read()
        self.assertEqual(devices[self.first].settings, custom)
        self.assertEqual(devices[self.second].settings.saved(), {})
        model = Model()
        model.idle_graph = "cpu_pet"
        model.prism_idle_minutes = 12
        model.prism_pulses = True
        room = devices[self.first].settings.resolve(model, "symbol", "gpu")
        self.assertEqual((room.brightness, room.view, room.minutes, room.graphs),
                         (0, "symbol", 12, ("cpu_pet", "gpu")))
        self.assertFalse(room.pulses or room.motion)
        self.assertTrue(room.quiet.enabled)
        self.assertEqual(custom.resolve(model, "character", "main").placement, "main")

    def test_invalid_overrides_rejected(self):
        for data in ({"brightness": -1}, {"brightness": True}, {"brightness": 101}, {"minutes": 0},
                     {"minutes": 1441}, {"idle": "oops"}, {"default": "blank"}, {"view": []},
                     {"quiet": {"start": "25:00"}}, {"pulses": 0}, {"unknown": 1}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                PrismSettings.restore(data)

    def test_fixed_brightness_excluded_from_schedule_and_disable_then_reset_offline(self):
        app = App.__new__(App)
        app.prism_devices_store = self.store
        app.schedule_config = app.schedule = None
        app.schedule_error = ""
        self.store.set_display(self.first, PrismSettings(brightness=0))
        app.prism_links = {}
        with patch("deskbuddy.app.PrismLink", side_effect=lambda *_: MagicMock()):
            app.reload_prisms()
            first, second = app.prism_links.values()
            second.set_schedule.assert_not_called()
            app.clear_prism_schedule()
            first.set_schedule.assert_called_once_with(0, "fixed_0")
            second.set_schedule.assert_called_once_with(None, None, force_clear=True)
            app.schedule = MagicMock()
            app.schedule.target.return_value = ("day", 70, "day")
            app.update_brightness_schedule()
            first.set_schedule.assert_called_once_with(0, "fixed_0")
            second.set_schedule.assert_called_with(70, "day")
            self.store.set_display(self.first, PrismSettings())
            app.schedule = None
            app.prism_links = {}
            app.reload_prisms()
            app.prism_links[self.first].set_schedule.assert_called_once_with(None, None, force_clear=True)
            app.prism_links[self.second].set_schedule.assert_not_called()

    def test_different_layouts_share_art_and_reset_independently(self):
        app = App.__new__(App)
        app.model, app.pet = Model(), None
        app.model.idle_graph = "split"
        app.model.prism_idle_minutes = 7
        app.model.prism_pulses = True
        app.prism_links = {self.first: MagicMock(), self.second: MagicMock()}
        first, second = app.prism_links.values()
        custom = PrismSettings(view="symbol", default="cpu", idle="blank", minutes=1,
                               quiet=QuietHours(True), motion=False)

        def sync(settings):
            self.store.set_display(self.first, settings)
            app.prism_devices = self.store.read()
            rooms = {k: d.settings.resolve(app.model, "character", "main") for k, d in app.prism_devices.items()}
            app.sync_prism_displays(rooms, EMPTY_HISTORY)

        with patch("deskbuddy.app.ClockArtwork") as art, patch("deskbuddy.app.graph_png", return_value=b"png"):
            sync(custom)
            first.set_display_mode.assert_called_with("symbol")
            first.set_alert_pulses.assert_called_with(True, custom.quiet)
            first.set_usage_animation.assert_called_with(False)
            first.set_idle_sleep.assert_called_with(1)
            first.set_idle_graph.assert_called_with(0, "cpu", b"png", main=True)
            second.set_display_mode.assert_called_with("character")
            second.set_idle_sleep.assert_called_with(0)
            second.set_idle_graph.assert_any_call(7, "split", b"png", main=False)
            sync(PrismSettings())
            for setting in ("display_mode", "alert_pulses", "usage_animation", "idle_sleep", "idle_clock", "idle_graph"):
                self.assertEqual(getattr(first, "set_"+setting).call_args, getattr(second, "set_"+setting).call_args)
            art.assert_called_once()
