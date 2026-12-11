import unittest
from unittest.mock import Mock

from deskbuddy.carousel import CarouselOptions, CarouselRotation
from deskbuddy.model import Model
from deskbuddy.prism import PrismLink


class CarouselTests(unittest.TestCase):
    def test_rotates_in_saved_order_and_keeps_dwell_when_interrupted(self):
        options = CarouselOptions(True, ("split", "main", "idle"), 5)
        rotation = CarouselRotation()
        self.assertEqual(rotation.view(options, 0), "split")
        self.assertEqual(rotation.view(options, 4), "split")
        self.assertEqual(rotation.view(options, 5), "main")
        self.assertEqual(rotation.view(options, 7, paused=True), "main")
        self.assertEqual(rotation.view(options, 47, paused=True), "main")
        self.assertEqual(rotation.view(options, 49), "main")
        self.assertEqual(rotation.view(options, 51), "main")
        self.assertEqual(rotation.view(options, 52), "idle")
        self.assertEqual(rotation.view(options, 57), "split")

    def test_settings_round_trip_and_validate_views_and_dwell(self):
        model = Model()
        self.assertFalse(model.carousel.enabled)
        model.carousel = CarouselOptions(True, ("cpu", "gpu_pet"), 20)
        model.keep_default_display = True
        restored = Model.restore(model.snapshot())
        self.assertEqual(restored.carousel, model.carousel)
        self.assertTrue(restored.keep_default_display)
        for views, seconds in ((["cpu"], 20), (["cpu", "cpu"], 20), (["cpu", "invalid"], 20),
                               (["cpu", "main"], 4), (["cpu", "main"], 301)):
            with self.subTest(views=views, seconds=seconds), self.assertRaises(ValueError):
                CarouselOptions.restore({"enabled": True, "views": views, "seconds": seconds})

    def test_prism_sync_negotiates_hold_without_reuploading_clock_art(self):
        for result, minutes in ((b"OK HOLD", 0), (b"ERR", 1440)):
            with self.subTest(hold=result):
                link = PrismLink.__new__(PrismLink)
                link.key = "fixture"
                link.clock_supported = True
                link.clock_modes_supported = True
                link.clock_hold_supported = None
                link.clock_installed = (5, b"art", 1)
                link.exchange = Mock(side_effect=[result, b"OK CLOCK"])
                link.sync_idle_clock((0, b"art", 1))
                self.assertEqual(link.exchange.call_args_list[0].args[0], "fixture\tCLOCK HOLD\n")
                self.assertTrue(link.exchange.call_args_list[1].args[0].endswith(f"\t{minutes}\t1\n"))
                self.assertEqual(link.clock_installed, (0, b"art", 1))
                self.assertEqual(bool(link.clock_status), minutes != 0)
