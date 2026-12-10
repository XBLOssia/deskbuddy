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
from .codex_questions import DesktopQuestions


DESKTOP_ORIGINS = ("Codex Desktop", "codex_work_desktop")
LOCAL_THREADS = "source = 'vscode' AND originator IN (?, ?) AND archived = 0"
MAX_LINE = 2_000_000
INITIAL_TAIL = 1_000_000
RECONCILE_INTERVAL = 3.0
RECONCILE_TAIL = 32_000_000
RECORD_TYPES = (b'"task_started"', b'"task_complete"', b'"turn_aborted"')
RECORD_TIMESTAMP = re.compile(rb'^\s*\{\s*"timestamp"\s*:\s*"([^"]+)"')
DESKTOP_UNREAD_KEY = "electron-thread-read-state-v1"
DESKTOP_OWNER_KEY = "electron-renderer-content-owner"
LEGACY_READ_SETTLE_SECONDS = 3.0


def _codex_home(location=None):
    return resolved_path(location or os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _state_database(home):
    candidates = []
    for path in home.glob("state_*.sqlite"):
        version = re.fullmatch(r"state_(\d+)\.sqlite", path.name)
        if version and path.is_file():
            candidates.append((int(version[1]), path))
    return max(candidates)[1] if candidates else None


def _indexed_thread_names(home, thread_ids):
    names = {}
    if not thread_ids:
        return names
    try:
        with (home / "session_index.jsonl").open("rb") as stream:
            for raw in stream:
                if len(raw) > MAX_LINE:
                    continue
                try:
                    entry = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict):
                    continue
                thread_id, name = entry.get("id"), entry.get("thread_name")
                if isinstance(thread_id, str) and thread_id in thread_ids and isinstance(name, str) and name.strip():
                    names[thread_id] = name
    except OSError:
        pass
    return names


def recent_desktop_threads(codex_home=None, *, thread_id=None):
    """Return local picker labels and opaque IDs without opening rollouts."""
    try:
        home = _codex_home(codex_home)
        database = _state_database(home)
        if database is None:
            return []
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            query = f"SELECT id, title FROM threads WHERE {LOCAL_THREADS}"
            params = DESKTOP_ORIGINS
            if thread_id is not None:
                query += " AND id = ?"
                params = (*params, thread_id)
            rows = db.execute(query + " ORDER BY updated_at DESC, id LIMIT 100", params).fetchall()
    except (OSError, sqlite3.Error, ValueError):
        return []
    rows = [(thread_id, title if isinstance(title, str) else "") for thread_id, title in rows
            if isinstance(thread_id, str) and IDENTIFIER.fullmatch(thread_id)]
    names = _indexed_thread_names(home, {thread_id for thread_id, _ in rows})
    return [
        (thread_id, " ".join(names.get(thread_id, title).split())[:56] or "Untitled conversation")
        for thread_id, title in rows
    ]


def desktop_event(raw, session, since):
    # Only lifecycle records reach this parser.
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
    except (AttributeError, KeyError, RecursionError, TypeError, ValueError):
        return None


@dataclass
class _Cursor:
    offset: int
    discard: bool = False


def _initial_cursor(stream, size, since):
    # A long running turn can generate more than one tail window before its
    # file is discovered. Use timestamps to find the start of this watch.
    window = INITIAL_TAIL
    while window < size:
        offset = size - window
        stream.seek(offset - 1)
        discard = stream.read(1) != b"\n"
        aligned = not discard or stream.readline(MAX_LINE + 1).endswith(b"\n")
        if aligned and (match := RECORD_TIMESTAMP.match(stream.readline(256))):
            try:
                if datetime.fromisoformat(match[1].decode("ascii").replace("Z", "+00:00")) < since:
                    return _Cursor(offset, discard)
            except (TypeError, ValueError):
                pass
        window *= 2
    return _Cursor(0)


def _worker_source(source):
    if isinstance(source, str) and source.startswith("{"):
        try:
            value = json.loads(source)
        except (ValueError, RecursionError):
            return False
        return isinstance(value, dict) and "subagent" in value
    return False


def _terminal_in_tail(stream, size, session, turn, since):
    offset = max(0, size - RECONCILE_TAIL)
    if offset:
        stream.seek(offset - 1)
        aligned = stream.read(1) == b"\n"
    else:
        stream.seek(0)
        aligned = True
    tail = stream.read(size - offset)
    complete = tail.rfind(b"\n") + 1
    before = complete
    needle = turn.encode("ascii")
    while (match := tail.rfind(needle, 0, before)) >= 0:
        start = tail.rfind(b"\n", 0, match) + 1
        end = tail.find(b"\n", match, complete) + 1
        before = start
        if (start or aligned) and 0 < end - start <= MAX_LINE:
            event = desktop_event(tail[start:end], session, since)
            if event and event[2] == turn and event[0] != "UserPromptSubmit":
                return event, offset + end
    return None


@dataclass(frozen=True)
class _LegacyReadSample:
    profile: str
    buckets: frozenset[tuple[str, str]]
    first_read_at: float | None


class DesktopActivity:
    """Tail local Desktop metadata for the selected scope with no replay."""

    def __init__(self, scope, *, codex_home=None, since=None):
        self.scope = scope
        self.home = _codex_home(codex_home)
        self.since = since or datetime.now(timezone.utc)
        self.project = resolved_path(scope.project) if scope.mode == "project" else None
        self.common_dir = None
        self.matched_paths = {}
        self.cursors = {}
        self.database = None
        self.status = "Looking for local Desktop activity"
        self.next_discovery = 0.0
        self.next_reconcile = 0.0
        self.files = {}
        self.working_turns = {}
        self.checked_tails = {}
        self.reconciled_through = {}
        self.completed_turns = {}
        self.questions = {}
        self.legacy_reads: dict[str, dict[str, _LegacyReadSample]] = {}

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

    def is_background_thread(self, session):
        # Hooks may also fire for internal workers that the Desktop watcher
        # deliberately leaves out of project and profile activity.
        try:
            database = self.database or _state_database(self.home)
            if database is None:
                return False
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
                row = db.execute("SELECT source FROM threads WHERE id = ?", (session,)).fetchone()
            return bool(row and _worker_source(row[0]))
        except (OSError, sqlite3.Error, ValueError):
            pass
        return False

    def includes_thread(self, session):
        return session in self.files.values()

    def tracks_lifecycle(self, session):
        return any(owner == session and path in self.cursors for path, owner in self.files.items())

    def discover(self):
        if self.database is None or not self.database.is_file():
            self.database = _state_database(self.home)
        if self.database is None:
            return {}
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            if self.scope.mode == "thread":
                rows = db.execute(
                    f"SELECT id, cwd, rollout_path FROM threads WHERE {LOCAL_THREADS} AND id = ?",
                    (*DESKTOP_ORIGINS, self.scope.thread_id),
                ).fetchall()
            else:
                rows = db.execute(
                    f"""SELECT id, cwd, rollout_path FROM threads WHERE {LOCAL_THREADS} AND updated_at >= ?
                        ORDER BY updated_at DESC LIMIT 256""",
                    (*DESKTOP_ORIGINS, int(self.since.timestamp()) - 3600),
                ).fetchall()
        sessions = resolved_path(self.home / "sessions")
        files = {}
        for session, cwd, filename in rows:
            if not isinstance(session, str) or not IDENTIFIER.fullmatch(session) or not isinstance(filename, str):
                continue
            if self.scope.mode != "thread" and not self.selected(cwd):
                continue
            path = resolved_path(filename)
            if path.is_relative_to(sessions) and path.suffix == ".jsonl":
                files[path] = session
        return files

    def read(self, path, session):
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            cursor = self.cursors.get(path)
            if path in self.reconciled_through and self.reconciled_through[path] > size:
                del self.reconciled_through[path]
            if cursor is None or size < cursor.offset:
                cursor = self.cursors[path] = _initial_cursor(stream, size, self.since)
            if session not in self.questions:
                self.questions[session] = DesktopQuestions(self.since)
            questions = self.questions[session]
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
                    if event[0] in ("Stop", "Interrupt", "TurnEnded"):
                        for name, call in questions.end_turn():
                            yield name, session, call
                    # The independent tail check may have already settled a
                    # newer turn. Catch up on replies without reviving starts.
                    if cursor.offset > self.reconciled_through.get(path, 0) or event[0] == "Stop":
                        yield event
                else:
                    for name, call in questions.read(raw):
                        yield name, session, call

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
        self.legacy_reads = {session: samples for session, samples in self.legacy_reads.items()
                             if session in sessions}
        if not sessions:
            return
        profile, buckets = self.desktop_unread_snapshot()
        if not profile or not buckets:
            return
        sources = frozenset(buckets)
        now = time.monotonic()
        for session in sessions:
            samples = self.legacy_reads.setdefault(session, {})
            turns = self.completed_turns[session]
            unread_in = frozenset(bucket for bucket, unread in buckets.items() if session in unread)
            for turn, has_reply in list(turns.items()):
                if not has_reply:
                    continue
                previous = samples.get(turn)
                if previous and previous.profile != profile:
                    continue
                observed_unread = previous is not None and previous.first_read_at is None
                if unread_in:
                    reported = previous.buckets | unread_in if observed_unread else unread_in
                    samples[turn] = _LegacyReadSample(profile, reported, None)
                    continue
                if observed_unread:
                    if not previous.buckets <= sources:
                        continue
                elif previous is None or previous.buckets != sources:
                    # A focused chat can receive a reply without ever setting an unread flag.
                    # Give the unchanged profile and local flag sources time to mark it unread.
                    samples[turn] = _LegacyReadSample(profile, sources, now)
                    continue
                elif now - previous.first_read_at < LEGACY_READ_SETTLE_SECONDS:
                    continue
                yield "ReplyRead", session, turn
                del turns[turn]
                del samples[turn]

    def read_replies(self):
        sessions = [session for session in set(self.files.values())
                    if any(self.completed_turns.get(session, {}).values())]
        if not sessions or self.database is None:
            self.legacy_reads.clear()
            return
        placeholders = ",".join("?" for _ in sessions)
        try:
            with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
                receipts = db.execute(
                    f"""SELECT thread_id, first_unread_turn, last_published_turn FROM thread_read_receipts
                        WHERE thread_id IN ({placeholders})""", sessions,
                ).fetchall()
        except sqlite3.OperationalError as exc:
            if str(exc) != "no such table: thread_read_receipts":
                raise
            receipts = []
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

    def remember_completion(self, event):
        name, session, turn = event
        if name in ("Stop", "Interrupt", "TurnEnded"):
            turns = self.completed_turns.setdefault(session, {})
            turns[turn] = name == "Stop" or turns.get(turn, False)

    def reconcile_working(self):
        working = self.working_turns
        files = {session: path for path, session in self.files.items()}
        self.checked_tails = {session: checked for session, checked in self.checked_tails.items()
                              if session in working}
        for session, turn in working.items():
            path = files.get(session)
            if path is None:
                # A hook can precede indexing. A confirmed background worker
                # must not leave the project or profile looking active.
                if self.scope.mode != "thread" and self.is_background_thread(session):
                    yield "SessionEnd", session, None
                continue
            try:
                with path.open("rb") as stream:
                    stats = os.fstat(stream.fileno())
                    checked = path, turn, stats.st_size, stats.st_mtime_ns
                    if self.checked_tails.get(session) == checked:
                        continue
                    terminal = _terminal_in_tail(stream, stats.st_size, session, turn, self.since)
                    self.checked_tails[session] = checked
            except OSError:
                continue
            if terminal:
                event, offset = terminal
                self.reconciled_through[path] = max(offset, self.reconciled_through.get(path, 0))
                self.remember_completion(event)
                yield event

    def poll(self):
        now = time.monotonic()
        if now >= self.next_discovery:
            self.next_discovery = now + 1
            try:
                previously_visible = bool(self.files)
                self.files = self.discover()
                for session in self.questions.keys() - set(self.files.values()):
                    if self.questions.pop(session).pending:
                        yield "QuestionsCleared", session, None
                if self.scope.mode == "thread" and not self.files:
                    self.status = "Waiting for the selected local thread"
                    if previously_visible:
                        yield "SessionEnd", self.scope.thread_id, None
                else:
                    self.status = "Watching local Desktop activity" if self.database else "Local Desktop activity unavailable"
            except (sqlite3.Error, OSError, ValueError):
                self.status = "Local Desktop activity unavailable"
        if now >= self.next_reconcile:
            self.next_reconcile = now + RECONCILE_INTERVAL
            yield from self.reconcile_working()
        for path, session in self.files.items():
            try:
                for event in self.read(path, session):
                    self.remember_completion(event)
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
