"""Saved delivery and interruption choices. Older profiles mirror everything."""

from dataclasses import asdict, dataclass


SOURCES = {
    "codex": "Codex", "claude": "Claude Code", "comfyui": "ComfyUI",
    "studio": "LM Studio", "timer": "Timer", "calendar": "Google Calendar",
    "name": "Name detection", "network": "Internet connection", "load": "CPU / GPU lights",
}
NOTICES = {"name": "Name", "calendar": "Calendar", "timer": "Timer done",
           "question": "Question", "approval": "Approval", "reply": "Reply ready"}
INTERRUPTS = {**NOTICES, "interrupted": "Interrupted", "usage": "Usage limits", "connection": "Connection issues"}
EFFECTS = {"default": "Default", "repeat": "Keep pulsing", "twice": "Pulse twice", "steady": "Steady", "off": "Off"}


def checked_keys(values, choices):
    if (not isinstance(values, (list, tuple)) or any(not isinstance(v, str) or v not in choices for v in values)
            or len(set(values)) != len(values)):
        raise ValueError("Invalid prism delivery choices.")
    return tuple(values)


@dataclass(frozen=True)
class AlertRules:
    blocked: tuple = ()
    effects: tuple = ()
    question_minutes: int = 10
    usage_seconds: int = 15

    def __post_init__(self):
        checked_keys(self.blocked, INTERRUPTS)
        if type(self.question_minutes) is not int or not 1 <= self.question_minutes <= 1440:
            raise ValueError("Enter 1–1440 minutes for questions.")
        if type(self.usage_seconds) is not int or not 1 <= self.usage_seconds <= 600:
            raise ValueError("Enter 1–600 seconds for out of usage.")
        if (not isinstance(self.effects, tuple)
                or any(not isinstance(pair, tuple) or len(pair) != 2 or pair[0] not in NOTICES
                       or pair[1] not in EFFECTS for pair in self.effects)
                or len(dict(self.effects)) != len(self.effects)):
            raise ValueError("Invalid alert effects.")

    def effect(self, kind):
        return dict(self.effects).get(kind, "default")

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or data.keys() - cls.__dataclass_fields__.keys():
            raise ValueError("Invalid alert rules.")
        effects = data.get("effects", ())
        if not isinstance(effects, (list, tuple)) or any(
                not isinstance(p, (list, tuple)) or not all(isinstance(s, str) for s in p) for p in effects):
            raise ValueError("Invalid alert effects.")
        return cls(**{**data, "blocked": checked_keys(data.get("blocked", ()), INTERRUPTS),
                      "effects": tuple(map(tuple, effects))})


@dataclass(frozen=True)
class Routing:
    muted: tuple = ()
    rules: AlertRules | None = None

    def __post_init__(self):
        checked_keys(self.muted, SOURCES)
        if self.rules is not None and not isinstance(self.rules, AlertRules):
            raise ValueError("Invalid room alert rules.")

    def saved(self):
        return asdict(self)

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or data.keys() - {"muted", "rules"}:
            raise ValueError("Invalid prism routing.")
        rules = data.get("rules")
        return cls(checked_keys(data.get("muted", ()), SOURCES),
                   AlertRules.restore(rules) if rules is not None else None)
