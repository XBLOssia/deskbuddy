"""Experimental local-network output to a paired prism."""
import ipaddress
import json
import math
import re
import socket
import threading
import time
from pathlib import Path

STATES = {"IDLE", "WORKING TEST", "TIMER RUNNING", "INPUT TEST", "NAME TEST", "TIMER DONE", "REPLY TEST"}

def display_state(model):
    queue = model.queue()
    if queue:
        return {"name": "NAME TEST", "input": "INPUT TEST", "reply": "REPLY TEST",
                "timer": "TIMER DONE"}[queue[0].kind]
    working, waiting, _ = model.counts()
    if waiting:
        return "INPUT TEST"
    if working:
        return "WORKING TEST"
    return "TIMER RUNNING" if model.timer.running else "IDLE"

def display_snapshot(model, started):
    timer = model.timer
    if not started:
        return (display_state(model), 'N', 0, 0)
    reading = timer.reading(model.clock())
    seconds = min(3_599_999, max(0, math.ceil(reading)))
    # Match the displayed whole second and avoid sending five updates per second.
    fraction = max(0, min(1000, round(1000 * seconds / timer.duration)))
    phase = 'F' if timer.finished else ('R' if timer.running else 'P') + timer.mode[0].upper()
    return (display_state(model), phase, seconds, fraction)

def load_pairing(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ipaddress.ip_address(data["host"])
        if not re.fullmatch(r"[0-9a-f]{32}", data["key"]):
            raise ValueError("invalid key")
        return data["host"], data["key"]
    except (OSError, ValueError, TypeError, KeyError):
        return None

class PrismLink:
    def __init__(self, host, key):
        self.host, self.key = host, key
        self.snapshot = ("IDLE", "N", 0, 0)
        self.status = "Connecting"
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def set_snapshot(self, snapshot):
        if snapshot[0] in STATES and snapshot != self.snapshot:
            self.snapshot = snapshot
            self.wake.set()

    def run(self):
        while not self.stop_event.is_set():
            self.wake.clear()
            try:
                with socket.create_connection((self.host, 4210), timeout=2) as sock:
                    sock.settimeout(2)
                    state, phase, seconds, fraction = self.snapshot
                    sock.sendall(f"{self.key}\tV2\t{state}\t{phase}\t{seconds}\t{fraction}\n".encode("ascii"))
                    if sock.recv(16).strip() != b"OK":
                        raise OSError("prism rejected message")
                self.status = "Connected"
            except OSError:
                self.status = "Disconnected; retrying"
            self.wake.wait(5)

    def close(self):
        self.stop_event.set()
        self.wake.set()
