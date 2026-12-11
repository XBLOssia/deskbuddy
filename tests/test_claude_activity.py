import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from deskbuddy.claude_activity import CLAUDE_EVENTS, configure_hooks, receiver
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot, display_state


class ClaudeActivityTests(unittest.TestCase):
    def test_install_is_idempotent_and_remove_preserves_other_local_preferences(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            local = project / ".claude" / "settings.local.json"
            local.parent.mkdir()
            existing = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "example"}]}]},
                        "permissions": {"defaultMode": "default"}}
            local.write_text(json.dumps(existing), encoding="utf-8")
            endpoint = project / "it's local" / "claude-endpoint.json"
            self.assertTrue(configure_hooks(project, endpoint))
            self.assertFalse(configure_hooks(project, endpoint))
            settings = json.loads(local.read_text(encoding="utf-8"))
            self.assertEqual(set(settings["hooks"]), set(CLAUDE_EVENTS))
            self.assertIn("it''s local", settings["hooks"]["Stop"][-1]["hooks"][0]["command"])
            self.assertTrue(configure_hooks(project, endpoint, remove=True))
            self.assertEqual(json.loads(local.read_text(encoding="utf-8")), existing)

    def test_authenticated_receiver_limits_events_to_the_watched_project(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "watched"
            project.mkdir()
            other = root / "other"
            other.mkdir()
            endpoint = root / "endpoint.json"
            link = receiver(endpoint, project)
            try:
                settings = json.loads(endpoint.read_text(encoding="utf-8"))

                def send(cwd, event, token=settings["token"]):
                    with socket.create_connection(("127.0.0.1", settings["port"]), timeout=1) as conn:
                        payload = {"token": token, "hook_event_name": event, "cwd": str(cwd),
                                   "session_id": "example", "prompt": "ignored"}
                        conn.sendall((json.dumps(payload) + "\n").encode())

                send(other, "Stop")
                send(project, "Stop", token="wrong")
                send(project, "PermissionRequest")
                send(project, "UserPromptSubmit")
                end, received = monotonic() + 2, []
                while monotonic() < end and not received:
                    received.extend(link.drain())
                    sleep(.01)
                self.assertEqual(received, [("UserPromptSubmit", "example")])
            finally:
                link.close()
            self.assertFalse(endpoint.exists())

    def test_sources_coexist_and_claude_reply_is_kept_until_acknowledged(self):
        model = Model()
        self.assertTrue(model.claude_event("UserPromptSubmit", "same"))
        self.assertFalse(model.claude_event("UserPromptSubmit", "same"))
        self.assertEqual(display_state(model), "CLAUDE WORKING")
        model.codex_event("UserPromptSubmit", "same", "turn")
        self.assertEqual(model.counts()[0], 2)
        self.assertEqual(display_state(model), "CODEX WORKING")
        self.assertTrue(model.claude_event("Stop", "same"))
        self.assertFalse(model.claude_event("Stop", "same"))
        snapshot = display_snapshot(model, False)
        self.assertEqual(snapshot[0], "CLAUDE READY")
        self.assertEqual(snapshot[4:], (1, 0))
        model.acknowledge(model.attention().foreground.key)
        self.assertEqual(display_state(model), "CODEX WORKING")
        model.clear_codex_activity()
        model.claude_event("UserPromptSubmit", "same")
        self.assertTrue(model.claude_event("Interrupt", "same"))
        self.assertFalse(model.claude_event("Stop", "same"))
        self.assertEqual(display_state(model), "CLAUDE INTERRUPTED")
        self.assertEqual(model.counts()[2], 0)
        model.claude_event("SessionEnd", "same")
        self.assertEqual(display_state(model), "IDLE")
