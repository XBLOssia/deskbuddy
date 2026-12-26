import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from deskbuddy.app import App
from deskbuddy.codex_activity import write_json
from deskbuddy.model import Model
from deskbuddy.prism_devices import PRIMARY, PrismDevices, pair_usb_prism


class PrismDevicesTests(unittest.TestCase):
    def test_legacy_pairing_and_ota_stay_in_place_when_second_prism_is_named(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = {"host": "192.0.2.10", "key": "a" * 32}
            write_json(root / "prism.json", legacy)
            ota = root / "prism-update.key"
            ota.write_bytes(b"existing-fixture")
            store = PrismDevices(root)
            self.assertEqual(list(store.read()), [PRIMARY])
            second = store.add("Kitchen", "192.0.2.11", "b" * 32, "COM8", "00:00:00:00:00:01")
            store.rename(PRIMARY, "Desk")
            reopened = PrismDevices(root).read()
            self.assertEqual([device.name for device in reopened.values()], ["Desk", "Kitchen"])
            self.assertEqual(reopened[second].pairing, ("192.0.2.11", "b" * 32))
            self.assertEqual(reopened[second].usb_details()[0], "COM8")
            self.assertEqual(json.loads((root / "prism.json").read_text()), legacy)
            self.assertEqual(ota.read_bytes(), b"existing-fixture")
            self.assertNotEqual(reopened[second].directory, reopened[PRIMARY].directory)
            self.assertNotIn(legacy["key"], store.path.read_text())
            with self.assertRaisesRegex(ValueError, "already paired"):
                store.add("Other", legacy["host"], "c" * 32, "COM9", "00:00:00:00:00:02")
            with self.assertRaisesRegex(ValueError, "different name"):
                store.rename(second, "desk")

    def test_usb_read_checks_for_duplicates_before_writing_a_new_key(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            write_json(root / "prism.json", {"host": "192.0.2.10", "key": "a" * 32})
            devices = PrismDevices(root).read()
            serial = MagicMock()
            board = serial.Serial.return_value.__enter__.return_value
            usb = [b"OK 192.0.2.11", b"OK 00:00:00:00:00:01"]
            with patch("deskbuddy.prism_devices.time.sleep"), patch("deskbuddy.prism_devices.usb_reply",
                    side_effect=usb), patch("deskbuddy.prism_devices.caps", side_effect=[b"ERR", b"OK V6"]):
                with self.assertRaisesRegex(ValueError, "already paired at a new address"):
                    pair_usb_prism(serial, "COM8", devices)
            self.assertEqual([call.args[0] for call in board.write.call_args_list], [b"S\n", b"M\n"])
            board.reset_mock()
            with patch("deskbuddy.prism_devices.time.sleep"), patch("deskbuddy.prism_devices.usb_reply",
                    side_effect=[*usb, b"OK paired"]), patch("deskbuddy.prism_devices.caps",
                    side_effect=[b"ERR", b"ERR", b"OK V6"]):
                host, key, mac = pair_usb_prism(serial, "COM8", devices)
            self.assertEqual((host, mac), ("192.0.2.11", "00:00:00:00:00:01"))
            board.write.assert_called_with(f"K {key}\n".encode())

    def test_reconnect_address_preserves_pairing_and_checks_the_selected_prism(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = PrismDevices(root)
            kitchen = store.add("Kitchen", "192.0.2.11", "b" * 32, "COM8", "00:00:00:00:00:01")
            with patch("deskbuddy.prism_devices.caps", return_value=b"ERR"):
                with self.assertRaisesRegex(ValueError, "did not confirm"):
                    store.change_address(kitchen, "192.0.2.12")
            self.assertEqual(store.read()[kitchen].pairing[0], "192.0.2.11")
            with patch("deskbuddy.prism_devices.caps", return_value=b"OK V6") as probe:
                store.change_address(kitchen, "192.0.2.12")
                probe.assert_called_once_with("192.0.2.12", "b" * 32)
            self.assertEqual(store.read()[kitchen].pairing, ("192.0.2.12", "b" * 32))

    def test_two_prisms_finishing_the_same_run_produce_one_notice(self):
        app = App.__new__(App)
        app.model = Model()
        app.model.start_timer()
        run = app.model.countdown_run
        first, second = MagicMock(), MagicMock()
        first.take_finished_countdown.side_effect = [run, None]
        second.take_finished_countdown.side_effect = [run, None]
        app.prism_links = {"primary": first, "second": second}
        self.assertTrue(app.consume_prism_completions())
        self.assertFalse(app.consume_prism_completions())
        self.assertEqual(len(app.model.queue()), 1)
        self.assertEqual(app.model.queue()[0].count, 1)
