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

    def __post_init__(self):
        if (type(self.enabled) is not bool or type(self.seconds) is not int
                or not MIN_DWELL_SECONDS <= self.seconds <= MAX_DWELL_SECONDS):
            raise ValueError(f"Set a rotation interval from {MIN_DWELL_SECONDS} to {MAX_DWELL_SECONDS} seconds.")
        if (not isinstance(self.views, tuple) or not 2 <= len(self.views) <= len(DEFAULT_DISPLAYS)
                or any(not isinstance(view, str) or view not in DEFAULT_DISPLAYS for view in self.views)
                or len(set(self.views)) != len(self.views)):
            raise ValueError("Choose at least two different carousel views.")

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or data.keys() - cls.__dataclass_fields__.keys():
            raise ValueError("Invalid carousel settings.")
        if "views" in data:
            if not isinstance(data["views"], (list, tuple)):
                raise ValueError("Invalid carousel views.")
            data = {**data, "views": tuple(data["views"])}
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
            steps, self.elapsed = divmod(self.elapsed, options.seconds)
            self.index = (self.index + int(steps)) % len(options.views)
        self.last, self.paused = now, paused
        return options.views[self.index]

    def advance(self):
        if self.options:
            self.index = (self.index + 1) % len(self.options.views)
            self.elapsed = 0.0
