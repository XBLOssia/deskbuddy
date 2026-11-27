"""Read local Desktop turn lifecycle records when command hooks do not fire."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

from .codex_activity import IDENTIFIER, common_git_dir, matches_project, resolved_path


DESKTOP_ORIGINS = ("Codex Desktop", "codex_work_desktop")
MAX_LINE = 2_000_000
INITIAL_TAIL = 1_000_000
RECORD_TYPES = (b'"task_started"', b'"task_complete"', b'"turn_aborted"')
DESKTOP_UNREAD_KEY = "electron-thread-read-state-v1"
DESKTOP_OWNER_KEY = "electron-renderer-content-owner"


def desktop_event(raw, session, since):
    # Skip tool traffic, prompts and response items before parsing JSON.
    if b'"event_msg"' not in raw[:192] or not any(kind in raw[:512] for kind in RECORD_TYPES):
        return None
    try:
        row = json.loads(raw)
        if row.get("type") != "event_msg":
            return None
        when = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
        if when < since:
            return None
        payload = row["payload"]
        turn = payload.get("turn_id")
        if not isinstance(turn, str) or not IDENTIFIER.fullmatch(turn):
            return None
        kind = payload.get("type")
        if kind == "task_started":
            event = "UserPromptSubmit"
        elif kind == "turn_aborted":
            event = "Interrupt"
        elif kind == "task_complete":
            reply = payload.get("last_agent_message")
            event = "Stop" if isinstance(reply, str) and reply else "TurnEnded"
        else:
            return None
        return event, session, turn
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


@dataclass
class _Cursor:
    offset: int
    discard: bool = False


class DesktopActivity:
    """Tail local Desktop metadata for the selected scope with no replay."""

    def __init__(self, scope, *, codex_home=None, since=None):
        self.scope = scope
        self.home = resolved_path(codex_home or os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        self.since = since or datetime.now(timezone.utc)
        self.project = resolved_path(scope.project) if scope.mode == "project" else None
        self.common_dir = None
        self.matched_paths = {}
        self.cursors = {}
        self.database = None
        self.status = "Looking for local Desktop activity"
        self.next_discovery = 0.0
        self.files = {}
        self.completed_turns = {}
        self.observed_unread = {}

    def selected(self, cwd):
        if self.scope.mode == "profile":
            return True
        if self.scope.mode != "project":
            return False
        if cwd not in self.matched_paths:
            if self.common_dir is None:
                self.common_dir = str(common_git_dir(self.project) or "")
            self.matched_paths[cwd] = matches_project(cwd, self.project, self.common_dir)
        return self.matched_paths[cwd]

    def discover(self):
        if self.database is None or not self.database.is_file():
            candidates = []
            for path in self.home.glob("state_*.sqlite"):
                version = re.fullmatch(r"state_(\d+)\.sqlite", path.name)
                if version:
                    candidates.append((int(version[1]), path))
            self.database = max(candidates)[1] if candidates else None
        if self.database is None:
            return {}
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            rows = db.execute(
                """SELECT id, cwd, rollout_path FROM threads
                   WHERE source = 'vscode' AND originator IN (?, ?) AND archived = 0
                     AND updated_at >= ?
                   ORDER BY updated_at DESC LIMIT 256""",
                (*DESKTOP_ORIGINS, int(self.since.timestamp()) - 3600),
            ).fetchall()
        sessions = resolved_path(self.home / "sessions")
        files = {}
        for session, cwd, filename in rows:
            if not isinstance(session, str) or not IDENTIFIER.fullmatch(session) or not isinstance(filename, str):
                continue
            if not self.selected(cwd):
                continue
            path = resolved_path(filename)
            if path.is_relative_to(sessions) and path.suffix == ".jsonl":
                files[path] = session
        return files

    def read(self, path, session):
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            cursor = self.cursors.get(path)
            if cursor is None or size < cursor.offset:
                offset = max(0, size - INITIAL_TAIL)
                cursor = self.cursors[path] = _Cursor(offset, discard=offset > 0)
            stream.seek(cursor.offset)
            # Bound each file's work while catching up after a burst of output.
            limit = cursor.offset + 8_000_000
            while cursor.offset < limit:
                raw = stream.readline(MAX_LINE + 1)
                if not raw:
                    break
                complete = raw.endswith(b"\n")
                if cursor.discard or len(raw) > MAX_LINE:
                    cursor.discard = not complete
                    cursor.offset = stream.tell()
                    continue
                if not complete:
                    break
                cursor.offset = stream.tell()
                event = desktop_event(raw, session, self.since)
                if event:
                    yield event

    def desktop_unread_snapshot(self):
        database = self.home / ".codex-global-state.sqlite"
        if not database.is_file():
            return None, {}
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            settings = dict(db.execute(
                "SELECT key, value FROM settings WHERE scope = 'global' AND key IN (?, ?)",
                (DESKTOP_UNREAD_KEY, DESKTOP_OWNER_KEY),
            ))
        profile = json.loads(settings.get(DESKTOP_OWNER_KEY, "null"))
        state = json.loads(settings.get(DESKTOP_UNREAD_KEY, "null"))
        if not isinstance(profile, str) or not profile or not isinstance(state, dict) or state.get("version") != 1:
            return None, {}
        owners = state.get("unreadByIdentity")
        if not isinstance(owners, dict):
            return None, {}
        buckets = {}
        for owner, hosts in owners.items():
            if isinstance(hosts, dict):
                for host, unread in hosts.items():
                    if host.startswith("local:") and isinstance(unread, list) and all(isinstance(item, str) for item in unread):
                        buckets[owner, host] = set(unread)
        return profile, buckets

    def read_legacy_replies(self, sessions):
        self.observed_unread = {session: observation for session, observation in self.observed_unread.items()
                                if session in sessions}
        if not sessions:
            return
        profile, buckets = self.desktop_unread_snapshot()
        for session in sessions:
            previous = self.observed_unread.pop(session, None)
            turns = self.completed_turns[session]
            unread_in = [bucket for bucket, unread in buckets.items() if session in unread]
            if len(unread_in) == 1:
                self.observed_unread[session] = profile, unread_in[0], tuple(
                    turn for turn, has_reply in turns.items() if has_reply)
            elif not unread_in and previous:
                observed_profile, bucket, observed_turns = previous
                if observed_profile == profile and bucket in buckets:
                    # The desktop flag covers a thread. Keep any reply recorded
                    # after the last sample where that thread was still unread.
                    for turn in observed_turns:
                        if turns.get(turn):
                            yield "ReplyRead", session, turn
                            del turns[turn]

    def read_replies(self):
        sessions = [session for session in set(self.files.values())
                    if any(self.completed_turns.get(session, {}).values())]
        if not sessions or self.database is None:
            self.observed_unread.clear()
            return
        placeholders = ",".join("?" for _ in sessions)
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            receipts = db.execute(
                f"""SELECT thread_id, first_unread_turn, last_published_turn FROM thread_read_receipts
                    WHERE thread_id IN ({placeholders})""", sessions,
            ).fetchall()
        for session, first_unread, last_published in receipts:
            turns = self.completed_turns[session]
            # A null first-unread value can predate a newly recorded reply.
            # Match the published turn to establish which replies it covers.
            boundary = first_unread if first_unread is not None else last_published
            if boundary not in turns:
                continue
            for turn, has_reply in list(turns.items()):
                if turn == first_unread:
                    break
                if has_reply:
                    yield "ReplyRead", session, turn
                del turns[turn]
                if first_unread is None and turn == boundary:
                    break
        receipt_sessions = {session for session, _, _ in receipts}
        yield from self.read_legacy_replies(set(sessions) - receipt_sessions)

    def poll(self):
        now = time.monotonic()
        if now >= self.next_discovery:
            self.next_discovery = now + 1
            try:
                self.files = self.discover()
                self.status = "Watching local Desktop activity" if self.database else "Local Desktop activity unavailable"
            except (sqlite3.Error, OSError, ValueError):
                self.status = "Local Desktop activity unavailable"
        for path, session in self.files.items():
            try:
                for event in self.read(path, session):
                    name, _, turn = event
                    if name in ("Stop", "Interrupt", "TurnEnded"):
                        turns = self.completed_turns.setdefault(session, {})
                        turns[turn] = name == "Stop" or turns.get(turn, False)
                    yield event
            except OSError:
                continue
        try:
            yield from self.read_replies()
        except (sqlite3.Error, OSError, ValueError):
            # Older or temporarily unavailable stores still report activity.
            pass

    def start(self, push):
        self.stop = threading.Event()

        def run():
            while not self.stop.is_set():
                for event in self.poll():
                    if self.stop.is_set():
                        return
                    while push(event) is False:
                        if self.stop.wait(0.05):
                            return
                self.stop.wait(0.5)

        threading.Thread(target=run, daemon=True).start()

    def close(self):
        self.stop.set()
