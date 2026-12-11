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
        options = ClockOptions(face="analog", hands="sword", legend="dive", date="4:30", seconds=True,
                               placement="overlay", transparent=True)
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

    def test_clock_placement_changes_without_reupload_and_legacy_fallback(self):
        for supported in (True, False):
            link = PrismLink.__new__(PrismLink)
            link.lock, link.wake = Lock(), Event()
            link.key = "fixture"
            link.clock_config = link.clock_installed = link.clock_modes_supported = None
            link.clock_supported = True
            def exchange(command):
                if isinstance(command, str) and "MODES" in command:
                    return b"OK MODES" if supported else b"ERR"
                return b"OK CLOCK"
            link.exchange = Mock(side_effect=exchange)
            for placement, transparent, mode in (("main", False, 1), ("overlay", True, 3),
                                                  ("overlay", False, 2), ("idle", False, 0)):
                link.set_idle_clock(7, b"artwork", placement=placement, transparent=transparent)
                link.sync_idle_clock(link.clock_config)
                suffix = f"\t7\t{mode}\n" if mode and supported else "\t7\n"
                self.assertTrue(link.exchange.call_args.args[0].endswith(suffix))
                self.assertEqual(bool(link.clock_status), bool(mode and not supported))
            self.assertEqual(sum(isinstance(c.args[0], bytes) for c in link.exchange.call_args_list), 1)

    def test_transparent_overlay_preserves_symbol_under_digits(self):
        now = datetime(2026, 12, 9, 10, 8, 24)
        try:
            image, _, _, _ = image_tools()
        except ImportError:
            self.skipTest("Clock artwork requires Pillow.")
        backed = ClockArtwork(ClockOptions(placement="overlay", seconds=True), None)
        clear = ClockArtwork(ClockOptions(placement="overlay", seconds=True, transparent=True), None)
        self.assertEqual(backed.overlay_tile(now).getchannel("A").getextrema(), (255, 255))
        tile = clear.overlay_tile(now)
        self.assertEqual(tile.getpixel((0, 0))[3], 0)
        self.assertEqual(tile.getchannel("A").getextrema(), (0, 255))

    def test_analog_overlay_dims_only_the_icon_and_tracks_the_hands(self):
        try:
            image_tools()
        except ImportError:
            self.skipTest("Clock artwork requires Pillow.")
        options = ClockOptions(face="analog", placement="overlay", legend="dive", hands="sword", seconds=True)
        art = ClockArtwork(options, None)
        now = datetime(2026, 12, 10, 10, 9, 30)
        tile = art.overlay_tile(now)
        self.assertEqual(tile.size, (240, 208))
        self.assertEqual(tile.getpixel((35, 40)), (0, 0, 0, 148))
        self.assertEqual(tile.getpixel((120, 13)), (255, 245, 223, 255))
        self.assertEqual(tile.getpixel((120, 180)), (255, 210, 156, 255))
        self.assertNotEqual(art.overlay_tile(now.replace(second=45)).getpixel((120, 180)),
                            tile.getpixel((120, 180)))

    def test_artwork_matches_fixed_firmware_layout_and_pose_timing(self):
        try:
            image_tools()
        except ImportError:
            self.skipTest("Clock artwork requires Pillow.")
        artwork = ClockArtwork(ClockOptions(face="analog", date="4:30", seconds=True), None)
        payload = artwork.payload()
        self.assertEqual(payload[:6], b"IC\x01\x01\x01\x02")
        # The prism reads each artwork pixel as a little-endian RGB565 word.
        self.assertEqual(payload[6:8], bytes.fromhex("41 00"))  # dark background
        tick = 6 + 2 * (31 * 240 + 120)
        self.assertEqual(payload[tick:tick+2], bytes.fromhex("5f 86"))  # blue dial tick
        self.assertEqual(len(payload), 249262)
        self.assertEqual(date_position("4:30"), (145, 128))
        self.assertEqual(pet_pose(850, True), (93, 2))
        self.assertEqual(pet_pose(850, False), (120, 0))
        preview = artwork.preview(datetime(2026, 12, 18, 10, 8, 42), offline=True, milliseconds=850)
        self.assertEqual(preview.size, (240, 240))
