import json
import unittest
from unittest.mock import Mock, patch

from deskbuddy.comfyui import QueueReport, read_queue
from deskbuddy.connectivity import connection_issue
from deskbuddy.model import Model
from deskbuddy.prism import display_state


class ComfyUITest(unittest.TestCase):
    def test_reads_loopback_queue_and_keeps_only_counts(self):
        job = [1, "fixture-job", {"10": {"private": "workflow contents"}}]
        response = Mock(status=200)
        response.read.return_value = json.dumps({"queue_running": [job], "queue_pending": [job, job]}).encode()
        with patch("deskbuddy.comfyui.HTTPConnection") as connect:
            client = connect.return_value
            client.getresponse.return_value = response
            self.assertEqual(read_queue(8188), QueueReport(True, 1, 2))
            connect.assert_called_once_with("127.0.0.1", 8188, timeout=2)
            client.request.assert_called_once_with("GET", "/queue", headers={"Accept": "application/json"})
            client.close.assert_called_once()

    def test_unavailable_or_invalid_queue_reports_offline(self):
        with patch("deskbuddy.comfyui.HTTPConnection") as connect:
            client = connect.return_value
            for status, body in ((302, b""), (503, b""), (200, b"not JSON"),
                                 (200, b'{"queue_running":[],"queue_pending":{}}')):
                with self.subTest(status=status, body=body):
                    client.getresponse.return_value = Mock(status=status, read=Mock(return_value=body))
                    self.assertEqual(read_queue(8188), QueueReport(False))
            client.request.side_effect = TimeoutError()
            self.assertEqual(read_queue(8188), QueueReport(False))

    def test_comfy_states_coexist_with_alerts_and_are_transient(self):
        model = Model()
        model.comfyui = QueueReport(True, 1, 3)
        self.assertEqual(model.mood(), "working")
        self.assertEqual(display_state(model), "COMFYUI WORKING")
        model.comfyui = QueueReport(True, 0, 3)
        self.assertEqual(display_state(model), "COMFYUI QUEUED")
        model.test_calendar()
        self.assertEqual(display_state(model), "CALENDAR TEST")
        self.assertEqual(model.comfyui.queued, 3)
        model.clear_simulations()
        model.comfyui = QueueReport(False)
        model.connection_issue = connection_issue(True, {"ComfyUI": False})
        self.assertEqual(display_state(model), "COMFYUI OFFLINE")
        self.assertEqual(model.mood(), "connection")
        model.comfyui_port = 8188
        restored = Model.restore(model.snapshot())
        self.assertEqual(restored.comfyui_port, 8188)
        self.assertIsNone(restored.comfyui)
        self.assertEqual(Model().comfyui_port, 0)
