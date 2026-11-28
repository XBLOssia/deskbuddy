from contextlib import nullcontext
from collections import deque
import json
import os
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from deskbuddy.codex_activity import _ActivityRequest, write_json
from deskbuddy.codex_approvals import (
    AppServerReader, ApprovalObserver, approval_pending, codex_cli, forward_status,
    loopback_port, poll_approvals,
)
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot


class ApprovalTest(unittest.TestCase):
    def test_codex_cli_ignores_relative_path_entries(self):
        with TemporaryDirectory() as directory:
            executable = "codex.exe" if os.name == "nt" else "codex"
            candidate = str(Path(directory) / executable)
            with patch("deskbuddy.codex_approvals.os.get_exec_path", return_value=["", ".", "tools", directory]), patch(
                "deskbuddy.codex_approvals.shutil.which", return_value=candidate,
            ) as which:
                self.assertEqual(codex_cli(), candidate)
            which.assert_called_once_with(candidate)

    def test_trial_url_accepts_only_an_explicit_ipv4_loopback_listener(self):
        self.assertEqual(loopback_port("ws://127.0.0.1:4500"), 4500)
        for url in ("ws://192.0.2.10:4500", "ws://localhost:4500", "wss://127.0.0.1:4500",
                    "ws://user@127.0.0.1:4500", "ws://127.0.0.1:4500/?mode=x", "ws://127.0.0.1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                loopback_port(url)

    def test_reader_ignores_server_request_and_accepts_fragmented_result(self):
        reader = AppServerReader.__new__(AppServerReader)
        reader.next_id = 0
        reader.stop = Event()
        reader.text, reader.continuation, reader.close_frame = 1, 0, 8
        frames = deque([
            SimpleNamespace(opcode=1, fin=True, data=b'{"id":1,"method":"server/request"}'),
            SimpleNamespace(opcode=1, fin=False, data=b'{"id":1,"result":'),
            SimpleNamespace(opcode=9, fin=True, data=b'ping'),
            SimpleNamespace(opcode=0, fin=True, data=b'{"data":[]}}'),
        ])
        reader.receive_event = lambda _deadline: frames.popleft()
        reader.send = Mock()
        self.assertEqual(reader.request("thread/loaded/list", {}), {"data": []})
        reader.send.assert_called_once_with("thread/loaded/list", {}, 1)

    def test_poll_reads_only_loaded_threads_in_scope(self):
        reader = Mock()
        reader.request.side_effect = [
            {"data": ["outside"], "nextCursor": "next"},
            {"data": ["in-scope"]},
            {"thread": {"id": "in-scope", "status": {"type": "active", "activeFlags": ["waitingOnApproval"]}}},
        ]
        self.assertEqual(poll_approvals(reader, {"in-scope", "unloaded"}, {"unloaded"}), {"in-scope"})
        self.assertEqual(reader.request.call_args_list, [
            call("thread/loaded/list", {}),
            call("thread/loaded/list", {"cursor": "next"}),
            call("thread/read", {"threadId": "in-scope", "includeTurns": False}),
        ])
        self.assertIsNone(approval_pending({"type": "active"}))
        self.assertFalse(approval_pending({"type": "active", "activeFlags": ["waitingOnUserInput"]}))
        self.assertFalse(approval_pending({"type": "idle"}))

    def test_observer_connects_when_socket_appears_and_clears_on_resolution(self):
        with TemporaryDirectory() as directory:
            home = Path(directory)
            watcher = SimpleNamespace(home=home, files={home / "history.jsonl": "in-scope"})
            notices = Queue()
            waiting, disconnected = Event(), Event()
            waiting.set()
            reader = Mock()
            reader.reader_closed = disconnected

            def request(method, params):
                if method == "thread/loaded/list":
                    return {"data": ["outside", "in-scope"]}
                self.assertEqual(params, {"threadId": "in-scope", "includeTurns": False})
                return {"thread": {"id": "in-scope", "status": {
                    "type": "active", "activeFlags": ["waitingOnApproval"] if waiting.is_set() else [],
                }}}

            reader.request.side_effect = request
            executable = str(home / "codex")
            with patch.dict("os.environ", {"DESKBUDDY_APP_SERVER_WS_URL": ""}), patch(
                    "deskbuddy.codex_approvals.codex_cli", return_value=executable), patch(
                    "deskbuddy.codex_approvals.read_server", side_effect=lambda *_args, **_kwargs: nullcontext(reader)
            ) as connect:
                observer = ApprovalObserver(watcher, notices.put)
                try:
                    self.assertIn("waiting", observer.status)
                    connect.assert_not_called()
                    observer.path.parent.mkdir()
                    observer.path.touch()
                    self.assertEqual(notices.get(timeout=5), ("ApprovalOpened", "in-scope", None))
                    self.assertIn("connected", observer.status)
                    self.assertEqual(connect.call_args.args[0], [
                        executable, "app-server", "proxy", "--sock", str(observer.path),
                    ])
                    waiting.clear()
                    self.assertEqual(notices.get(timeout=4), ("ApprovalResolved", "in-scope", None))
                    waiting.set()
                    self.assertEqual(notices.get(timeout=4), ("ApprovalOpened", "in-scope", None))
                    disconnected.set()
                    self.assertEqual(notices.get(timeout=4), ("ApprovalResolved", "in-scope", None))
                finally:
                    observer.close()
                    observer.worker.join(timeout=2)
                self.assertFalse(observer.worker.is_alive())

    def test_loopback_packet_filters_scope_and_clears_input(self):
        with TemporaryDirectory() as directory:
            endpoint = Path(directory) / "endpoint.json"
            write_json(endpoint, {"port": 12345, "token": "fixture"})
            request = _ActivityRequest.__new__(_ActivityRequest)
            request.server = SimpleNamespace(token="fixture", thread_id="", events=Queue(),
                                             includes_approval_thread=lambda thread: thread == "watched")
            model = Model()

            def deliver(thread, pending):
                with patch("deskbuddy.codex_approvals.socket.create_connection") as connect:
                    forward_status(endpoint, thread, pending)
                    connect.assert_called_once_with(("127.0.0.1", 12345), timeout=0.35)
                    send = connect.return_value.__enter__.return_value.sendall
                    packet = send.call_args.args[0]
                    self.assertEqual(set(json.loads(packet)), {"hook_event_name", "session_id", "pending", "token"})
                request.connection = Mock()
                request.connection.recv.return_value = packet
                request.handle()

            deliver("outside", True)
            self.assertTrue(request.server.events.empty())
            deliver("watched", True)
            model.codex_event(*request.server.events.get_nowait())
            self.assertEqual(display_snapshot(model, False), ("INPUT NEEDED", "N", 0, 0, 1, 0))
            self.assertFalse(model.acknowledge(model.attention().foreground.key))
            model.codex_event("QuestionOpened", "watched", "form")
            deliver("watched", False)
            model.codex_event(*request.server.events.get_nowait())
            self.assertEqual(display_snapshot(model, False), ("INPUT NEEDED", "N", 0, 0, 1, 0))
            self.assertIn("question", model.attention().foreground.key)
            model.codex_event("QuestionResolved", "watched", "form")
            self.assertEqual(display_snapshot(model, False), ("IDLE", "N", 0, 0, 0, 0))
