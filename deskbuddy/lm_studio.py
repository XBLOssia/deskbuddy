"""Monitor availability of the local LM Studio model-list endpoint."""

from http.client import HTTPConnection, HTTPException
import json
from threading import Event, Thread

DEFAULT_PORT = 1234
MAX_RESPONSE_BYTES = 1024 * 1024


def server_status(port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Choose a valid local LM Studio port.")
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/v1/models", headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status in (401, 403):
            return "Access restricted"
        if response.status != 200:
            return "Offline"
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) <= MAX_RESPONSE_BYTES:
            listing = json.loads(body)
            if isinstance(listing, dict) and listing.get("object") == "list" and isinstance(listing.get("data"), list):
                return "Online"
        return "Unavailable"
    except (HTTPException, OSError):
        return "Offline"
    except (ValueError, RecursionError):
        return "Unavailable"
    finally:
        connection.close()


class LMStudioMonitor:
    def __init__(self, port):
        self.port = port
        self.status = "Checking…"
        self.stop = Event()
        Thread(target=self.run, daemon=True, name="Desk Buddy LM Studio").start()

    def run(self):
        while not self.stop.is_set():
            self.status = server_status(self.port)
            self.stop.wait(5)

    def close(self):
        self.stop.set()
