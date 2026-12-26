"""Sparse room preferences. Missing values always follow the shared display."""

from dataclasses import asdict, dataclass, fields

from .idle_graphs import DEFAULT_DISPLAYS, IDLE_DISPLAYS, GRAPH_MODES
from .model import MAX_IDLE_SLEEP_MINUTES
from .quiet_hours import QuietHours


@dataclass(frozen=True)
class PrismSettings:
    brightness: int | None = None
    view: str | None = None
    default: str | None = None
    idle: str | None = None
    minutes: int | None = None
    pulses: bool | None = None
    quiet: QuietHours | None = None
    motion: bool | None = None

    def __post_init__(self):
        if self.brightness is not None and (type(self.brightness) is not int or not 0 <= self.brightness <= 100):
            raise ValueError("Enter brightness from 0 to 100%.")
        if self.minutes is not None and (type(self.minutes) is not int or not 1 <= self.minutes <= MAX_IDLE_SLEEP_MINUTES):
            raise ValueError("Enter an idle delay from 1 to 1440 minutes.")
        for value, choices in ((self.view, ("character", "symbol")), (self.default, DEFAULT_DISPLAYS),
                               (self.idle, IDLE_DISPLAYS)):
            if value is not None and (not isinstance(value, str) or value not in choices):
                raise ValueError("Invalid prism view.")
        if any(value is not None and type(value) is not bool for value in (self.pulses, self.motion)):
            raise ValueError("Invalid alert or animation setting.")
        if self.quiet is not None and not isinstance(self.quiet, QuietHours):
            raise ValueError("Invalid quiet hours.")

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or data.keys() - {field.name for field in fields(cls)}:
            raise ValueError("Invalid prism settings.")
        if "quiet" in data:
            data = {**data, "quiet": QuietHours.restore(data["quiet"])}
        return cls(**data)

    def saved(self):
        return {key: value for key, value in asdict(self).items() if value is not None}

    def resolve(self, model, view, default):
        idle = self.idle or ("keep" if model.keep_default_display else
                             model.idle_graph or ("blank" if model.prism_idle_sleep else "clock"))
        return PrismSettings(
            brightness=self.brightness, view=self.view or view, default=self.default or default,
            idle=idle, minutes=self.minutes or model.prism_idle_minutes,
            pulses=model.prism_pulses if self.pulses is None else self.pulses,
            quiet=self.quiet or model.quiet_hours,
            motion=not model.reduced_motion if self.motion is None else self.motion)

    @property
    def placement(self):
        return "idle" if self.default in GRAPH_MODES else self.default

    @property
    def graphs(self):
        return tuple(mode if mode in GRAPH_MODES else "" for mode in (self.idle, self.default))
