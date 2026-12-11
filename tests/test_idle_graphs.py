from io import BytesIO
import unittest
from unittest.mock import Mock

from deskbuddy.idle_clock import image_tools
from deskbuddy.idle_graphs import EMPTY_HISTORY, GRAPH_MAX_BYTES, GRAPH_MODES, graph_art, graph_png
from deskbuddy.model import Model
from deskbuddy.prism import PrismLink


class IdleGraphTests(unittest.TestCase):
    def test_settings_keep_legacy_idle_choice_and_store_all_graph_modes(self):
        model = Model()
        saved = model.snapshot()
        saved.pop("idle_graph")
        saved.pop("default_graph")
        saved["prism_idle_sleep"] = True
        self.assertTrue(Model.restore(saved).prism_idle_sleep)
        self.assertEqual(Model.restore(saved).idle_graph, "")
        self.assertEqual(Model.restore(saved).default_graph, "")
        for mode in GRAPH_MODES:
            model.idle_graph = mode
            model.default_graph = "split" if mode != "split" else "cpu"
            restored = Model.restore(model.snapshot())
            self.assertEqual(restored.idle_graph, mode)
            self.assertEqual(restored.default_graph, model.default_graph)

    def test_live_history_uploads_fit_and_keep_graph_gaps(self):
        try:
            images, _, _, _ = image_tools()
        except ImportError:
            self.skipTest("Pillow is required for preview artwork.")
        fixture = tuple((i * 3 % 101, None if 20 <= i <= 30 else i * 7 % 101) for i in range(61))
        for mode in GRAPH_MODES:
            with self.subTest(mode=mode):
                data = graph_png(mode, fixture)
                self.assertLessEqual(len(data), GRAPH_MAX_BYTES)
                with images.open(BytesIO(data)) as sent:
                    self.assertEqual(sent.size, (240, 240))
                    self.assertEqual(sent.convert("RGB").tobytes(), graph_art(mode, fixture).convert("RGB").tobytes())
                self.assertNotEqual(data, graph_png(mode, EMPTY_HISTORY))
        # A column in the GPU gap has no plot fill.
        rgb = graph_art("gpu", fixture).convert("RGB")
        self.assertEqual(rgb.getpixel((114, 183)), (0, 0, 0))

    def test_prism_deduplicates_uploads_and_supports_older_firmware(self):
        link = PrismLink.__new__(PrismLink)
        link.key = "fixture"
        link.graph_supported = [None, None]
        link.graph_installed = [None, None]
        link.graph_status = ["", ""]
        config = (5, 1, b"chart")
        link.exchange = Mock(return_value=b"ERR")
        link.sync_idle_graph(config)
        self.assertIn("newer", link.graph_status[0])
        self.assertEqual(link.exchange.call_count, 1)
        link.graph_supported[0] = None
        link.exchange = Mock(return_value=b"OK GRAPH")
        link.sync_idle_graph(config)
        link.sync_idle_graph(config)
        self.assertEqual(link.exchange.call_count, 2)
        self.assertEqual(link.exchange.call_args.args[0], b"fixture\tGRAPH 5\t5\t1\nchart")
        link.sync_idle_graph((0, 0, None))
        self.assertEqual(link.exchange.call_args.args[0], "fixture\tGRAPH OFF\n")
        main = (0, 2, b"main chart")
        link.sync_idle_graph(main, main=True)
        self.assertEqual(link.exchange.call_args_list[-2].args[0], "fixture\tGRAPH MAIN CAPS\n")
        self.assertEqual(link.exchange.call_args.args[0], b"fixture\tGRAPH MAIN 10\t0\t2\nmain chart")
        link.sync_idle_graph(config)
        self.assertEqual(link.graph_installed, [config, main])
        link.sync_idle_graph((0, 0, None), main=True)
        self.assertEqual(link.exchange.call_args.args[0], "fixture\tGRAPH MAIN OFF\n")
        self.assertEqual(link.graph_installed[0], config)
