from contextlib import closing
import base64
import json
from datetime import datetime, timezone
import os
from pathlib import Path
from queue import Queue
import shlex
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from deskbuddy.codex_activity import ActivityReceiver, ActivityScope, _ActivityRequest, activity_event, matches_project, parse_thread_reference, write_json
from deskbuddy.codex_desktop import DesktopActivity, LEGACY_READ_SETTLE_SECONDS, recent_desktop_threads
from deskbuddy.codex_hook import _hook_commands, configure_hooks, forward
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot


class CodexActivityTest(unittest.TestCase):
    def test_thread_reference_accepts_local_codex_links_and_rejects_other_routes(self):
        expected = "chosen-thread"
        for text in (expected, "codex://threads/chosen-thread", " CODEX://THREADS/chosen-thread\n"):
            with self.subTest(text=text):
                self.assertEqual(parse_thread_reference(text), expected)
        for text in ("", "codex://threads/", "codex://settings/chosen-thread",
                     "codex://threads/chosen-thread/other", "codex://threads/chosen-thread?view=1",
                     "codex://threads/chosen-thread#part", "codex://threads/chosen%2Dthread",
                     "https://example.com/threads/chosen-thread"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_thread_reference(text)

    def test_hook_receiver_bounds_total_request_time(self):
        request = _ActivityRequest.__new__(_ActivityRequest)
        request.connection = MagicMock()
        request.connection.recv.return_value = b' '
        with patch('deskbuddy.codex_activity.time.monotonic', side_effect=(12, 12.1, 12.5, 12.7)):
            request.handle()
        self.assertEqual(request.connection.recv.call_count, 2)
        timeouts = request.connection.settimeout.call_args_list
        self.assertLess(timeouts[-1].args[0], timeouts[0].args[0])

    def test_hook_shell_quotes_paths_as_literal_arguments(self):
        paths = ('/example/python folder/python', '/example/test $(literal)/hook.py', "/example/it's local/endpoint.json")
        command, _ = _hook_commands(*paths, 'project', windows=False)
        self.assertEqual(shlex.split(command), [paths[0], '-I', paths[1], 'run', paths[2], 'project'])
        paths = (r'C:\Example;Name\python.exe', r'C:\Example\hook.py', r'C:\Example!\endpoint.json')
        command, _ = _hook_commands(*paths, 'project', windows=True)
        prefix, encoded = command.rsplit(' ', 1)
        self.assertTrue(prefix.endswith('-EncodedCommand'))
        invocation = base64.b64decode(encoded).decode('utf-16-le')
        self.assertEqual(invocation, f"& '{paths[0]}' '-I' '{paths[1]}' 'run' '{paths[2]}' 'project'")

    def test_desktop_watcher_reads_only_new_scoped_lifecycle_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            sessions = root / "sessions"
            sessions.mkdir()
            project = root / "selected"
            project.mkdir()
            start = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
            db = root / "state_5.sqlite"
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("""CREATE TABLE threads (
                    id, cwd, rollout_path, originator, source, archived, updated_at)""")
                for session, cwd, origin, source in (
                    ("watched", project, "Codex Desktop", "vscode"),
                    ("outside", root / "selected-other", "Codex Desktop", "vscode"),
                    ("cli", project, "codex_exec", "exec"),
                    ("guardian", project, "Codex Desktop", '{"subagent":{"other":"guardian"}}'),
                ):
                    path = sessions / (session + ".jsonl")
                    filename = "\\\\?\\" + str(path) if os.name == "nt" else str(path)
                    conn.execute("INSERT INTO threads VALUES (?, ?, ?, ?, ?, 0, ?)",
                                 (session, str(cwd), filename, origin, source, int(start.timestamp())))
                    rows = [
                        {"timestamp": "2026-01-01T11:59:00Z", "type": "event_msg",
                         "payload": {"type": "task_complete", "turn_id": "old", "last_agent_message": "old reply"}},
                        {"timestamp": "2026-01-01T12:00:01Z", "type": "response_item",
                         "payload": {"type": "task_complete", "turn_id": "suppressed"}},
                        {"timestamp": "2026-01-01T12:00:02Z", "type": "event_msg",
                         "payload": {"type": "task_started", "turn_id": "fresh"}},
                        {"timestamp": "2026-01-01T12:00:03Z", "type": "event_msg",
                         "payload": {"type": "task_complete", "turn_id": "fresh", "last_agent_message": "private text"}},
                    ]
                    path.write_text("\n".join(map(json.dumps, rows)) + "\n", encoding="utf-8")
            watcher = DesktopActivity(ActivityScope("project", str(project)), codex_home=root, since=start)
            self.assertEqual(list(watcher.poll()), [
                ("UserPromptSubmit", "watched", "fresh"), ("Stop", "watched", "fresh"),
            ])
            self.assertEqual(list(watcher.poll()), [])
            self.assertEqual(set(p.stem for p in watcher.cursors), {"watched"})
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("""CREATE TABLE thread_read_receipts (
                    thread_id TEXT PRIMARY KEY, first_unread_turn TEXT, last_published_turn TEXT)""")
                conn.execute("INSERT INTO thread_read_receipts VALUES ('watched', NULL, 'fresh')")
            self.assertEqual(list(watcher.poll()), [("ReplyRead", "watched", "fresh")])
            with (sessions / "watched.jsonl").open("a", encoding="utf-8") as output:
                row = {"timestamp": "2026-01-01T12:00:04Z", "type": "event_msg",
                       "payload": {"type": "turn_aborted", "turn_id": "next"}}
                output.write(json.dumps(row))
            self.assertEqual(list(watcher.poll()), [])
            with (sessions / "watched.jsonl").open("a", encoding="utf-8") as output:
                output.write("\n")
            self.assertEqual(list(watcher.poll()), [("Interrupt", "watched", "next")])

    def test_project_backfills_both_completions_and_clears_only_the_read_thread(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            sessions = root / "sessions"
            sessions.mkdir()
            start = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
            project = root / "project"
            project.mkdir()
            watcher = DesktopActivity(ActivityScope("project", str(project)), codex_home=root, since=start)
            clock = [0.0]
            model = Model(clock=lambda: clock[0])
            unread = {"long", "short"}

            def append(path, seconds, kind, turn, **fields):
                timestamp = f"2026-01-01T12:00:{seconds:02d}Z" if seconds >= 0 else "2026-01-01T11:59:59Z"
                with path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({"timestamp": timestamp, "type": "event_msg",
                                             "payload": {"type": kind, "turn_id": turn, **fields}}) + "\n")

            with closing(sqlite3.connect(root / "state_5.sqlite")) as db, db:
                db.execute("CREATE TABLE threads (id, cwd, rollout_path, originator, source, archived, updated_at)")
                for session in ("long", "short"):
                    path = sessions / f"{session}.jsonl"
                    db.execute("INSERT INTO threads VALUES (?, ?, ?, 'Codex Desktop', 'vscode', 0, ?)",
                               (session, str(project), str(path), int(start.timestamp())))
                    model.codex_event("UserPromptSubmit", session, "current")
                    append(path, -1, "task_complete", "prior", last_agent_message="old fixture")
                    append(path, 1, "task_started", "current")
                    append(path, 2, "task_complete", "current", last_agent_message="new fixture")
                    if session == "long":
                        for seconds in range(3, 15):
                            append(path, seconds, "output_fixture", "current", text="x" * 200_000)

            def sync():
                for event in watcher.poll():
                    model.codex_event(*event)
                clock[0] = 16
                snap = display_snapshot(model, False)
                return snap[0], snap[-2:]

            with patch.object(watcher, "desktop_unread_snapshot", return_value=("profile", {
                    ("owner", "local:host"): unread, ("other", "local:host"): set()})):
                self.assertEqual(sync(), ("IDLE", (2, 2)))
                self.assertEqual(sync(), ("IDLE", (2, 2)))
                unread.remove("long")
                self.assertEqual(sync(), ("IDLE", (1, 1)))
                self.assertEqual([alert.key for alert in model.queue()], ["codex:short:current"])
                unread.remove("short")
                self.assertEqual(sync(), ("IDLE", (0, 0)))

    def test_pending_prompt_hooks_cannot_replace_a_turn_recorded_by_desktop(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / "watched.jsonl"
            scope = ActivityScope("project", str(root))
            since = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
            watcher = DesktopActivity(scope, codex_home=root, since=since)
            watcher.files = {path: "watched"}
            clock = [0.0]
            model = Model(clock=lambda: clock[0])
            receiver = ActivityReceiver(root / "endpoint.json", scope,
                                        tracks_desktop_lifecycle=watcher.tracks_lifecycle)

            def append(kind, turn, second, **fields):
                with path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({
                        "timestamp": f"2026-01-01T12:00:{second:02d}Z", "type": "event_msg",
                        "payload": {"type": kind, "turn_id": turn, **fields},
                    }) + "\n")
                for event in watcher.read(path, "watched"):
                    self.assertTrue(receiver.submit(event))

            def hook(kind, session, turn):
                payload = {"hook_event_name": kind, "session_id": session, "turn_id": turn,
                           "token": receiver.server.token}
                request = _ActivityRequest.__new__(_ActivityRequest)
                request.server = receiver.server
                request.connection = MagicMock()
                request.connection.recv.return_value = (json.dumps(payload) + "\n").encode("utf-8")
                request.handle()

            def apply():
                for event in receiver.drain():
                    model.codex_event(*event)

            try:
                append("task_started", "active", 1)
                for turn in ("pending-1", "pending-2", "pending-3"):
                    hook("UserPromptSubmit", "watched", turn)
                apply()
                self.assertEqual(model.codex_working_turns(), {"watched": "active"})
                hook("Stop", "watched", "active")
                append("task_complete", "active", 2, last_agent_message="fixture reply")
                apply()
                clock[0] = 16
                snapshot = display_snapshot(model, False)
                self.assertEqual((snapshot[0], snapshot[-2:]), ("IDLE", (1, 1)))

                append("task_started", "pending-1", 3)
                hook("UserPromptSubmit", "hook-only", "next")
                apply()
                self.assertEqual(model.codex_working_turns(), {"watched": "pending-1", "hook-only": "next"})
            finally:
                receiver.close()

    def test_working_turn_reconciles_from_tail_while_sequential_reader_is_behind(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            since = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
            watcher = DesktopActivity(ActivityScope("project", str(root)), codex_home=root, since=since)
            path = root / "watched.jsonl"
            watcher.files = {path: "watched"}
            watcher.next_discovery = float("inf")
            model = Model(clock=lambda: 0)
            model.codex_event("UserPromptSubmit", "watched", "active")

            def record(kind, turn, second):
                return json.dumps({"timestamp": f"2026-01-01T12:00:{second:02d}Z", "type": "event_msg",
                                   "payload": {"type": kind, "turn_id": turn, "last_agent_message": "fixture"}})

            path.write_text("\n".join((record("task_started", "older", 1),
                                       record("task_complete", "older", 2),
                                       record("task_started", "active", 3), "")), encoding="utf-8")
            with patch.object(watcher, "read", return_value=()):
                watcher.working_turns = model.codex_working_turns()
                self.assertEqual(list(watcher.poll()), [])  # The older finish must not clear this turn.
                with path.open("a", encoding="utf-8") as stream:
                    stream.write(record("task_complete", "active", 4) + "\n")
                watcher.next_reconcile = 0
                recovered = list(watcher.poll())
                self.assertEqual(recovered, [("Stop", "watched", "active")])
                for event in recovered:
                    model.codex_event(*event)
            self.assertEqual(model.counts(), (0, 0, 1))

            with path.open("a", encoding="utf-8") as stream:
                stream.write(record("task_started", "later", 5) + "\n")
            watcher.working_turns = model.codex_working_turns()
            caught_up = list(watcher.poll())
            self.assertNotIn(("UserPromptSubmit", "watched", "older"), caught_up)
            for event in caught_up:
                model.codex_event(*event)
            self.assertEqual(model.codex_working_turns(), {"watched": "later"})
            self.assertEqual(model.counts(), (1, 0, 2))

    def test_periodic_reconciliation_drops_only_confirmed_background_workers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            database = root / "state_5.sqlite"
            watcher = DesktopActivity(ActivityScope("project", str(root)), codex_home=root)
            watcher.database = database
            watcher.next_discovery = float("inf")
            model = Model()
            model.codex_event("UserPromptSubmit", "late-worker", "first")
            model.codex_event("UserPromptSubmit", "regular", "other")
            watcher.working_turns = model.codex_working_turns()
            with closing(sqlite3.connect(database)) as db:
                db.execute("CREATE TABLE threads (id, source)")
                db.commit()
                with patch("deskbuddy.codex_desktop.time.monotonic", return_value=100) as clock:
                    self.assertEqual(list(watcher.poll()), [])
                    db.execute("INSERT INTO threads VALUES ('late-worker', ?)", ('{"subagent":"fixture"}',))
                    db.commit()
                    clock.return_value = 102
                    self.assertEqual(list(watcher.poll()), [])
                    clock.return_value = 103
                    (ended,) = watcher.poll()
                    self.assertEqual(ended, ("SessionEnd", "late-worker", None))
                    model.codex_event(*ended)
            self.assertEqual(model.codex_working_turns(), {"regular": "other"})
            self.assertEqual(model.counts(), (1, 0, 0))

    def test_scope_round_trip_and_project_matching(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / "activity.json"
            self.assertEqual(ActivityScope.read(path).mode, "off")
            ActivityScope("project", str(root / "project")).write(path)
            self.assertEqual(ActivityScope.read(path).project, str(root / "project"))
            project = str(root / "project")
            self.assertTrue(matches_project(str(root / "project" / "child"), project, ""))
            self.assertFalse(matches_project(str(root / "project-elsewhere"), project, ""))
            with patch("deskbuddy.codex_activity.common_git_dir", return_value=root / ".git"):
                self.assertTrue(matches_project(str(root / "worktree"), project, str(root / ".git")))
            self.assertFalse(matches_project("project", project, ""))
            self.assertRaises(ValueError, ActivityScope, "project", "relative")
            self.assertEqual(ActivityScope.read(path).thread_id, "")
            scope = ActivityScope("thread", thread_id="selected-thread")
            scope.write(path)
            self.assertEqual(ActivityScope.read(path), scope)
            with self.assertRaises(ValueError):
                ActivityScope("thread")

    def test_thread_picker_and_watch_follow_id_across_project_move_and_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            sessions = root / "sessions"
            sessions.mkdir()
            start = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
            scope = ActivityScope("thread", thread_id="chosen")
            watch = DesktopActivity(scope, codex_home=root, since=start)
            path = sessions / "chosen.jsonl"
            outside = sessions / "other.jsonl"
            rows = [
                ("chosen", "Same\nTitle", str(root / "project"), str(path), "Codex Desktop", "vscode", 0, 1),
                ("other", "Same Title", str(root / "project"), str(outside), "Codex Desktop", "vscode", 0, 2),
                ("archived", "Archived", "", "", "Codex Desktop", "vscode", 1, 3),
                ("cli", "CLI", "", "", "codex_exec", "exec", 0, 4),
            ]

            def record(turn, timestamp):
                return json.dumps({"timestamp": timestamp, "type": "event_msg",
                                   "payload": {"type": "task_started", "turn_id": turn}}) + "\n"

            path.write_text(record("old", "2026-01-01T11:59:00Z") + record("first", "2026-01-01T12:00:01Z"),
                            encoding="utf-8")
            outside.write_text(record("outside", "2026-01-01T12:00:01Z"), encoding="utf-8")
            with closing(sqlite3.connect(root / "state_5.sqlite")) as db:
                db.execute("""CREATE TABLE threads (
                    id, title, cwd, rollout_path, originator, source, archived, updated_at)""")
                db.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
                db.commit()
                self.assertEqual(recent_desktop_threads(root), [("other", "Same Title"), ("chosen", "Same Title")])
                index = root / "session_index.jsonl"
                records = [
                    {"id": "chosen", "thread_name": "Earlier name"},
                    {"id": "chosen", "thread_name": "Renamed conversation"},
                    {"id": "chosen", "thread_name": "   "},
                    {"id": "archived", "thread_name": "Hidden name"},
                ]
                index.write_text("\n".join(map(json.dumps, records)) + "\n{", encoding="utf-8")
                self.assertEqual(recent_desktop_threads(root), [("other", "Same Title"), ("chosen", "Renamed conversation")])
                self.assertEqual(recent_desktop_threads(root, thread_id="chosen"), [("chosen", "Renamed conversation")])
                self.assertEqual(recent_desktop_threads(root, thread_id="archived"), [])
                self.assertEqual(list(watch.poll()), [("UserPromptSubmit", "chosen", "first")])
                self.assertEqual(set(watch.cursors), {path})
                db.execute("UPDATE threads SET archived=1 WHERE id='chosen'")
                db.commit()
                watch.next_discovery = 0
                self.assertEqual(list(watch.poll()), [("SessionEnd", "chosen", None)])
                self.assertEqual(recent_desktop_threads(root), [("other", "Same Title")])

                db.execute("UPDATE threads SET archived=0, cwd=? WHERE id='chosen'", (str(root / "moved"),))
                db.commit()
                with path.open("a", encoding="utf-8") as output:
                    output.write(record("resumed", "2026-01-01T12:00:02Z"))
                watch.next_discovery = 0
                self.assertEqual(list(watch.poll()), [("UserPromptSubmit", "chosen", "resumed")])
                second = DesktopActivity(ActivityScope("thread", thread_id="other"), codex_home=root,
                                         since=datetime(2026, 1, 1, 12, 0, 2, tzinfo=timezone.utc))
                self.assertEqual(list(second.poll()), [])
                self.assertEqual(set(second.cursors), {outside})

    def test_thread_scope_filters_hooks_and_internal_events_by_exact_id(self):
        with tempfile.TemporaryDirectory() as directory:
            endpoint = Path(directory) / "endpoint.json"
            scope = ActivityScope("thread", thread_id="thread-a")
            receiver = ActivityReceiver(endpoint, scope)
            try:
                target = {"hook_event_name": "Stop", "session_id": "thread-a", "turn_id": "first"}
                with patch("deskbuddy.codex_hook.socket.create_connection") as connect:
                    forward(endpoint, "profile", {**target, "session_id": "thread-ab"})
                    connect.assert_not_called()
                    forward(endpoint, "project", target)
                    connect.assert_called_once()
                self.assertTrue(receiver.submit(("Stop", "thread-ab", "first")))
                self.assertTrue(receiver.submit(("Stop", "thread-a", "first")))
                self.assertEqual(list(receiver.drain()), [("Stop", "thread-a", "first")])
            finally:
                receiver.close()

    def test_desktop_receipts_clear_only_replies_covered_by_the_read_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "state_5.sqlite"
            watcher = DesktopActivity(ActivityScope("profile"), codex_home=root)
            watcher.database = db
            watcher.files = {root / "watched.jsonl": "watched"}
            # Turn IDs are opaque. Use arrival order even when IDs sort differently.
            watcher.completed_turns = {
                "watched": {"z-before": True, "a-after": True, "terminal": False},
                "outside": {"z-before": True},
            }
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("""CREATE TABLE thread_read_receipts (
                    thread_id TEXT PRIMARY KEY, first_unread_turn TEXT, last_published_turn TEXT)""")
                conn.execute("INSERT INTO thread_read_receipts VALUES ('outside', NULL, 'z-before')")
                conn.execute("INSERT INTO thread_read_receipts VALUES ('watched', NULL, 'old-result')")
                conn.commit()
                self.assertEqual(list(watcher.read_replies()), [])
                conn.execute("UPDATE thread_read_receipts SET first_unread_turn='a-after', "
                             "last_published_turn='a-after' WHERE thread_id='watched'")
                conn.commit()
                self.assertEqual(list(watcher.read_replies()), [("ReplyRead", "watched", "z-before")])
                conn.execute("UPDATE thread_read_receipts SET first_unread_turn=NULL, "
                             "last_published_turn='z-before' WHERE thread_id='watched'")
                conn.commit()
                self.assertEqual(list(watcher.read_replies()), [])
                conn.execute("UPDATE thread_read_receipts SET last_published_turn='terminal' WHERE thread_id='watched'")
                conn.commit()
                self.assertEqual(list(watcher.read_replies()), [("ReplyRead", "watched", "a-after")])
                self.assertEqual(list(watcher.read_replies()), [])

    def test_desktop_unread_transition_only_clears_previously_observed_local_replies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            watcher = DesktopActivity(ActivityScope("profile"), codex_home=root)
            watcher.database = root / "state_5.sqlite"
            watcher.files = {root / "local.jsonl": "local", root / "remote.jsonl": "remote",
                             root / "receipt.jsonl": "receipt"}
            watcher.completed_turns = {
                "local": {"first": True}, "remote": {"second": True}, "receipt": {"third": True},
            }
            with closing(sqlite3.connect(watcher.database)) as db, db:
                db.execute("CREATE TABLE thread_read_receipts (thread_id, first_unread_turn, last_published_turn)")
                db.execute("INSERT INTO thread_read_receipts VALUES ('receipt', 'third', 'third')")
            with closing(sqlite3.connect(root / ".codex-global-state.sqlite")) as db:
                db.execute("CREATE TABLE settings (scope, key, value)")
                db.execute("INSERT INTO settings VALUES ('global', 'electron-renderer-content-owner', ?)",
                           (json.dumps("profile"),))

                def save_unread(local, remote):
                    state = {"version": 1, "unreadByIdentity": {"owner": {
                        "local:host": local, "durable:host": remote,
                    }}}
                    db.execute("DELETE FROM settings WHERE key = 'electron-thread-read-state-v1'")
                    db.execute("INSERT INTO settings VALUES ('global', 'electron-thread-read-state-v1', ?)",
                               (json.dumps(state),))
                    db.commit()

                save_unread([], [])
                self.assertEqual(list(watcher.read_replies()), [])
                save_unread(["local", "receipt"], ["remote"])
                self.assertEqual(list(watcher.read_replies()), [])
                watcher.completed_turns["local"]["after-sample"] = True
                save_unread([], [])
                self.assertEqual(list(watcher.read_replies()), [("ReplyRead", "local", "first")])
                self.assertEqual(list(watcher.read_replies()), [])
                save_unread(["local"], [])
                self.assertEqual(list(watcher.read_replies()), [])
                db.execute("UPDATE settings SET value = ? WHERE key = 'electron-renderer-content-owner'",
                           (json.dumps("another profile"),))
                save_unread([], [])
                self.assertEqual(list(watcher.read_replies()), [])

    def test_project_finished_badge_recovers_missed_unread_transition_without_clearing_other_threads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            watcher = DesktopActivity(ActivityScope("project", str(root)), codex_home=root)
            watcher.database = root / "state_5.sqlite"
            sessions = ("opened", "background", "with-receipt")
            watcher.files = {root / (session + ".jsonl"): session for session in sessions}
            watcher.completed_turns = {session: {"first": True} for session in sessions}
            model_time = [0.0]
            model = Model(clock=lambda: model_time[0])
            for session in sessions:
                self.assertTrue(model.codex_event("Stop", session, "first"))
            model_time[0] = 16.0
            unread = set()
            second_unread = set()
            buckets = {("owner", "local:first-host"): unread, ("owner", "local:second-host"): second_unread}

            def update_read_state():
                for event in watcher.read_replies():
                    model.codex_event(*event)
                return display_snapshot(model, False)[-1]

            with closing(sqlite3.connect(watcher.database)) as db:
                db.execute("CREATE TABLE thread_read_receipts (thread_id, first_unread_turn, last_published_turn)")
                db.execute("INSERT INTO thread_read_receipts VALUES ('with-receipt', 'first', 'first')")
                db.commit()
                with patch.object(watcher, "desktop_unread_snapshot", return_value=("profile", buckets)), patch(
                        "deskbuddy.codex_desktop.time.monotonic", return_value=100) as clock:
                    self.assertEqual(update_read_state(), 3)
                    unread.add("background")
                    second_unread.add("background")
                    clock.return_value += 1
                    self.assertEqual(update_read_state(), 3)
                    clock.return_value = 100 + LEGACY_READ_SETTLE_SECONDS
                    self.assertEqual(update_read_state(), 2)
                    self.assertEqual({a.key for a in model.queue()},
                                     {"codex:background:first", "codex:with-receipt:first"})

                    watcher.completed_turns["opened"]["while-open"] = True
                    self.assertTrue(model.codex_event("Stop", "opened", "while-open"))
                    model_time[0] += 16
                    self.assertEqual(update_read_state(), 3)
                    clock.return_value += LEGACY_READ_SETTLE_SECONDS
                    self.assertEqual(update_read_state(), 2)

                    second_unread.remove("background")
                    self.assertEqual(update_read_state(), 2)
                    watcher.completed_turns["background"]["newer"] = True
                    self.assertTrue(model.codex_event("UserPromptSubmit", "background", "newer"))
                    self.assertTrue(model.codex_event("Stop", "background", "newer"))
                    model_time[0] += 16
                    unread.remove("background")
                    self.assertEqual(update_read_state(), 2)
                    self.assertEqual({a.key for a in model.queue()},
                                     {"codex:background:newer", "codex:with-receipt:first"})

                    unread.add("background")
                    clock.return_value += 1
                    self.assertEqual(update_read_state(), 2)
                    unread.remove("background")
                    self.assertEqual(update_read_state(), 1)
                    db.execute("UPDATE thread_read_receipts SET first_unread_turn=NULL")
                    db.commit()
                    self.assertEqual(update_read_state(), 0)

    def test_hooks_forward_only_authenticated_activity_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            endpoint = root / "endpoint.json"
            project = root / "selected"
            config = {"mode": "project", "port": 12345, "token": "fixture",
                      "project": str(project), "git_common_dir": ""}
            payload = {"hook_event_name": "Stop", "session_id": "session-1", "turn_id": "turn-1",
                       "cwd": str(project), "last_assistant_message": "private reply", "prompt": "private prompt",
                       "transcript_path": "private transcript"}
            write_json(endpoint, config)
            connection = MagicMock()
            with patch("deskbuddy.codex_hook.socket.create_connection", return_value=connection) as connect:
                forward(endpoint, "project", {**payload, "cwd": str(root / "selected-other")})
                forward(endpoint, "profile", payload)
                connect.assert_not_called()
                forward(endpoint, "project", payload)
                connect.assert_called_once_with(("127.0.0.1", 12345), timeout=0.35)
                message = connection.__enter__.return_value.sendall.call_args.args[0]
                self.assertEqual(json.loads(message), {
                    "hook_event_name": "Stop", "session_id": "session-1", "turn_id": "turn-1", "token": "fixture",
                })
                write_json(endpoint, {**config, "mode": "profile"})
                forward(endpoint, "profile", {**payload, "cwd": str(root / "anywhere")})
                self.assertEqual(connect.call_count, 2)
            self.assertIsNone(activity_event({**payload, "turn_id": "line\nbreak"}))
            self.assertIsNone(activity_event({**payload, "hook_event_name": "PermissionRequest"}))

    def test_install_and_remove_preserve_unrelated_hooks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "hooks.json"
            before = {"description": "Existing", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "existing"}]}]}}
            write_json(path, before)
            endpoint = root / "endpoint.json"
            self.assertTrue(configure_hooks(path, endpoint, "project"))
            self.assertFalse(configure_hooks(path, endpoint, "project"))
            updated = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(updated["hooks"]["Stop"][0], before["hooks"]["Stop"][0])
            self.assertTrue(configure_hooks(path, endpoint, "project", remove=True))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), before)

    def test_live_notices_survive_demo_reset_and_do_not_reappear_on_duplicate(self):
        model = Model()
        self.assertTrue(model.codex_event("UserPromptSubmit", "A", "1"))
        self.assertEqual(display_snapshot(model, False), ("CODEX WORKING", "N", 0, 0, 0, 0))
        model.codex_event("UserPromptSubmit", "B", "2")
        model.codex_event("Stop", "A", "1")
        model.test_name()
        model.clear_simulations()
        self.assertEqual(display_snapshot(model, False), ("CODEX READY", "N", 0, 0, 1, 0))
        self.assertEqual(model.snapshot()["alerts"], [])
        model.acknowledge(model.queue()[0].key)
        self.assertFalse(model.codex_event("Stop", "A", "1"))
        self.assertTrue(model.codex_event("UserPromptSubmit", "A", "3"))
        self.assertFalse(model.codex_event("UserPromptSubmit", "A", "1"))
        self.assertFalse(model.codex_event("Stop", "A", "1"))
        self.assertTrue(model.codex_event("Interrupt", "B", "2"))
        self.assertFalse(model.codex_event("Stop", "B", "2"))
        self.assertEqual(model.queue(), [])
        model.codex_event("SessionEnd", "A", None)
        self.assertFalse(model.codex_event("Stop", "A", "1"))
        self.assertEqual(display_snapshot(model, False), ("CODEX INTERRUPTED", "N", 0, 0, 0, 0))
        model.codex_event("UserPromptSubmit", "C", "4")
        self.assertTrue(model.codex_event("TurnEnded", "C", "4"))
        self.assertFalse(model.codex_event("Stop", "C", "4"))
        self.assertEqual(model.queue(), [])
        model.clear_codex_activity()
        self.assertEqual(model.sessions, {})

    def test_read_receipt_acknowledges_only_the_matching_codex_reply(self):
        model = Model()
        self.assertTrue(model.codex_event("Stop", "A", "1"))
        self.assertTrue(model.codex_event("UserPromptSubmit", "A", "2"))
        self.assertTrue(model.codex_event("Stop", "B", "1"))
        model.test_name()
        self.assertFalse(model.codex_event("ReplyRead", "A", "2"))
        self.assertTrue(model.codex_event("ReplyRead", "A", "1"))
        self.assertEqual(model.sessions["codex:A"].status, "working")
        self.assertEqual([notice.key for notice in model.queue()], ["demo:name", "codex:B:1"])

    def test_late_hook_start_does_not_restore_working_after_a_finished_reply(self):
        now = [100.0]
        model = Model(clock=lambda: now[0])
        self.assertTrue(model.codex_event("Stop", "A", "earlier"))
        self.assertTrue(model.codex_event("Stop", "A", "finished"))
        self.assertFalse(model.codex_event("UserPromptSubmit", "A", "finished"))
        self.assertTrue(model.codex_event("Stop", "B", "finished"))
        now[0] += 16
        self.assertEqual(display_snapshot(model, False), ("IDLE", "N", 0, 0, 3, 3))
        model.codex_event("UserPromptSubmit", "A", "running")
        self.assertFalse(model.codex_event("Stop", "A", "older"))
        self.assertFalse(model.codex_event("UserPromptSubmit", "A", "older"))
        self.assertEqual(display_snapshot(model, False), ("CODEX WORKING", "N", 0, 0, 3, 3))

    def test_project_hooks_ignore_known_background_worker_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            scope = ActivityScope("project", str(root))
            watch = DesktopActivity(scope, codex_home=root)
            with closing(sqlite3.connect(root / "state_5.sqlite")) as db, db:
                db.execute("CREATE TABLE threads (id, source)")
                db.executemany("INSERT INTO threads VALUES (?, ?)", [
                    ("worker", '{"subagent":{"thread_spawn":{}}}'),
                    ("foreground", "vscode"),
                ])
            events = Queue()
            server = SimpleNamespace(token="fixture", thread_id="", events=events,
                                     is_background_session=watch.is_background_thread,
                                     tracks_desktop_lifecycle=watch.tracks_lifecycle)

            def hook(session, event):
                request = _ActivityRequest.__new__(_ActivityRequest)
                request.server = server
                request.connection = MagicMock()
                payload = {"hook_event_name": event, "turn_id": "turn", "session_id": session, "token": server.token}
                request.connection.recv.return_value = (json.dumps(payload) + "\n").encode("ascii")
                request.handle()

            hook("worker", "UserPromptSubmit")
            hook("foreground", "UserPromptSubmit")
            self.assertEqual(events.get_nowait(), ("UserPromptSubmit", "foreground", "turn"))
            self.assertTrue(events.empty())
            self.assertFalse(watch.is_background_thread("not-indexed"))
            hook("not-indexed", "UserPromptSubmit")
            model = Model()
            model.codex_event(*events.get_nowait())
            self.assertEqual(model.counts()[0], 1)
            with closing(sqlite3.connect(root / "state_5.sqlite")) as db, db:
                db.execute("INSERT INTO threads VALUES (?, ?)", ("not-indexed", '{"subagent":{"other":"worker"}}'))
            hook("not-indexed", "Stop")
            terminal = events.get_nowait()
            self.assertEqual(terminal, ("SessionEnd", "not-indexed", None))
            model.codex_event(*terminal)
            self.assertEqual(model.counts(), (0, 0, 0))
