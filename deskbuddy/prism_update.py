"""Paired, authenticated firmware updates for a local Desk Buddy prism."""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import socket
import struct
import tempfile
import time


PORT = 4211
MAGIC = b"DBO1"
PRODUCT = b"DeskBuddyPrismOTA1"
NONCE_BYTES = 16
MAX_IMAGE_BYTES = 16 * 1024 * 1024
PROOF = struct.Struct("!4s16sII32s")


class FirmwareUpdateError(ValueError):
    pass


@dataclass(frozen=True)
class FirmwareImage:
    data: bytes
    build: bytes


@dataclass(frozen=True)
class Device:
    challenge: bytes
    capacity: int
    partition: int
    build: bytes


def read_image(path):
    with Path(path).open("rb") as stream:
        image = stream.read(MAX_IMAGE_BYTES + 1)
    # ESP32-S3 image header, first segment header, then esp_app_desc_t.
    if (not 288 <= len(image) <= MAX_IMAGE_BYTES or image[0] != 0xE9 or
            image[12:14] != b"\x09\x00" or image[32:36] != b"\x32\x54\xcd\xab" or
            image[23] != 1 or not any(image[176:208]) or PRODUCT not in image):
        raise FirmwareUpdateError("Choose a Desk Buddy prism application image (prism_test.ino.bin).")
    if hashlib.sha256(image[:-32]).digest() != image[-32:]:
        raise FirmwareUpdateError("The firmware file is incomplete or damaged.")
    return FirmwareImage(image, image[176:208])


def pairing_fingerprint(pairing_key):
    return hashlib.sha256(bytes.fromhex(pairing_key)).digest()


def update_key(local_dir, pairing_key):
    record = Path(local_dir) / "prism-update.key"
    try:
        with record.open("rb") as stream:
            payload = stream.read(65)
    except FileNotFoundError:
        return None
    if len(payload) != 64 or not hmac.compare_digest(payload[:32], pairing_fingerprint(pairing_key)):
        return None
    return payload[32:]


def provision(local_dir, pairing_key, port):
    from firmware.prism_test.setup_prism import serial

    board = serial.Serial(port=None, baudrate=115200, timeout=0.2, write_timeout=2)
    board.port, board.dtr, board.rts = port, False, False
    with board:
        board.reset_input_buffer()
        board.write(b"OTACAPS?\n")
        if usb_reply(board) != b"OK " + PRODUCT:
            raise FirmwareUpdateError("Install the wireless-update firmware over USB first.")
        key = update_key(local_dir, pairing_key)
        if key is None:
            key = secrets.token_bytes(32)
            directory = Path(local_dir)
            directory.mkdir(parents=True, exist_ok=True)
            # Keep the USB port open while saving so two enrollments for the
            # same board cannot choose different keys. Save before the board
            # write so enrollment is recoverable if its reply is lost.
            staged = None
            try:
                with tempfile.NamedTemporaryFile(dir=directory, suffix=".key", delete=False) as stream:
                    staged = Path(stream.name)
                    stream.write(pairing_fingerprint(pairing_key) + key)
                    stream.flush()
                    os.fsync(stream.fileno())
                staged.replace(directory / "prism-update.key")
            finally:
                if staged is not None:
                    staged.unlink(missing_ok=True)
        board.write(b"OTASET\t" + pairing_key.encode("ascii") + b"\t" + key.hex().encode("ascii") + b"\n")
        answer = usb_reply(board)
        if answer != b"OK update enabled":
            if answer == b"ERR USB prism does not match this pairing":
                raise FirmwareUpdateError("The USB prism does not match your paired prism.")
            raise FirmwareUpdateError("The prism could not save wireless update setup.")


def usb_reply(board, timeout=4):
    """Read complete replies even if a different firmware streams without LF."""
    deadline = time.monotonic() + timeout
    line = bytearray()
    while time.monotonic() < deadline:
        # Serial.readline() can wait forever if each byte arrives before
        # the per-read timeout. Never accept a partial OK as confirmation.
        byte = board.read(1)
        if byte == b"\n":
            reply = bytes(line).strip()
            if reply.startswith((b"OK ", b"ERR ")):
                return reply
            line.clear()
        elif byte:
            line.extend(byte)
            if len(line) > 256:
                raise FirmwareUpdateError(
                    "Unexpected USB data. Check the port and install Desk Buddy firmware on a new prism first.")
    raise FirmwareUpdateError("The prism did not respond. Check its USB cable and port.")


def check_setup_firmware(board):
    """Confirm Desk Buddy is listening before sending network credentials."""
    board.write(b"OTACAPS?\n")
    if usb_reply(board) != b"OK " + PRODUCT:
        raise FirmwareUpdateError("Check the port and install current Desk Buddy firmware before Wi-Fi setup.")


def usb_error(port, exc):
    # pyserial wraps the Windows PermissionError inside SerialException.
    if isinstance(exc, PermissionError) or "PermissionError(13," in str(exc):
        return (f"Windows denied access to {port}. Wait for USB setup to finish and close "
                "any serial monitor using this port, then retry.")
    return str(exc)


def receive(sock, count):
    data = bytearray()
    timeout = sock.gettimeout()
    deadline = time.monotonic() + timeout
    try:
        while len(data) < count:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("The prism update response timed out.")
            sock.settimeout(remaining)
            chunk = sock.recv(count - len(data))
            if not chunk:
                raise ConnectionError("The prism closed the update connection.")
            data.extend(chunk)
    finally:
        sock.settimeout(timeout)
    return bytes(data)


@contextmanager
def session(host, key, timeout=4):
    nonce = secrets.token_bytes(NONCE_BYTES)
    with socket.create_connection((host, PORT), timeout=timeout) as sock:
        sock.sendall(MAGIC + nonce)
        reply = receive(sock, PROOF.size + 32)
        proof, signature = reply[:PROOF.size], reply[PROOF.size:]
        if not hmac.compare_digest(signature, hmac.digest(key, b"G" + nonce + proof, "sha256")):
            raise FirmwareUpdateError("The prism could not be authenticated. Check the pairing and USB setup.")
        marker, challenge, capacity, partition, build = PROOF.unpack(proof)
        if marker != MAGIC or not 0 < capacity <= MAX_IMAGE_BYTES:
            raise FirmwareUpdateError("The prism returned an unsupported update response.")
        yield sock, nonce, Device(challenge, capacity, partition, build)


def authorize(sock, key, nonce, device, image):
    if len(image.data) > device.capacity:
        raise FirmwareUpdateError("The firmware file is too large for this prism.")
    metadata = struct.pack("!I", len(image.data)) + hashlib.sha256(image.data).digest()
    signature = hmac.digest(key, b"I" + nonce + device.challenge + metadata, "sha256")
    sock.sendall(metadata + signature)
    if receive(sock, 1) != b"R":
        raise FirmwareUpdateError("The prism declined the update. Its current firmware is still running.")


def install(host, key, image, status=lambda message: None, *, reconnect_seconds=55):
    try:
        with session(host, key) as (sock, nonce, original):
            authorize(sock, key, nonce, original, image)
            sock.settimeout(7)
            view = memoryview(image.data)
            for offset in range(0, len(view), 32768):
                sock.sendall(view[offset:offset + 32768])
                status(f"Sending firmware… {min(100, (offset + 32768) * 100 // len(view))}%")
            try:
                if receive(sock, 1) != b"K":
                    raise FirmwareUpdateError("The prism rejected the firmware. Its current firmware is still running.")
            except OSError:
                # A reboot can close the socket before the final byte arrives.
                # Only the authenticated response from the new slot proves success.
                pass
    except OSError as exc:
        raise FirmwareUpdateError("The update connection was interrupted. Check that the prism is online and try again.") from exc

    status("Waiting for the prism to reconnect…")
    deadline = time.monotonic() + reconnect_seconds
    while time.monotonic() < deadline:
        try:
            with session(host, key, timeout=min(2, max(.1, deadline - time.monotonic()))) as (_, _, current):
                if current.partition != original.partition and current.build == image.build:
                    return current
        except OSError:
            pass
        time.sleep(.5)
    raise FirmwareUpdateError("The new firmware could not be confirmed. Check the prism before retrying.")
