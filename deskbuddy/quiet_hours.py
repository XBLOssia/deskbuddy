"""Daily quiet hours for optional prism backlight pulses."""

from dataclasses import dataclass
from datetime import datetime

from .brightness_schedule import parse_clock


@dataclass(frozen=True)
class QuietHours:
    enabled: bool = False
    start: str = "22:00"
    end: str = "07:00"
    allow_name_pulses: bool = False

    def __post_init__(self):
        if type(self.enabled) is not bool or type(self.allow_name_pulses) is not bool:
            raise ValueError("Invalid quiet hours preferences.")
        if parse_clock(self.start) == parse_clock(self.end):
            raise ValueError("Choose different start and end times.")

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or data.keys() - cls.__dataclass_fields__.keys():
            raise ValueError("Invalid quiet hours settings.")
        return cls(**data)

    def active_at(self, timestamp):
        if not self.enabled:
            return False
        local = datetime.fromtimestamp(timestamp).strftime("%H:%M")
        if self.start < self.end:
            return self.start <= local < self.end
        return local >= self.start or local < self.end
