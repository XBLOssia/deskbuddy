"""Build a prism's view of the queue without acknowledging or mutating desktop events."""

from copy import copy
from dataclasses import dataclass, replace

from .diagnostics import Feed
from .model import Attention, INPUT_STATUSES, Model, PRIORITY, REPLY_FOREGROUND_SECONDS, Timer


BRIEF_SECONDS = 2.4
SERVICE_SOURCE = {"Codex": "codex", "ComfyUI": "comfyui", "LM Studio": "studio", None: "network"}


def alert_type(alert):
    if alert.kind != "input":
        return alert.kind
    return "approval" if alert.key.endswith(":approval") else "question"


def origin(alert):
    if alert.kind in ("calendar", "name", "timer"):
        return alert.kind
    return "claude" if alert.key.startswith("claude:") else "codex"


@dataclass
class RoomOutput:
    model: Model
    feed: Feed
    queued: int
    attention: Attention


class RoomRouter:
    def __init__(self):
        self.shown = {}
        self.alternate_brief = True

    def project(self, source, original, queued, routing, carousel, now):
        rules = routing.rules or source.alert_rules
        blocked = rules.blocked if carousel else ()
        muted = routing.muted
        model = copy(source)
        model.sessions = {}
        for key, session in source.sessions.items():
            if ("claude" if key.startswith("claude:") else "codex") in muted:
                continue
            if session.status == "interrupted" and "interrupted" in blocked:
                continue
            if session.status in INPUT_STATUSES and (
                    session.status in blocked or rules.effect(session.status) in ("off", "twice")):
                continue
            model.sessions[key] = session

        if "comfyui" in muted:
            model.comfyui = None
            queued = 0
        if "codex" in muted or "usage" in blocked:
            model.codex_usage = None
            model.usage_recovering = model.usage_closed_working = False
        started = original.snapshot[1] != "N" and "timer" not in muted
        if not started:
            model.timer, model.countdown_run = Timer(), None
        if "connection" in blocked:
            model.connection_issue = None
        elif model.service_health:
            model.connection_issue = model.service_health.issue(model, muted)
        elif model.connection_issue and SERVICE_SOURCE.get(model.connection_issue.service) in muted:
            model.connection_issue = None
        timer_effect = rules.effect("timer")
        if "timer" in blocked or timer_effect == "off":
            timer_effect = "hold"

        pending, parked, candidates = [], [], []
        cutoff = source.clock() - REPLY_FOREGROUND_SECONDS
        current_keys = set()
        for alert in source.queue():
            kind = alert_type(alert)
            effect = rules.effect(kind)
            if origin(alert) in muted or effect == "off":
                continue
            token = (alert.key, alert.created, alert.count)
            current_keys.add(token)
            expired = effect == "twice" and token in self.shown and now - self.shown[token] >= BRIEF_SECONDS
            if kind in blocked or expired or (kind == "reply" and alert.created <= cutoff and effect in ("default", "steady")):
                if kind == "reply":
                    pending.append(alert)
                    parked.append(alert)
                continue
            pending.append(alert)
            candidates.append(alert)
        self.shown = {k: t for k, t in self.shown.items() if k in current_keys}
        # Preserve timer/name/calendar priority and the fresh reply exception for waiting input.
        foreground = next((a for a in candidates if PRIORITY[a.kind] == 0), None)
        if foreground is None:
            foreground = next((a for a in reversed(candidates) if a.kind == "reply" and a.created > cutoff), None)
        if foreground is None and candidates:
            foreground = candidates[0]
        effect = rules.effect(alert_type(foreground)) if foreground else "default"
        if effect == "twice":
            token = (foreground.key, foreground.created, foreground.count)
            if token not in self.shown:
                # Alternate one bit so consecutive notices with identical labels
                # restart the two pulses without sending any event IDs to the board.
                self.alternate_brief = not self.alternate_brief
                self.shown[token] = now

        model.alerts = pending
        attention = Attention(pending, foreground, parked)
        load = 0 if "load" in muted else original.load
        feed = Feed.capture(model, started, attention, original.snapshot[2], load)
        if started:
            # Use the same sampled countdown and fractional progress on every link.
            feed = replace(feed, snapshot=(feed.snapshot[0], *original.snapshot[1:4], *feed.snapshot[4:]))
        feed = replace(feed, effect=effect, timer_effect=timer_effect,
                       alternate_brief=effect == "twice" and self.alternate_brief)
        return RoomOutput(model, feed, queued, attention)
