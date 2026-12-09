from dataclasses import asdict
from datetime import datetime
from threading import Event, Lock
import unittest
from unittest.mock import Mock

from deskbuddy.idle_clock import ClockArtwork, ClockOptions, date_position, image_tools, pet_pose
from deskbuddy.model import Model
from deskbuddy.prism import PrismLink


class IdleClockTests(unittest.TestCase):
    def test_defaults_and_persistence_with_old_sleep_preferences(self):
        saved = Model().snapshot()
        saved.pop("idle_clock")
        saved["prism_idle_sleep"] = True
        model = Model.restore(saved)
        self.assertTrue(model.prism_idle_sleep)
        self.assertEqual(model.idle_clock, ClockOptions())
        options = ClockOptions(face="analog", hands="sword", legend="dive", date="4:30", seconds=True)
        saved["idle_clock"] = asdict(options)
        self.assertEqual(Model.restore(saved).idle_clock, options)
        saved["idle_clock"]["date"] = "5"
        with self.assertRaises(ValueError):
            Model.restore(saved)

    def test_idle_clock_sync_dispatches_once_and_recovers_after_board_loses_artwork(self):
        link = PrismLink.__new__(PrismLink)
        link.lock, link.wake = Lock(), Event()
        link.key = "fixture"
        link.clock_config = link.clock_installed = link.clock_supported = None
        link.exchange = Mock(return_value=b"OK CLOCK")
        payload = b"ICfixture"
        link.set_idle_clock(5, payload)
        link.sync_idle_clock(link.clock_config)
        self.assertEqual(link.exchange.call_args_list[1].args[0], b"fixture\tCLOCK DATA\n"+payload)
        self.assertTrue(link.exchange.call_args.args[0].endswith("\t5\n"))
        self.assertEqual(link.exchange.call_count, 3)
        link.sync_idle_clock(link.clock_config)
        self.assertEqual(link.exchange.call_count, 3)
        link.next_clock_sync = 0
        link.exchange.return_value = b"ERR"
        link.sync_idle_clock(link.clock_config)
        self.assertIsNone(link.clock_installed)
        link.exchange.return_value = b"OK CLOCK"
        link.sync_idle_clock(link.clock_config)
        self.assertEqual(link.exchange.call_args_list[-2].args[0], b"fixture\tCLOCK DATA\n"+payload)
        link.set_idle_clock()
        link.sync_idle_clock(link.clock_config)
        link.exchange.assert_called_with("fixture\tCLOCK OFF\n")

    def test_artwork_matches_fixed_firmware_layout_and_pose_timing(self):
        try:
            image_tools()
        except ImportError:
            self.skipTest("Clock artwork requires Pillow.")
        artwork = ClockArtwork(ClockOptions(face="analog", date="4:30", seconds=True), None)
        payload = artwork.payload()
        self.assertEqual(payload[:6], b"IC\x01\x01\x01\x02")
        self.assertEqual(len(payload), 249262)
        self.assertEqual(date_position("4:30"), (145, 128))
        self.assertEqual(pet_pose(850, True), (93, 2))
        self.assertEqual(pet_pose(850, False), (120, 0))
        preview = artwork.preview(datetime(2026, 12, 18, 10, 8, 42), offline=True, milliseconds=850)
        self.assertEqual(preview.size, (240, 240))
