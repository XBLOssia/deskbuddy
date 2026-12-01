"""Optional, read-only Google Calendar sync for the Windows companion."""

import base64
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from queue import Empty, SimpleQueue
import sys
from threading import Thread
import time
from urllib.parse import quote

from .codex_activity import write_json
from .paths import data_root


SCOPES = (
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/calendar.events.readonly",
)
API_ROOT = "https://www.googleapis.com/calendar/v3"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SYNC_SECONDS = 60
START_GRACE = timedelta(minutes=2)


class CalendarError(Exception):
    """A calendar error with text safe to display in the companion."""


class CalendarHTTPError(CalendarError):
    def __init__(self, status):
        super().__init__(f"Google Calendar returned HTTP {status}.")
        self.status = status


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect_connection(data, *, decrypt=False):
    crypt = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = (ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob))
    operation.restype = wintypes.BOOL
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = ctypes.c_void_p
    buffer = ctypes.create_string_buffer(data)
    source = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = DataBlob()
    # CRYPTPROTECT_UI_FORBIDDEN, with the default current-user scope.
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free(result.data)


def read_connection(path):
    with path.open("rb") as stream:
        raw = stream.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("Connection file is too large.")
    payload = json.loads(protect_connection(base64.b64decode(json.loads(raw)["protected"], validate=True), decrypt=True))
    ids, credentials = payload["calendars"], payload["credentials"]
    if not isinstance(ids, list) or any(not isinstance(key, str) or not key for key in ids):
        raise ValueError("Invalid calendar selection.")
    if not isinstance(credentials, dict) or not credentials.get("refresh_token"):
        raise ValueError("Invalid calendar connection.")
    return credentials, tuple(dict.fromkeys(ids))


def save_connection(path, credentials, calendars):
    data = json.dumps({"credentials": credentials, "calendars": calendars}).encode("utf-8")
    write_json(path, {"protected": base64.b64encode(protect_connection(data)).decode("ascii")})


def load_google_tools():
    tools = data_root() / ".local" / "calendar-tools"
    if tools.is_dir() and str(tools) not in sys.path:
        sys.path.append(str(tools))


def authorize(path):
    with path.open("rb") as stream:
        raw = stream.read(65_537)
    try:
        if len(raw) > 65_536:
            raise ValueError
        installed = json.loads(raw)["installed"]
        client = {key: installed[key] for key in ("client_id", "client_secret")}
        if any(not isinstance(value, str) or not value for value in client.values()):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise CalendarError("Choose the JSON file for a Google OAuth Desktop app client.") from None
    client.update(auth_uri="https://accounts.google.com/o/oauth2/v2/auth", token_uri=TOKEN_URI)
    load_google_tools()
    from google_auth_oauthlib.flow import InstalledAppFlow

    class CalendarFlow(InstalledAppFlow):
        def fetch_token(self, **kwargs):
            return super().fetch_token(timeout=15, **kwargs)

    flow = CalendarFlow.from_client_config({"installed": client}, SCOPES, autogenerate_code_verifier=True)
    credentials = flow.run_local_server(
        host="127.0.0.1", port=0, timeout_seconds=120, prompt="consent",
        authorization_prompt_message="", success_message="Return to Desk Buddy to finish connecting.",
    )
    if credentials.granted_scopes is not None and set(credentials.granted_scopes) != set(SCOPES):
        raise CalendarError("Grant both read-only Calendar permissions and try again.")
    if not credentials.refresh_token:
        raise CalendarError("Google did not provide background access. Reconnect and grant access in your browser.")
    return credentials


@dataclass(frozen=True)
class CalendarEvent:
    key: str
    title: str
    start: datetime


def pages(session, resource, **params):
    seen = set()
    while True:
        response = session.get(f"{API_ROOT}/{resource}", params=params, timeout=12, allow_redirects=False)
        if response.status_code != 200:
            raise CalendarHTTPError(response.status_code)
        page = response.json()
        yield from page.get("items", ())
        token = page.get("nextPageToken")
        if not token:
            return
        if token in seen:
            raise CalendarError("Google returned a repeated page. Try syncing again.")
        seen.add(token)
        params = {**params, "pageToken": token}


def calendar_list(session):
    entries = pages(session, "users/me/calendarList", minAccessRole="reader", showHidden="true",
                    fields="nextPageToken,items(id,summary,summaryOverride)")
    return {item["id"]: item.get("summaryOverride") or item.get("summary") or "Untitled calendar" for item in entries}


def upcoming_events(session, calendars, now):
    recent = now - START_GRACE
    horizon = now + timedelta(days=1)
    result = {}
    unavailable = 0
    for calendar in calendars:
        resource = f"calendars/{quote(calendar, safe='')}/events"
        try:
            entries = tuple(pages(session, resource, timeMin=recent.isoformat(), timeMax=horizon.isoformat(),
                                  timeZone="UTC", singleEvents="true", showDeleted="false",
                                  fields="nextPageToken,items(id,iCalUID,summary,start(dateTime),status)"))
        except CalendarHTTPError as exc:
            if exc.status not in (404, 410):
                raise
            unavailable += 1
            continue
        for item in entries:
            stamp = item.get("start", {}).get("dateTime")
            if not stamp or item.get("status") == "cancelled":
                continue
            try:
                start = datetime.fromisoformat(stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp)
            except ValueError:
                continue
            if start.tzinfo is None or not recent <= start < horizon:
                continue
            uid = item.get("iCalUID") or f"{calendar}/{item['id']}"
            # Shared meetings keep their iCalUID across calendars. Recurring
            # occurrences sharing that UID still have distinct start times.
            key = hashlib.sha256(f"{uid}\n{start.timestamp()}".encode("utf-8")).hexdigest()
            title = " ".join((item.get("summary") or "Calendar event").split())[:180]
            result.setdefault(key, CalendarEvent(key, title or "Calendar event", start))
    return tuple(sorted(result.values(), key=lambda event: (event.start, event.title))), unavailable


def read_google(credentials, calendars=None):
    load_google_tools()
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials

    if isinstance(credentials, dict):
        credentials = Credentials.from_authorized_user_info(credentials, SCOPES)
    with AuthorizedSession(credentials, refresh_timeout=12) as session:
        result = calendar_list(session) if calendars is None else upcoming_events(session, calendars, datetime.now(timezone.utc))
    return json.loads(credentials.to_json()), result


class GoogleCalendarSync:
    def __init__(self, path):
        self.path = path
        self.credentials = None
        self.selected = ()
        self.calendars = {}
        self.events = ()
        self.status = "Disconnected"
        self.results = SimpleQueue()
        self.finish = None
        self.next_poll = 0.0
        self.last_sync = None
        self.enabled_at = datetime.now(timezone.utc)
        self.delivered = {}
        self.unreadable = False
        try:
            self.credentials, self.selected = read_connection(path)
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, KeyError):
            self.status = "The saved Google Calendar connection could not be opened."
            self.unreadable = True
        else:
            self.status = "Connected"

    @property
    def busy(self):
        return self.finish is not None

    def _start(self, work, finish, status):
        if self.busy:
            return
        self.finish = finish
        self.status = status

        def run():
            try:
                self.results.put((work(), None))
            except ImportError:
                self.results.put((None, "Install the Google Calendar tools in the setup guide."))
            except CalendarError as exc:
                self.results.put((None, str(exc)))
            except Exception:
                # HTTP and OAuth exceptions can contain URLs or credentials.
                self.results.put((None, "Google Calendar could not connect or sync. Check access or reconnect."))

        Thread(target=run, daemon=True, name="Desk Buddy Google Calendar").start()

    def connect(self, client_path):
        if self.credentials is None and not self.unreadable:
            self._start(lambda: read_google(authorize(client_path)), self._save_calendars,
                        "Waiting for Google sign-in…")

    def refresh_calendars(self):
        if self.credentials is not None:
            self._start(lambda: read_google(self.credentials), self._save_calendars, "Loading calendars…")

    def _save_calendars(self, result):
        credentials, calendars = result
        self._save(credentials, self.selected)
        self.calendars = calendars
        self.status = "Connected" if self.selected else "Connected · select calendars"

    def select(self, calendars):
        if self.busy or self.credentials is None:
            return
        selection = tuple(key for key in self.calendars if key in calendars)
        if selection == self.selected:
            return
        self._save(self.credentials, selection)
        self.events = ()
        self.last_sync = None
        self.enabled_at = datetime.now(timezone.utc)
        self.next_poll = 0.0
        self.status = "Connected" if selection else "Connected · select calendars"

    def _save(self, credentials, calendars):
        if credentials != self.credentials or calendars != self.selected:
            save_connection(self.path, credentials, calendars)
        self.credentials, self.selected = credentials, calendars

    def sync_now(self):
        if self.busy or not self.selected:
            return
        self.next_poll = time.monotonic() + SYNC_SECONDS
        self._start(lambda: read_google(self.credentials, self.selected), self._save_events, "Syncing events…")

    def _save_events(self, result):
        credentials, (events, unavailable) = result
        self._save(credentials, self.selected)
        self.events = events
        self.last_sync = time.monotonic()
        synced = len(self.selected) - unavailable
        self.status = f"Synced {synced} calendar{'s' if synced != 1 else ''}"
        if unavailable:
            self.status += f" · {unavailable} unavailable"

    def disconnect(self):
        if self.busy:
            return
        self.path.unlink(missing_ok=True)
        self.credentials = None
        self.selected = ()
        self.calendars = {}
        self.events = ()
        self.delivered.clear()
        self.last_sync = None
        self.unreadable = False
        self.status = "Disconnected"

    def tick(self, now=None):
        try:
            result, error = self.results.get_nowait()
        except Empty:
            pass
        else:
            finish, self.finish = self.finish, None
            if error:
                self.status = error
                self.last_sync = None
            else:
                try:
                    finish(result)
                except (OSError, ValueError):
                    self.status = "Could not save the Google Calendar connection."
                    self.last_sync = None
        if time.monotonic() >= self.next_poll:
            self.sync_now()
        if self.last_sync is None or time.monotonic() - self.last_sync > 2 * SYNC_SECONDS:
            return ()
        now = datetime.now(timezone.utc) if now is None else now
        recent = max(self.enabled_at, now - START_GRACE)
        self.delivered = {key: start for key, start in self.delivered.items() if start >= now - timedelta(days=1)}
        due = tuple(event for event in self.events if recent <= event.start <= now and event.key not in self.delivered)
        self.delivered.update((event.key, event.start) for event in due)
        return due
