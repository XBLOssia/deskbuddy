"""Settings and timing for the prism's rotating default display."""

from dataclasses import dataclass

from .idle_graphs import DEFAULT_DISPLAYS


MIN_DWELL_SECONDS = 5
MAX_DWELL_SECONDS = 300


@dataclass(frozen=True)
class CarouselOptions:
    enabled: bool = False
    views: tuple[str, ...] = ("idle", "main", "split")
    seconds: int = 15
    durations: tuple[int, ...] = ()

    def __post_init__(self):
        if (type(self.enabled) is not bool or type(self.seconds) is not int
                or not MIN_DWELL_SECONDS <= self.seconds <= MAX_DWELL_SECONDS):
            raise ValueError(f"Set a rotation interval from {MIN_DWELL_SECONDS} to {MAX_DWELL_SECONDS} seconds.")
        if (not isinstance(self.views, tuple) or not 2 <= len(self.views) <= len(DEFAULT_DISPLAYS)
                or any(not isinstance(view, str) or view not in DEFAULT_DISPLAYS for view in self.views)
                or len(set(self.views)) != len(self.views)):
            raise ValueError("Choose at least two different carousel views.")
        if (not isinstance(self.durations, tuple) or self.durations and len(self.durations) != len(self.views)
                or any(type(n) is not int or not MIN_DWELL_SECONDS <= n <= MAX_DWELL_SECONDS for n in self.durations)):
            raise ValueError("Set each view to 5–300 seconds.")

    @property
    def intervals(self):
        return self.durations or (self.seconds,) * len(self.views)

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or data.keys() - cls.__dataclass_fields__.keys():
            raise ValueError("Invalid carousel settings.")
        if "views" in data:
            if not isinstance(data["views"], (list, tuple)):
                raise ValueError("Invalid carousel views.")
            data = {**data, "views": tuple(data["views"])}
        if "durations" in data:
            if not isinstance(data["durations"], (list, tuple)):
                raise ValueError("Invalid carousel timings.")
            data = {**data, "durations": tuple(data["durations"])}
        return cls(**data)


class CarouselRotation:
    def __init__(self):
        self.options = None
        self.index = 0
        self.elapsed = 0.0
        self.last = 0.0
        self.paused = True

    def view(self, options, now, *, paused=False):
        if options != self.options:
            self.options = options
            self.index = 0
            self.elapsed = 0.0
        elif not self.paused:
            self.elapsed += max(0, now - self.last)
        if not paused:
            intervals = options.intervals
            self.elapsed %= sum(intervals)
            while self.elapsed >= intervals[self.index]:
                self.elapsed -= intervals[self.index]
                self.index = (self.index + 1) % len(options.views)
        self.last, self.paused = now, paused
        return options.views[self.index]

    def advance(self):
        if self.options:
            self.index = (self.index + 1) % len(self.options.views)
            self.elapsed = 0.0
