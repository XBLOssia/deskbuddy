from contextlib import contextmanager
from hashlib import sha256
import hmac
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from deskbuddy import prism_update as update


class FakeSocket:
    def __init__(self, response=b""):
        self.response = response
        self.written = []
        self.timeout = 4

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def gettimeout(self):
        return self.timeout

    def settimeout(self, timeout):
        self.timeout = timeout

    def sendall(self, data):
        self.written.append(bytes(data))

    def recv(self, count):
        count = min(count, 9)
        out, self.response = self.response[:count], self.response[count:]
        return out


class PrismUpdateTest(unittest.TestCase):
    def test_continuous_unterminated_data_cannot_hold_usb_forever(self):
        board = Mock()
        board.read.return_value = b"."
        with self.assertRaisesRegex(update.FirmwareUpdateError, "install Desk Buddy firmware"):
            update.check_setup_firmware(board)
        board.write.assert_called_once_with(b"OTACAPS?\n")
        self.assertLessEqual(board.read.call_count, 257)

    def test_usb_deadline_rejects_a_partial_success_without_line_break(self):
        board = BytesIO(b"OK 1")
        with patch.object(update.time, "monotonic", side_effect=[0, 1, 2, 3, 4, 5]):
            with self.assertRaisesRegex(update.FirmwareUpdateError, "did not respond"):
                update.usb_reply(board, 5)

    def test_usb_checks_complete_lines_and_leaves_the_next_reply_available(self):
        board = Mock()
        board.read.side_effect = BytesIO(b"boot\r\nOK " + update.PRODUCT + b"\r\nERR not connected\n").read
        update.check_setup_firmware(board)
        self.assertEqual(update.usb_reply(board), b"ERR not connected")
        self.assertIn("COM8", update.usb_error("COM8", OSError("PermissionError(13, 'Access is denied.')")))

    def test_only_complete_prism_application_images_are_accepted(self):
        data = bytearray(340)
        data[0], data[12], data[23] = 0xE9, 9, 1
        data[32:36] = b"\x32\x54\xcd\xab"
        data[176:208] = b"b" * 32
        data[250:250 + len(update.PRODUCT)] = update.PRODUCT
        image = bytes(data) + sha256(data).digest()
        with tempfile.TemporaryDirectory() as directory:
            payload = Path(directory) / "firmware.bin"
            payload.write_bytes(image)
            self.assertEqual(update.read_image(payload).build, b"b" * 32)
            payload.write_bytes(image[:-1])
            with self.assertRaisesRegex(update.FirmwareUpdateError, "incomplete or damaged"):
                update.read_image(payload)
            payload.write_bytes(b"\xff" * 4096 + image)
            with self.assertRaisesRegex(update.FirmwareUpdateError, "application image"):
                update.read_image(payload)

    def test_authenticated_hello_accepts_fragmentation_and_binds_the_nonce(self):
        key = b"k" * 32
        nonce = b"n" * 16
        proof = update.PROOF.pack(update.MAGIC, b"d" * 16, 4096, 0x10000, b"b" * 32)
        signature = hmac.digest(key, b"G" + nonce + proof, "sha256")
        wire = FakeSocket(proof + signature)
        with patch.object(update.socket, "create_connection", return_value=wire):
            with patch.object(update.secrets, "token_bytes", return_value=nonce):
                with update.session("192.0.2.10", key) as (_, returned, device):
                    self.assertEqual(returned, nonce)
                    self.assertEqual(device.partition, 0x10000)
            wire.response = proof + signature
            with patch.object(update.secrets, "token_bytes", return_value=b"r" * 16):
                with self.assertRaisesRegex(update.FirmwareUpdateError, "authenticated"):
                    with update.session("192.0.2.10", key):
                        self.fail("replayed greeting was accepted")

    def test_install_verifies_a_different_partition_with_the_expected_build(self):
        image = update.FirmwareImage(b"application" * 4096, b"b" * 32)
        original = update.Device(b"d" * 16, 1310720, 0x10000, b"a" * 32)
        rebooted = update.Device(b"e" * 16, 1310720, 0x150000, image.build)
        wire = FakeSocket(b"RK")
        stages = iter((original, original, rebooted))

        @contextmanager
        def session(*args, **kwargs):
            yield wire, b"n" * 16, next(stages)

        with patch.object(update, "session", session), patch.object(update.time, "sleep"):
            result = update.install("192.0.2.10", b"k" * 32, image)
        self.assertEqual(result, rebooted)
        self.assertEqual(wire.written[0][4:36], sha256(image.data).digest())
        self.assertEqual(b"".join(wire.written[1:]), image.data)


if __name__ == "__main__":
    unittest.main()
