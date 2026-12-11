import unittest
from unittest.mock import Mock, patch

from deskbuddy.lm_studio import MAX_RESPONSE_BYTES, server_status
from deskbuddy.model import Model


class LMStudioTest(unittest.TestCase):
    def test_local_probe_handles_availability_and_recovery(self):
        with patch("deskbuddy.lm_studio.HTTPConnection") as connect:
            client = connect.return_value
            for code, body, status in (
                    (200, b'{"object":"list","data":[]}', "Online"),
                    (401, b"", "Access restricted"), (403, b"", "Access restricted"),
                    (302, b"", "Offline"), (503, b"", "Offline"),
                    (200, b"<html/>", "Unavailable"), (200, b'{"data":1}', "Unavailable"),
                    (200, b" " * (MAX_RESPONSE_BYTES + 1), "Unavailable"),
                    (200, b'{"object":"list","data":[{"id":"fixture"}]}', "Online")):
                with self.subTest(code=code, status=status):
                    response = client.getresponse.return_value = Mock(status=code)
                    response.read.return_value = body
                    self.assertEqual(server_status(1234), status)
                    connect.assert_called_with("127.0.0.1", 1234, timeout=2)
                    client.request.assert_called_with("GET", "/v1/models", headers={"Accept": "application/json"})
                    if code == 200:
                        response.read.assert_called_once_with(MAX_RESPONSE_BYTES + 1)
                    else:
                        response.read.assert_not_called()
            client.request.side_effect = TimeoutError()
            self.assertEqual(server_status(1234), "Offline")
            self.assertEqual(client.close.call_count, 10)

    def test_new_and_existing_profiles_default_off_and_save_only_the_port(self):
        data = Model().snapshot()
        self.assertEqual(data.pop("lm_studio_port"), 0)
        model = Model.restore(data)
        self.assertEqual(model.lm_studio_port, 0)
        model.lm_studio_port = 4321
        self.assertEqual(Model.restore(model.snapshot()).lm_studio_port, 4321)
        for port in (True, -1, 65536, "1234"):
            with self.assertRaises(ValueError):
                Model.restore(dict(data, lm_studio_port=port))
