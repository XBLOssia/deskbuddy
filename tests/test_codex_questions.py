from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from deskbuddy.codex_activity import ActivityScope
from deskbuddy.codex_desktop import DesktopActivity
from deskbuddy.codex_questions import ASYNC_QUESTION, SYNC_QUESTION
from deskbuddy.model import Model
from deskbuddy.prism import display_snapshot


SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def record(item, *, kind="response_item", timestamp="2026-01-01T00:00:01Z"):
    return json.dumps({"type": kind, "timestamp": timestamp, "payload": item}) + "\n"


def question(call, count=1, *, tool=ASYNC_QUESTION, **kwargs):
    arguments = {"questions": [{"title": "Example question"} for _ in range(count)]}
    return record({"type": "function_call", "name": tool, "call_id": call,
                   "arguments": json.dumps(arguments)}, **kwargs)


def result(call, output='{"accepted":true}'):
    return record({"type": "function_call_output", "call_id": call, "output": output})


def answer(call, index, *, role="user"):
    items = [{"questionItemId": json.dumps([ASYNC_QUESTION, call, index]), "answer": "Example answer"}]
    body = f"<send_user_message_question_reply>\n{json.dumps(items)}\n</send_user_message_question_reply>"
    return record({"type": "message", "role": role, "content": [{"type": "input_text", "text": body}]})


class DesktopQuestionTest(unittest.TestCase):
    def test_async_forms_show_after_acceptance_and_clear_independently(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "watched.jsonl"
            watcher = DesktopActivity(ActivityScope("thread", thread_id="watched"), since=SINCE)
            model = Model()

            def check(records, expected_events, expected_state, pending):
                with path.open("a", encoding="utf-8") as stream:
                    stream.write(records)
                events = list(watcher.read(path, "watched"))
                self.assertEqual(events, [(name, "watched", identity) for name, identity in expected_events])
                for event in events:
                    model.codex_event(*event)
                self.assertEqual(display_snapshot(model, False), (expected_state, "N", 0, 0, pending, 0))

            check(question("first", 2) + question("refused") + result("refused", '{"accepted":false}'),
                  [], "IDLE", 0)
            check(result("first") + question("second", tool="functions.request_user_input_async") + result("second"),
                  [("QuestionOpened", "first"), ("QuestionOpened", "second")], "INPUT NEEDED", 2)
            self.assertEqual(model.status(), "Input needed")
            self.assertTrue(model.attention().foreground.dismissible)
            self.assertEqual(model.counts(), (0, 2, 0))
            check(answer("first", 0) + answer("first", 0) + answer("first", 1, role="assistant"),
                  [], "INPUT NEEDED", 2)
            check(record({"type": "task_complete", "turn_id": "turn"}, kind="event_msg"),
                  [("TurnEnded", "turn")], "INPUT NEEDED", 2)
            check(answer("first", 1), [("QuestionResolved", "first")], "INPUT NEEDED", 1)
            check(answer("second", 0), [("QuestionResolved", "second")], "IDLE", 0)
            self.assertEqual(model.counts(), (0, 0, 0))

    def test_dismiss_question_locally_ignores_replay_and_preserves_next_call(self):
        model = Model()
        model.codex_event("UserPromptSubmit", "watched", "turn")
        model.codex_event("QuestionOpened", "watched", "first")
        self.assertTrue(model.acknowledge(model.attention().foreground.key))
        self.assertFalse(model.codex_event("QuestionOpened", "watched", "first"))
        self.assertEqual(display_snapshot(model, False), ("CODEX WORKING", "N", 0, 0, 0, 0))
        self.assertTrue(model.codex_event("QuestionOpened", "watched", "second"))
        model.codex_event("QuestionResolved", "watched", "first")
        self.assertFalse(model.dismissed_questions)
        self.assertEqual(model.attention().foreground.key, "codex:watched:question:second")
        self.assertTrue(model.dismiss_all())
        self.assertFalse(model.codex_event("QuestionOpened", "watched", "second"))
        model.codex_event("SessionEnd", "watched", None)
        self.assertFalse(model.dismissed_questions)

    def test_blocking_question_clears_on_result_or_ended_turn(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "watched.jsonl"
            path.write_text(
                question("old", tool=SYNC_QUESTION, timestamp="2025-12-31T23:59:59Z")
                + question("first", tool=SYNC_QUESTION) + result("first", '{"answers":{}}')
                + question("second", tool=SYNC_QUESTION)
                + record({"type": "turn_aborted", "turn_id": "turn"}, kind="event_msg"),
                encoding="utf-8",
            )
            watcher = DesktopActivity(ActivityScope("thread", thread_id="watched"), since=SINCE)
            self.assertEqual(list(watcher.read(path, "watched")), [
                ("QuestionOpened", "watched", "first"), ("QuestionResolved", "watched", "first"),
                ("QuestionOpened", "watched", "second"), ("QuestionResolved", "watched", "second"),
                ("Interrupt", "watched", "turn"),
            ])

    def test_open_questions_from_different_threads_stay_separate(self):
        model = Model()
        for thread in ("first", "second"):
            self.assertTrue(model.codex_event("QuestionOpened", thread, "call"))
            self.assertFalse(model.codex_event("QuestionOpened", thread, "call"))
        model.codex_event("QuestionsCleared", "first", None)
        self.assertEqual(model.attention().foreground.session_id, "codex:second")
        model.codex_event("QuestionResolved", "second", "call")
        self.assertIsNone(model.attention().foreground)
