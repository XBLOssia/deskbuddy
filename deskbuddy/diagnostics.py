"""Separate the live prism feed from temporary desktop test signals."""

from copy import copy
from dataclasses import dataclass

from .connectivity import connection_issue
from .prism import countdown_snapshot, display_snapshot


@dataclass(frozen=True)
class ServiceHealth:
    internet: bool | None
    codex: bool | None
    studio: str | None

    def issue(self, model, muted=(), test_timer=False):
        busy = model.counts()[0] or model.timer.running or test_timer
        services = {} if "codex" in muted else {"Codex": self.codex}
        if model.comfyui and not busy:
            services["ComfyUI"] = model.comfyui.reachable
        if self.studio and "studio" not in muted and not busy and not model.comfyui_work:
            services["LM Studio"] = {"Online": True, "Offline": False, "Unavailable": False}.get(self.studio)
        return connection_issue(None if "network" in muted else self.internet, services)


def activity(model, codex, internet, studio, live_transition, test_transition,
             usage_preview=None, connection_preview=None, test_timer=None):
    """Compute live activity first so a simulation cannot mask a room's outage or usage transition."""
    live = copy(model)
    live.clear_simulations()
    now = model.timer_clock()
    working = bool(live.counts()[0] or live.timer.running)
    live.codex_usage = codex.reading
    live.usage_recovering = live_transition.observe(codex.reading, working, now)
    live.usage_closed_working = bool(live_transition.closed_working)

    live.service_health = ServiceHealth(internet, codex.reachable, studio)
    live.connection_issue = live.service_health.issue(live)
    model.service_health = None if connection_preview else live.service_health
    testing_work = bool(model.counts()[0] or model.timer.running or test_timer)
    model.connection_issue = (connection_issue(connection_preview != "network", {"Codex": False})
                              if connection_preview else model.service_health.issue(model, test_timer=bool(test_timer)))
    model.codex_usage = live.codex_usage if usage_preview is None else usage_preview
    model.usage_recovering = (live.usage_recovering if usage_preview is None else
                              test_transition.observe(usage_preview, testing_work, now))
    model.usage_closed_working = (live.usage_closed_working if usage_preview is None else
                                  bool(test_transition.closed_working))
    if test_timer is None:
        return live, model
    preview = copy(model)
    preview.timer = test_timer.timer
    preview.countdown_run = test_timer.countdown_run
    return live, preview


@dataclass(frozen=True)
class Feed:
    snapshot: tuple
    countdown: tuple | None
    load: int
    effect: str = "default"
    timer_effect: str = "default"
    alternate_brief: bool = False

    @classmethod
    def capture(cls, model, started, attention, value, load):
        return cls(display_snapshot(model, started, attention, timer_value=value), countdown_snapshot(model), load)

    def send(self, link, queued):
        options = {}
        if self.effect != "default" or self.timer_effect != "default":
            options["effects"] = (self.effect, self.timer_effect)
        if self.alternate_brief:
            options["alternate_brief"] = True
        link.set_snapshot(self.snapshot, countdown=self.countdown, load_flags=self.load, queued_jobs=queued, **options)


class IdleDelay:
    """Track each preview's delay independently, ignoring parked replies like the firmware."""

    def __init__(self):
        self.key = self.since = None

    def due(self, now, room, feed, queued):
        state, phase, seconds, fraction, count, replies = feed.snapshot
        graph = bool(room.graphs[0])
        load = 0 if graph else feed.load
        key = state, phase, seconds, fraction, count - replies, load, queued, room.view, room.idle, room.minutes
        if key != self.key:
            self.key, self.since = key, now
        return (room.idle != "keep" and state == "IDLE" and count == replies and not load and not queued
                and now - self.since >= 60 * room.minutes)
