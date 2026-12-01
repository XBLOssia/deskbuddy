from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from deskbuddy.google_calendar import CalendarEvent, GoogleCalendarSync, calendar_list, upcoming_events


def response(data=None, status=200):
    return Mock(status_code=status, **{"json.return_value": data})


class GoogleCalendarTest(unittest.TestCase):
    def test_lists_all_calendar_pages_and_prefers_the_users_label(self):
        session = Mock()
        session.get.side_effect = [
            response({"items": [{"id": "one", "summary": "One"}], "nextPageToken": "next"}),
            response({"items": [{"id": "two", "summary": "Two", "summaryOverride": "My calendar"}]}),
        ]
        self.assertEqual(calendar_list(session), {"one": "One", "two": "My calendar"})
        self.assertEqual(session.get.call_args.kwargs["params"]["pageToken"], "next")
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_reads_selected_calendars_dedupes_shared_events_and_handles_removed_calendar(self):
        now = datetime(2026, 6, 4, 15, tzinfo=timezone.utc)
        meeting = {"id": "first", "iCalUID": "shared", "summary": "Planning",
                   "start": {"dateTime": "2026-06-04T10:05:00-05:00"}}
        session = Mock()
        session.get.side_effect = [
            response({"items": [
                meeting,
                {"id": "all-day", "start": {"date": "2026-06-04"}},
                {"id": "cancelled", "status": "cancelled", "start": meeting["start"]},
            ]}),
            response(status=404),
            response({"items": [
                {**meeting, "id": "copy", "start": {"dateTime": "2026-06-04T15:05:00Z"}},
                {**meeting, "id": "next-occurrence", "start": {"dateTime": "2026-06-04T15:30:00Z"}},
            ]}),
        ]
        events, unavailable = upcoming_events(session, ("one@example.test", "removed", "two/part"), now)
        self.assertEqual(unavailable, 1)
        self.assertEqual([event.start.astimezone(timezone.utc) for event in events], [
            now + timedelta(minutes=5), now + timedelta(minutes=30),
        ])
        self.assertEqual(len({event.key for event in events}), 2)
        urls = [call.args[0] for call in session.get.call_args_list]
        self.assertTrue(urls[0].endswith("/calendars/one%40example.test/events"))
        self.assertTrue(urls[2].endswith("/calendars/two%2Fpart/events"))
        for call in session.get.call_args_list:
            self.assertEqual(call.kwargs["params"]["singleEvents"], "true")
            self.assertNotIn("attendees", call.kwargs["params"]["fields"])

    def test_saves_only_selected_calendars_and_announces_recent_start_once(self):
        start = datetime(2026, 6, 4, 15, tzinfo=timezone.utc)
        with TemporaryDirectory() as folder, patch("deskbuddy.google_calendar.save_connection") as save, patch(
                "deskbuddy.google_calendar.time.monotonic", return_value=100.0):
            sync = GoogleCalendarSync(Path(folder) / "google-calendar.json")
            self.assertIsNone(sync.credentials)
            sync._save_calendars(({"refresh_token": "fixture"}, {"one": "One", "two": "Two", "three": "Three"}))
            sync.select({"two", "one"})
            self.assertEqual(save.call_args.args[-1], ("one", "two"))
            sync.enabled_at = start - timedelta(minutes=10)
            sync.next_poll = 160.0
            due = CalendarEvent("one", "Meeting", start)
            old = CalendarEvent("old", "Older meeting", start - timedelta(minutes=5))
            sync._save_events((sync.credentials, ((old, due), 0)))
            self.assertEqual(sync.tick(start), (due,))
            self.assertEqual(sync.tick(start), ())
            sync.disconnect()
            self.assertEqual(sync.tick(start), ())
            self.assertIsNone(sync.credentials)
