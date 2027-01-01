"""Build a prism's view of the queue without acknowledging or mutating desktop events."""

from copy import copy
from dataclasses import dataclass, replace

from .carousel import CarouselRotation
from .diagnostics import Feed, IdleDelay
from .prism import EXHAUSTED_STATES, display_state
from .prism_preview import ORDINARY
from .prism_settings import PrismSettings
from .services import SERVICES, present_outages
from .model import Attention, INPUT_STATUSES, Model, Timer


BRIEF_SECONDS = 2.4
SERVICE_SOURCE = {name: key for key, name in SERVICES.items()}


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
        model.alert_rules = rules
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
        timer_effect = rules.effect("timer")
        if "timer" in blocked or timer_effect == "off":
            timer_effect = "hold"

        pending, parked, candidates = [], [], []
        wall_time = source.clock()
        current_keys = set()
        for alert in source.queue():
            kind = alert.notice_type
            effect = rules.effect(kind)
            if origin(alert) in muted or effect == "off":
                continue
            token = (alert.key, alert.created, alert.count)
            current_keys.add(token)
            expired = effect == "twice" and token in self.shown and now - self.shown[token] >= BRIEF_SECONDS
            timed_out = effect in ("default", "steady") and alert.background_due(wall_time, rules)
            if kind in blocked or expired or timed_out:
                if kind == "reply" or (kind == "question" and kind not in blocked):
                    pending.append(alert)
                    parked.append(alert)
                continue
            pending.append(alert)
            candidates.append(alert)
        self.shown = {k: t for k, t in self.shown.items() if k in current_keys}
        attention = Attention.select(pending, parked, candidates, wall_time)
        foreground = attention.foreground
        effect = rules.effect(foreground.notice_type) if foreground else "default"
        if effect == "twice":
            token = (foreground.key, foreground.created, foreground.count)
            if token not in self.shown:
                # Alternate one bit so consecutive notices with identical labels
                # restart the two pulses without sending any event IDs to the board.
                self.alternate_brief = not self.alternate_brief
                self.shown[token] = now

        model.alerts = pending
        load = 0 if "load" in muted else original.load
        if model.service_health is not None:
            present_outages(model, model.service_health, muted, "connection" in blocked, attention=attention)
        elif "connection" in blocked or (model.connection_issue and
                                          SERVICE_SOURCE.get(model.connection_issue.service) in muted):
            model.connection_issue = None
        feed = Feed.capture(model, started, attention, original.snapshot[2], load)
        if started:
            # Use the same sampled countdown and fractional progress on every link.
            feed = replace(feed, snapshot=(feed.snapshot[0], *original.snapshot[1:4], *feed.snapshot[4:]))
        feed = replace(feed, effect=effect, timer_effect=timer_effect,
                       alternate_brief=effect == "twice" and self.alternate_brief)
        return RoomOutput(model, feed, queued, attention)


@dataclass(frozen=True)
class RoomFrame:
    layout: PrismSettings
    output: RoomOutput
    idle_due: bool
    slide: int | None
    usage_parked: bool = False


class RoomPlayback:
    """One room's alert durations, idle delay and carousel, independent of the UI selection."""

    def __init__(self):
        self.router = RoomRouter()
        self.delay = IdleDelay()
        self.rotation = CarouselRotation()

    def frame(self, prefs, routing, view, source, feed, queued, now, *, disconnected=False, manual=False):
        carousel = source.carousel
        rotating = carousel.enabled and prefs.default is None
        output = self.router.project(source, feed, queued, routing, rotating, now)
        room = prefs.resolve(source, view, source.default_graph or source.idle_clock.placement)
        state = output.feed.snapshot[0]
        since = output.model.usage_exhausted_since
        parked = (state in EXHAUSTED_STATES and since is not None
                  and source.timer_clock() - since >= output.model.alert_rules.usage_seconds)
        normal = output.feed
        if parked:
            # The prism accepts clocks and graphs only with ordinary activity
            # labels. Keep the exhausted pose on pet slides and in the model.
            activity = copy(output.model)
            activity.codex_usage = None
            label = display_state(activity, output.attention)
            if label not in ORDINARY:
                label = "IDLE"
            normal = replace(normal, snapshot=(label, *normal.snapshot[1:]))
        # A pet slide continues to report exhaustion to the board, so its
        # idle clock must not advance a different timer in the preview.
        previous = self.rotation.index if self.rotation.options == carousel else 0
        current = replace(room, default=carousel.views[previous]) if rotating else room
        active = normal if current.default == "main" or current.graphs[1] else output.feed
        due = self.delay.due(now, current, active, output.queued)
        if manual and rotating:
            due = False
        paused = not rotating or due or disconnected or manual or normal.snapshot[0] not in ORDINARY
        slide = self.rotation.view(carousel, now, paused=paused)
        if rotating:
            room = replace(room, default=slide)
        if parked:
            if room.default == "main" or room.graphs[1]:
                output.feed = normal
            else:
                # Returning to this slide should display the final pose once.
                room = replace(room, motion=False)
            if output.feed is not active:
                self.delay.due(now, room, output.feed, output.queued)
        return RoomFrame(room, output, due, self.rotation.index if rotating else None, parked)
