"""Local roster and USB pairing for independently connected prisms."""

from dataclasses import dataclass, replace
from ipaddress import ip_address
import json
from pathlib import Path
import re
from secrets import token_hex
import socket
import time
from uuid import uuid4

from .codex_activity import write_json
from .alert_rules import Routing
from .prism import load_pairing
from .prism_settings import PrismSettings
from .prism_update import usb_reply


PRIMARY = "primary"


@dataclass(frozen=True)
class PrismDevice:
    id: str
    name: str
    directory: Path
    settings: PrismSettings = PrismSettings()
    # Retry returning to USB control even if the board was offline at reset.
    brightness_managed: bool = False
    routing: Routing = Routing()

    @property
    def pairing(self):
        return load_pairing(self.directory / "prism.json")

    def usb_details(self):
        try:
            data = json.loads((self.directory / "prism.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "", ""
        if not isinstance(data, dict):
            return "", ""
        return str(data.get("port", "")), str(data.get("mac", "")).upper()


class PrismDevices:
    def __init__(self, directory):
        self.root = Path(directory)
        self.path = self.root / "prism-devices.json"

    def read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {"version": 1, "devices": []}
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("devices"), list):
            raise ValueError("Invalid prism list.")
        devices = {}
        for row in data["devices"]:
            if not isinstance(row, dict):
                raise ValueError("Invalid prism entry.")
            identity = row.get("id")
            if (not isinstance(identity, str) or identity != PRIMARY and not re.fullmatch("[0-9a-f]{32}", identity)
                    or identity in devices):
                raise ValueError("Invalid prism identity.")
            name = self.check_name(row.get("name"), devices)
            directory = self.root if identity == PRIMARY else self.root / "prisms" / identity
            settings = PrismSettings.restore(row.get("display", {}))
            managed = row.get("brightness_managed", False)
            if type(managed) is not bool:
                raise ValueError("Invalid brightness preferences.")
            devices[identity] = PrismDevice(identity, name, directory, settings, managed,
                                            Routing.restore(row.get("routing", {})))
        # Keep the existing pairing and wireless-update enrollment in place.
        if PRIMARY not in devices and load_pairing(self.root / "prism.json"):
            names = {device.name.casefold() for device in devices.values()}
            name = "Prism"
            suffix = 2
            while name.casefold() in names:
                name = f"Prism {suffix}"
                suffix += 1
            devices = {PRIMARY: PrismDevice(PRIMARY, name, self.root), **devices}
        return devices

    @staticmethod
    def check_name(name, devices, *, excluding=None):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40 or not name.isprintable():
            raise ValueError("Enter a prism name of 1–40 printable characters.")
        name = name.strip()
        if any(device.id != excluding and device.name.casefold() == name.casefold() for device in devices.values()):
            raise ValueError("Choose a different name for this prism.")
        return name

    def write(self, devices):
        write_json(self.path, {"version": 1, "devices": [
            {"id": device.id, "name": device.name, "display": device.settings.saved(),
             "brightness_managed": device.brightness_managed, "routing": device.routing.saved()}
            for device in devices.values()]})

    def set_routing(self, identity, routing):
        devices = self.read()
        devices[identity] = replace(devices[identity], routing=routing)
        self.write(devices)

    def set_display(self, identity, settings):
        devices = self.read()
        original = devices[identity]
        devices[identity] = replace(original, settings=settings,
                                    brightness_managed=original.brightness_managed or settings.brightness is not None)
        self.write(devices)

    def rename(self, identity, name):
        devices = self.read()
        original = devices[identity]
        name = self.check_name(name, devices, excluding=identity)
        devices[identity] = replace(original, name=name)
        self.write(devices)

    def change_address(self, identity, address):
        host = str(ip_address(address.strip()))
        devices = self.read()
        target = devices.pop(identity)
        pairing = target.pairing
        if not pairing:
            raise ValueError("This prism has no saved pairing.")
        reject_existing(devices, host, "")
        if caps(host, pairing[1]) != b"OK V6":
            raise ValueError("The prism at that address did not confirm its pairing.")
        path = target.directory / "prism.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        write_json(path, {**data, "host": host})

    def add(self, name, host, key, port, mac):
        devices = self.read()
        name = self.check_name(name, devices)
        host = str(ip_address(host))
        if not re.fullmatch(r"[0-9a-f]{32}", key) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac):
            raise ValueError("Invalid USB prism pairing details.")
        mac = mac.upper()
        reject_existing(devices, host, mac)
        identity = uuid4().hex
        directory = self.root / "prisms" / identity
        write_json(directory / "prism.json", {"host": host, "key": key, "port": port, "mac": mac})
        devices[identity] = PrismDevice(identity, name, directory)
        self.write(devices)
        return identity


def reject_existing(devices, host, mac):
    for prism in devices.values():
        pairing = prism.pairing
        if (pairing and ip_address(pairing[0]) == ip_address(host)) or (mac and prism.usb_details()[1] == mac):
            raise ValueError(f"{prism.name} is already paired.")


def caps(host, key):
    with socket.create_connection((host, 4210), timeout=1.5) as conn:
        conn.settimeout(1.5)
        conn.sendall(f"{key}\tCAPS\n".encode("ascii"))
        with conn.makefile("rb") as reply:
            return reply.readline(17).strip()


def pair_usb_prism(serial, port, devices):
    """Pair the board named by its USB port and verify the same board over Wi-Fi."""
    with serial.Serial(port=port, baudrate=115200, timeout=.15, write_timeout=2) as board:
        time.sleep(2)
        board.reset_input_buffer()
        board.write(b"S\n")
        response = usb_reply(board)
        if not response.startswith(b"OK "):
            raise ValueError("Connect this prism to Wi-Fi before pairing.")
        host = str(ip_address(response[3:].decode("ascii")))
        board.write(b"M\n")
        response = usb_reply(board)
        if not re.fullmatch(rb"OK (?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", response):
            raise ValueError("Could not read the USB prism's Wi-Fi MAC.")
        mac = response[3:].decode("ascii").upper()
        reject_existing(devices, host, mac)
        key = token_hex(16)
        if caps(host, key) != b"ERR":
            raise ValueError("The prism at this address did not respond as expected.")
        # Recognize a legacy prism even if its router assigned a new address.
        for prism in devices.values():
            pairing = prism.pairing
            if pairing and caps(host, pairing[1]) == b"OK V6":
                raise ValueError(f"{prism.name} is already paired at a new address. Update its address first.")
        board.write(f"K {key}\n".encode("ascii"))
        if usb_reply(board) != b"OK paired" or caps(host, key) != b"OK V6":
            raise ValueError("The new pairing could not be verified. Check Wi-Fi and try pairing again.")
        return host, key, mac
