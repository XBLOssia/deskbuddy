"""Read approval state from a shared local Codex App Server."""

import argparse
from collections import deque
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

from .codex_activity import APPROVAL_STATUS_EVENT, ActivityScope, IDENTIFIER
from .codex_desktop import DesktopActivity
from .paths import data_root


def approval_pending(status):
    """Return None for an unknown status, so it can't clear a live notice."""
    if not isinstance(status, dict):
        return None
    kind = status.get("type")
    if kind in ("idle", "notLoaded", "systemError"):
        return False
    flags = status.get("activeFlags")
    if kind == "active" and isinstance(flags, list) and all(isinstance(flag, str) for flag in flags):
        return "waitingOnApproval" in flags
    return None


def forward_status(endpoint, session, pending):
    if not isinstance(session, str) or not IDENTIFIER.fullmatch(session) or type(pending) is not bool:
        return
    try:
        target = json.loads(endpoint.read_bytes())
        port, token = target["port"], target["token"]
        if type(port) is not int or not 1 <= port <= 65535 or not isinstance(token, str):
            return
        event = {"hook_event_name": APPROVAL_STATUS_EVENT, "session_id": session,
                 "pending": pending, "token": token}
        with socket.create_connection(("127.0.0.1", port), timeout=0.35) as connection:
            connection.sendall((json.dumps(event) + "\n").encode("ascii"))
    except (OSError, ValueError, KeyError, TypeError):
        return


class AppServerReader:
    """JSON-RPC over WebSocket frames carried by Codex's local byte proxy."""

    def __init__(self, read, write, protocol, opcodes, stop=None):
        self.read = read
        self.write = write
        self.protocol = protocol
        self.text, self.continuation, self.close_frame = opcodes
        self.incoming = Queue(maxsize=32)
        self.events = deque()
        self.next_id = 0
        self.stop = stop if stop is not None else threading.Event()
        self.reader_stop = threading.Event()
        self.reader_closed = threading.Event()
        threading.Thread(target=self.read_bytes, daemon=True).start()

    def read_bytes(self):
        try:
            while not self.reader_stop.is_set() and (data := self.read(65_536)):
                while not self.reader_stop.is_set():
                    try:
                        self.incoming.put(data, timeout=0.2)
                        break
                    except Full:
                        pass
        except (OSError, ValueError):
            pass
        finally:
            self.reader_closed.set()

    def flush(self):
        for data in self.protocol.data_to_send():
            if not data:
                raise OSError("The shared App Server closed the WebSocket.")
            self.write(data)

    def receive_event(self, deadline):
        while not self.events:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self.stop.is_set():
                raise OSError("The shared App Server did not answer in time.")
            try:
                chunk = self.incoming.get(timeout=min(0.2, remaining))
            except Empty:
                if self.reader_closed.is_set():
                    raise OSError("The local App Server proxy closed.")
                continue
            self.protocol.receive_data(chunk)
            self.flush()
            self.events.extend(self.protocol.events_received())
        return self.events.popleft()

    def send(self, method, params=None, request_id=None):
        message = {"method": method}
        if params is not None:
            message["params"] = params
        if request_id is not None:
            message["id"] = request_id
        self.protocol.send_text(json.dumps(message).encode("ascii"))
        self.flush()

    def request(self, method, params=None):
        self.next_id += 1
        self.send(method, params, self.next_id)
        deadline = time.monotonic() + 3
        fragments = None
        while not self.stop.is_set() and time.monotonic() < deadline:
            event = self.receive_event(deadline)
            if event.opcode == self.close_frame:
                break
            if event.opcode == self.text:
                fragments = bytearray(event.data)
            elif event.opcode == self.continuation and fragments is not None:
                fragments.extend(event.data)
            else:
                continue
            if not event.fin:
                continue
            try:
                response = json.loads(fragments)
            except (ValueError, RecursionError):
                fragments = None
                continue
            fragments = None
            if (isinstance(response, dict) and type(response.get("id")) is int
                    and response["id"] == self.next_id and ("result" in response or "error" in response)):
                result = response.get("result")
                if isinstance(result, dict):
                    return result
                break
        raise OSError("The shared App Server did not return the expected status data.")

    def connect(self):
        self.protocol.send_request(self.protocol.connect())
        self.flush()
        response = self.receive_event(time.monotonic() + 3)
        if response.status_code != 101 or self.protocol.handshake_exc is not None:
            raise OSError("The shared App Server rejected the WebSocket handshake.")
        self.request("initialize", {"clientInfo": {"name": "deskbuddy_approvals", "version": "1"},
                                    "capabilities": {"experimentalApi": False}})
        self.send("initialized")


def websocket_protocol(uri):
    tools = str(data_root() / ".local" / "approval-tools")
    if Path(tools).is_dir() and tools not in sys.path:
        sys.path.append(tools)
    from websockets.client import ClientProtocol
    from websockets.frames import OP_CLOSE, OP_CONT, OP_TEXT
    from websockets.uri import parse_uri
    return ClientProtocol(parse_uri(uri), max_size=1_048_576), (OP_TEXT, OP_CONT, OP_CLOSE)


def codex_cli():
    """Find Codex in an explicit PATH directory, independent of the working directory."""
    executable = "codex.exe" if os.name == "nt" else "codex"
    for entry in os.get_exec_path():
        directory = Path(entry.strip('"') if os.name == "nt" else entry)
        if directory.is_absolute():
            match = shutil.which(str(directory / executable))
            if match is not None:
                return match
    return None


@contextmanager
def read_server(command, *, stop=None):
    # Windows Python can lack AF_UNIX. Codex provides the local byte transport.
    protocol, opcodes = websocket_protocol("ws://localhost/")
    from websockets.exceptions import WebSocketException
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def write(data):
        process.stdin.write(data)
        process.stdin.flush()

    reader = AppServerReader(process.stdout.read1, write, protocol, opcodes, stop)
    try:
        reader.connect()
        yield reader
    except WebSocketException as exc:
        raise OSError("The shared App Server WebSocket failed.") from exc
    finally:
        reader.reader_stop.set()
        process.stdin.close()
        try:
            process.wait(timeout=0.5 if stop is not None and stop.is_set() else 2)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=2)
        process.stdout.close()


def loopback_port(url):
    parsed = urlsplit(url)
    port = parsed.port
    if (parsed.scheme != "ws" or port is None or not 1 <= port <= 65_535
            or parsed.netloc != f"127.0.0.1:{port}" or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment):
        raise ValueError("Use an explicit ws://127.0.0.1:PORT address.")
    return port


@contextmanager
def read_loopback_server(url, *, stop=None):
    port = loopback_port(url)
    protocol, opcodes = websocket_protocol(url)
    from websockets.exceptions import WebSocketException
    with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        connection.settimeout(None)
        reader = AppServerReader(connection.recv, connection.sendall, protocol, opcodes, stop)
        try:
            reader.connect()
            yield reader
        except WebSocketException as exc:
            raise OSError("The shared App Server WebSocket failed.") from exc
        finally:
            reader.reader_stop.set()
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def loaded_in_scope(reader, selected):
    remaining = set(selected)
    loaded = set()
    cursors = set()
    params = {}
    while remaining:
        page = reader.request("thread/loaded/list", params)
        data = page.get("data")
        if not isinstance(data, list):
            raise OSError("The shared App Server did not return a loaded thread list.")
        matches = remaining.intersection(value for value in data if isinstance(value, str))
        loaded.update(matches)
        remaining.difference_update(matches)
        cursor = page.get("nextCursor")
        if cursor is None:
            break
        if not isinstance(cursor, str) or cursor in cursors:
            raise OSError("The shared App Server returned an invalid pagination cursor.")
        cursors.add(cursor)
        params = {"cursor": cursor}
    return loaded


def poll_approvals(reader, selected, previous):
    pending = set()
    for thread_id in loaded_in_scope(reader, selected):
        result = reader.request("thread/read", {"threadId": thread_id, "includeTurns": False})
        thread = result.get("thread")
        if not isinstance(thread, dict) or thread.get("id") != thread_id:
            raise OSError("The shared App Server returned a different thread.")
        status = approval_pending(thread.get("status"))
        if status or (status is None and thread_id in previous):
            pending.add(thread_id)
    return pending


class ApprovalObserver:
    """Watch the default local socket and own the proxy for the app."""

    def __init__(self, watcher, submit):
        self.watcher = watcher
        self.submit = submit
        self.path = watcher.home / "app-server-control" / "app-server-control.sock"
        self.loopback_url = os.environ.get("DESKBUDDY_APP_SERVER_WS_URL")
        self.status = "Approvals · waiting for a shared local App Server"
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def publish(self, event, sessions):
        for session in sorted(sessions):
            if self.stop.is_set():
                return
            while self.submit((event, session, None)) is False:
                if self.stop.wait(0.05):
                    return

    def watch_connection(self, connection):
        pending = set()
        try:
            with connection as reader:
                self.status = "Approvals · shared App Server connected"
                while not self.stop.is_set():
                    if reader.reader_closed.is_set():
                        raise OSError("The shared App Server connection closed.")
                    selected = set(self.watcher.files.values())
                    current = poll_approvals(reader, selected, pending)
                    self.publish("ApprovalResolved", pending - current)
                    self.publish("ApprovalOpened", current - pending)
                    pending = current
                    self.stop.wait(0.75)
        finally:
            self.publish("ApprovalResolved", pending)

    def run(self):
        while not self.stop.is_set():
            try:
                if self.loopback_url:
                    self.watch_connection(read_loopback_server(self.loopback_url, stop=self.stop))
                elif not self.path.exists():
                    self.status = "Approvals · waiting for a shared local App Server"
                else:
                    executable = codex_cli()
                    if executable is None:
                        self.status = "Approvals · Codex CLI unavailable"
                    else:
                        command = [executable, "app-server", "proxy", "--sock", str(self.path)]
                        self.watch_connection(read_server(command, stop=self.stop))
            except ImportError:
                self.status = "Approvals · WebSocket support is required"
            except (OSError, ValueError, subprocess.TimeoutExpired):
                self.status = "Approvals · shared App Server unavailable"
            self.stop.wait(2)

    def close(self):
        self.stop.set()
        self.worker.join(timeout=0.25)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=data_root() / ".local")
    parser.add_argument("--socket", type=Path, help="Existing local App Server control socket")
    args = parser.parse_args()
    scope_file = args.state_dir / "codex-activity.json"
    endpoint = args.state_dir / "codex-endpoint.json"
    executable = codex_cli()
    if executable is None:
        parser.exit(1, "The Codex CLI was not found in an absolute PATH directory.\n")
    command = [executable, "app-server", "proxy"]
    if args.socket is not None:
        command.extend(("--sock", str(args.socket.resolve())))
    pending = set()
    try:
        with read_server(command) as reader:
            scope = None
            print("Watching live approvals from the shared local App Server.", flush=True)
            while True:
                current = ActivityScope.read(scope_file)
                if scope != current:
                    scope = current
                    watcher = DesktopActivity(scope)
                selected = set(watcher.discover().values()) if scope.mode != "off" else set()
                now_pending = poll_approvals(reader, selected, pending)
                for session in pending - now_pending:
                    forward_status(endpoint, session, False)
                for session in now_pending:
                    forward_status(endpoint, session, True)
                pending = now_pending
                time.sleep(1)
    except KeyboardInterrupt:
        return
    except ImportError:
        parser.exit(1, "Approval alerts require websockets. See the Desk Buddy setup guide.\n")
    except (OSError, sqlite3.Error, ValueError, subprocess.TimeoutExpired):
        parser.exit(1, "Could not read approvals from the shared local App Server. Verify the control socket and watch settings.\n")
    finally:
        for session in pending:
            forward_status(endpoint, session, False)


if __name__ == "__main__":
    main()
