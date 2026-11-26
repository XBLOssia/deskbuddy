"""Experimental local-network output to a paired prism."""
import ipaddress
import json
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
        self.state = "IDLE"
        self.status = "Connecting"
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def set_state(self, state):
        if state in STATES and state != self.state:
            self.state = state
            self.wake.set()

    def run(self):
        while not self.stop_event.is_set():
            try:
                with socket.create_connection((self.host, 4210), timeout=2) as sock:
                    sock.settimeout(2)
                    sock.sendall(f"{self.key}\t{self.state}\n".encode("ascii"))
                    if sock.recv(16).strip() != b"OK":
                        raise OSError("prism rejected message")
                self.status = "Connected"
            except OSError:
                self.status = "Disconnected; retrying"
            self.wake.wait(5)
            self.wake.clear()

    def close(self):
        self.stop_event.set()
        self.wake.set()
