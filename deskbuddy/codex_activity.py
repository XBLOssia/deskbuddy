"""Local, opt-in activity transport for Codex command hooks."""

from dataclasses import dataclass
import hmac
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import re
import secrets
import socketserver
import subprocess
from tempfile import NamedTemporaryFile
import threading
import time


SCOPES = ("off", "project", "profile")
HOOK_EVENTS = ("UserPromptSubmit", "Stop", "Interrupt", "SessionEnd")
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
MAX_PACKET = 1024


def resolved_path(value):
    path = Path(value).resolve()
    if path.drive.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + str(path)[8:])
    if path.drive.startswith("\\\\?\\") and path.drive.endswith(":"):
        return Path(str(path)[4:])
    return path


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        temp_path = Path(temporary.name)
        try:
            json.dump(data, temporary, indent=2)
            temporary.write("\n")
            temporary.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


@dataclass(frozen=True)
class ActivityScope:
    mode: str = "off"
    project: str = ""

    def __post_init__(self):
        if self.mode not in SCOPES or not isinstance(self.project, str):
            raise ValueError("Invalid Codex activity scope.")
        if self.mode == "project" and not Path(self.project).is_absolute():
            raise ValueError("Choose an absolute project folder.")

    @classmethod
    def read(cls, path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        if not isinstance(data, dict) or type(data.get("mode")) is not str:
            raise ValueError("Invalid Codex activity settings.")
        return cls(data["mode"], data.get("project", ""))

    def write(self, path):
        write_json(path, {"mode": self.mode, "project": self.project})


def common_git_dir(path):
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return resolved_path(result.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def matches_project(cwd, project, common_dir):
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        return False
    actual = resolved_path(cwd)
    root = resolved_path(project)
    if actual.is_relative_to(root):
        return True
    return bool(common_dir) and common_git_dir(actual) == resolved_path(common_dir)


def activity_event(payload):
    """Drop everything except the event name and opaque identifiers."""
    if not isinstance(payload, dict):
        return None
    event, session, turn = (payload.get(key) for key in ("hook_event_name", "session_id", "turn_id"))
    if event not in HOOK_EVENTS or not isinstance(session, str) or not IDENTIFIER.fullmatch(session):
        return None
    if event == "SessionEnd":
        turn = None
    elif not isinstance(turn, str) or not IDENTIFIER.fullmatch(turn):
        return None
    return event, session, turn


class _ActivityRequest(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            deadline = time.monotonic() + 0.6
            raw = b""
            while len(raw) < MAX_PACKET and b"\n" not in raw:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                self.connection.settimeout(remaining)
                chunk = self.connection.recv(MAX_PACKET - len(raw))
                if not chunk:
                    return
                raw += chunk
            if b"\n" not in raw:
                return
            data = json.loads(raw.partition(b"\n")[0])
            if not isinstance(data, dict):
                return
            token = data.get("token")
            server = self.server
            if not isinstance(token, str) or not token.isascii() or not hmac.compare_digest(token, server.token):
                return
            event = activity_event(data)
            if event is not None:
                server.events.put_nowait(event)
        except (ValueError, OSError, Full, RecursionError):
            return


class ActivityReceiver:
    def __init__(self, endpoint, scope):
        self.endpoint = endpoint
        self.server = socketserver.TCPServer(("127.0.0.1", 0), _ActivityRequest)
        self.server.token = secrets.token_hex(32)
        self.server.events = Queue(maxsize=256)
        try:
            project = resolved_path(scope.project) if scope.mode == "project" else None
            common = common_git_dir(project) if project is not None else None
            write_json(endpoint, {
                "port": self.server.server_address[1], "token": self.server.token, "mode": scope.mode,
                "project": str(project) if project else "", "git_common_dir": str(common) if common else "",
            })
        except (OSError, ValueError):
            self.server.server_close()
            raise
        self.worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.10}, daemon=True)
        self.worker.start()

    def submit(self, event):
        try:
            self.server.events.put_nowait(event)
        except Full:
            return False
        return True

    def drain(self):
        for _ in range(64):
            try:
                yield self.server.events.get_nowait()
            except Empty:
                break

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        try:
            saved = json.loads(self.endpoint.read_text(encoding="utf-8"))
            if isinstance(saved, dict) and saved.get("token") == self.server.token:
                self.endpoint.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
