"""Read only the running and pending counts from a local ComfyUI queue."""

from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import json
from threading import Event, Thread


DEFAULT_PORT = 8000
POLL_SECONDS = 3
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class QueueReport:
    reachable: bool | None = None
    running: int = 0
    queued: int = 0


def read_queue(port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Choose a valid local ComfyUI port.")
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/queue", headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            return QueueReport(False)
        data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            return QueueReport(False)
        queue = json.loads(data)
        if not isinstance(queue, dict):
            return QueueReport(False)
        running, pending = queue.get("queue_running"), queue.get("queue_pending")
        if not isinstance(running, list) or not isinstance(pending, list):
            return QueueReport(False)
        return QueueReport(True, len(running), len(pending))
    except (HTTPException, OSError, ValueError, RecursionError):
        return QueueReport(False)
    finally:
        connection.close()


class ComfyUIMonitor:
    def __init__(self, port):
        self.port = port
        self.snapshot = QueueReport()
        self.stop = Event()
        Thread(target=self.run, daemon=True, name="Desk Buddy ComfyUI").start()

    def run(self):
        while not self.stop.is_set():
            self.snapshot = read_queue(self.port)
            self.stop.wait(POLL_SECONDS)

    def close(self):
        self.stop.set()
