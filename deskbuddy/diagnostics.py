"""Separate the live prism feed from temporary desktop test signals."""

from copy import copy
from dataclasses import dataclass

from .services import PET_FLAGS, activity_pet, present_outages
from .prism import countdown_snapshot, display_snapshot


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
    live.usage_exhausted_since = live_transition.exhausted_since

    reports = {"network": internet, "codex": codex.reachable}
    if live.comfyui:
        reports["comfyui"] = live.comfyui.reachable
    if studio:
        reports["studio"] = {"Online": True, "Offline": False, "Unavailable": False}.get(studio)
    live.service_health = model.outages.observe(model.services, now, **reports)
    present_outages(live, live.service_health)
    model.service_health = live.service_health
    if connection_preview:
        source = "network" if connection_preview == "network" else "codex"
        model.service_health = ((source, "stay"),)
    present_outages(model, model.service_health, test_timer=bool(test_timer))
    testing_work = bool(model.counts()[0] or model.timer.running or test_timer)
    model.codex_usage = live.codex_usage if usage_preview is None else usage_preview
    model.usage_recovering = (live.usage_recovering if usage_preview is None else
                              test_transition.observe(usage_preview, testing_work, now))
    transition = live_transition if usage_preview is None else test_transition
    model.usage_closed_working = bool(transition.closed_working)
    model.usage_exhausted_since = transition.exhausted_since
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
    pet: str = "default"
    badges: int = 0

    @classmethod
    def capture(cls, model, started, attention, value, load):
        snapshot = display_snapshot(model, started, attention, timer_value=value)
        return cls(snapshot, countdown_snapshot(model), load,
                   pet=activity_pet(model, snapshot[0], attention), badges=model.service_badges)

    def send(self, link, queued):
        options = {}
        if self.badges or self.pet != "default":
            options["service_flags"] = self.badges | PET_FLAGS[self.pet]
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
