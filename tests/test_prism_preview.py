import unittest
from unittest.mock import Mock

from deskbuddy.prism_preview import draw_footer, screen_mode


class PrismPreviewTests(unittest.TestCase):
    def footer(self, snapshot, mode="status", **options):
        canvas = Mock()
        canvas.unit.side_effect = lambda value: value
        draw_footer(canvas, snapshot, mode, **options)
        return [(call.args, call.kwargs["text"]) for call in canvas.create_text.call_args_list]

    def test_status_timer_and_pending_alerts(self):
        self.assertEqual(self.footer(("IDLE", "F", 0, 0, 0, 0)),
                         [((120, 213), "IDLE"), ((120, 225), "DONE 00:00")])
        self.assertEqual(self.footer(("INPUT NEEDED", "PD", 3601, 800, 1, 0)),
                         [((16, 215), "INPUT NEEDED"), ((224, 215), "1 ALERT"), ((120, 229), "PAUSED 1:00:01")])
        self.assertEqual(self.footer(("IDLE", "N", 0, 0, 100, 100), "overlay"),
                         [((16, 215), "IDLE"), ((224, 215), "99+ ALERTS")])

    def test_main_clock_uses_short_footer(self):
        snapshot = ("TIMER RUNNING", "RD", 3601, 1000, 3, 3)
        self.assertEqual(self.footer(snapshot, "main"), [((5, 232), "TIMER RUNNING"), ((235, 232), "60:01")])
        self.assertEqual(self.footer(snapshot, "main", offline=True), [((235, 232), "60:01")])

    def test_placement_and_attention(self):
        for symbol, expected in ((True, "overlay"), (False, "status")):
            self.assertEqual(screen_mode("CODEX WORKING", "overlay", symbol, False, False), expected)
        for placement in ("idle", "main", "overlay"):
            self.assertEqual(screen_mode("INPUT NEEDED", placement, True, False, False), "status")
            self.assertEqual(screen_mode("IDLE", placement, True, True, True), "blank")
        self.assertEqual(screen_mode("IDLE", "overlay", True, True, False), "clock")
        self.assertEqual(screen_mode("WORKING / USAGE LOW", "main", True, False, False), "main")

    def test_default_graph_keeps_working_and_yields_to_alerts_and_idle_display(self):
        self.assertEqual(screen_mode("CODEX WORKING", "idle", True, False, False, "gpu", "cpu"), "default_graph")
        self.assertEqual(screen_mode("INPUT NEEDED", "idle", True, False, False, "gpu", "cpu"), "status")
        self.assertEqual(screen_mode("IDLE", "idle", True, True, False, "gpu", "cpu"), "idle_graph")
        self.assertEqual(screen_mode("IDLE", "idle", True, True, False, "", "cpu"), "clock")
        self.assertEqual(screen_mode("IDLE", "idle", True, True, True, "", "cpu"), "blank")
