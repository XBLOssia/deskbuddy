"""Match scoped Desktop question records to their exact responses."""

from dataclasses import dataclass
from datetime import datetime
import json

from .codex_activity import IDENTIFIER


ASYNC_QUESTION = "request_user_input_async"
SYNC_QUESTION = "request_user_input"
ANSWER_START = "<send_user_message_question_reply>"
ANSWER_END = "</send_user_message_question_reply>"


@dataclass
class _Question:
    remaining: set[int] | None
    announced: bool


def _question_tool(name):
    if isinstance(name, str):
        return name.removeprefix("functions.")
    return ""


class DesktopQuestions:
    def __init__(self, since):
        self.since = since
        self.pending = {}

    def read(self, raw):
        prefix = raw[:256]
        if b'"response_item"' not in prefix:
            return
        if b'"function_call"' in prefix:
            if b'request_user_input' not in raw[:512]:
                return
        elif not self.pending or (b'"function_call_output"' not in prefix and (
                b'"message"' not in prefix or ANSWER_START.encode("ascii") not in raw[:512])):
            return
        try:
            record = json.loads(raw)
            when = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00"))
            if record["type"] != "response_item" or when < self.since:
                return
            item = record["payload"]
            kind = item["type"]
            call = item.get("call_id")
            if kind == "message" and item.get("role") == "user":
                yield from self._answers(item["content"])
            elif isinstance(call, str) and IDENTIFIER.fullmatch(call):
                if kind == "function_call" and call not in self.pending:
                    yield from self._open(call, item)
                if kind == "function_call_output" and call in self.pending:
                    yield from self._result(call, item.get("output"))
        except (AttributeError, KeyError, RecursionError, TypeError, ValueError):
            return

    def _open(self, call, item):
        tool = _question_tool(item.get("name"))
        if tool not in (ASYNC_QUESTION, SYNC_QUESTION):
            return
        questions = json.loads(item["arguments"]).get("questions")
        if not isinstance(questions, list) or not 1 <= len(questions) <= 3:
            return
        if tool == SYNC_QUESTION:
            self.pending[call] = _Question(None, True)
            yield "QuestionOpened", call
        else:
            self.pending[call] = _Question(set(range(len(questions))), False)

    def _result(self, call, raw):
        question = self.pending[call]
        if question.remaining is None:
            self.pending.pop(call)
            yield "QuestionResolved", call
        elif not question.announced:
            try:
                accepted = json.loads(raw).get("accepted") is True
            except (AttributeError, TypeError, ValueError):
                accepted = False
            if accepted:
                question.announced = True
                yield "QuestionOpened", call
            else:
                self.pending.pop(call)

    def _answers(self, content):
        for part in content:
            text = part.get("text", "").strip()
            if not text.startswith(ANSWER_START) or not text.endswith(ANSWER_END):
                continue
            answers = json.loads(text[len(ANSWER_START):-len(ANSWER_END)])
            if not isinstance(answers, list):
                continue
            for answer in answers:
                try:
                    tool, call, index = json.loads(answer["questionItemId"])
                    if _question_tool(tool) != ASYNC_QUESTION or type(index) is not int:
                        continue
                    question = self.pending.get(call)
                except (KeyError, RecursionError, TypeError, ValueError):
                    continue
                if question is not None and question.remaining is not None:
                    question.remaining.discard(index)
                    if not question.remaining:
                        self.pending.pop(call)
                        if question.announced:
                            yield "QuestionResolved", call

    def end_turn(self):
        # A blocking request ends with the turn. An asynchronous form can still
        # be answered after a turn finishes.
        for call in [key for key, question in self.pending.items() if question.remaining is None]:
            self.pending.pop(call)
            yield "QuestionResolved", call
