"""Compute fixed-time brightness targets without controlling hardware.

Transitions use the first occurrence of an ambiguous local time. A transition
in a clock-forward gap occurs at the first valid local minute after that gap.
"""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
import hashlib
from importlib import resources
import math
from pathlib import Path
import re
import sys
import zoneinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

_local_tzdata = Path(__file__).resolve().parents[1] / '.local' / 'timezone-tools'
if _local_tzdata.is_dir() and str(_local_tzdata) not in sys.path:
    sys.path.append(str(_local_tzdata))
_local_solar = Path(__file__).resolve().parents[1] / '.local' / 'solar-tools'
if _local_solar.is_dir() and str(_local_solar) not in sys.path:
    sys.path.append(str(_local_solar))


@lru_cache(maxsize=1)
def time_zone_choices():
    return tuple(sorted(available_timezones(), key=str.casefold))


@dataclass(frozen=True)
class ScheduleLocation:
    zone: str
    city: str
    latitude: float
    longitude: float


LOCATION_PRESETS = {
    # USGS Geographic Names Information System, feature 655030.
    'Minneapolis': ScheduleLocation('America/Chicago', 'Minneapolis', 44.9799654, -93.2638361),
}


def _zone_table(filename):
    for directory in zoneinfo.TZPATH:
        try:
            return (Path(directory) / filename).read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            continue
    try:
        return resources.files('tzdata.zoneinfo').joinpath(filename).read_text(encoding='utf-8')
    except (ImportError, OSError, UnicodeError):
        return ''


def _coordinate(text, degree_digits):
    degrees = int(text[1:1 + degree_digits])
    minutes = int(text[1 + degree_digits:3 + degree_digits])
    seconds = int(text[3 + degree_digits:] or '0')
    value = degrees + minutes / 60 + seconds / 3600
    return -value if text[0] == '-' else value


@lru_cache(maxsize=1)
def _city_locations():
    locations = {}
    # zone.tab also carries locations for some aliases that name their own city.
    for table in ('zone1970.tab', 'zone.tab'):
        for line in _zone_table(table).splitlines():
            columns = line.split('\t', 3) if not line.startswith('#') else []
            if len(columns) < 3:
                continue
            _, position, zone = columns[:3]
            match = re.fullmatch(r'([+-](?:\d{4}|\d{6}))([+-](?:\d{5}|\d{7}))', position)
            if match:
                latitude, longitude = match.groups()
                city = zone.rsplit('/', 1)[-1].replace('_', ' ')
                locations.setdefault(zone, ScheduleLocation(
                    zone, city, _coordinate(latitude, 2), _coordinate(longitude, 3)))
    return locations


def schedule_location(choice):
    if choice in LOCATION_PRESETS:
        return LOCATION_PRESETS[choice]
    if choice in ('UTC', 'Etc/UTC', 'Zulu', 'Etc/Zulu'):
        return ScheduleLocation(choice, 'Zulu Point', 0.0, 0.0)
    return _city_locations().get(choice)


def parse_clock(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{2}:[0-9]{2}', value):
        raise ValueError('Times must use HH:MM in 24-hour format.')
    hours, minutes = map(int, value.split(':'))
    if hours > 23 or minutes > 59:
        raise ValueError('Times must use HH:MM in 24-hour format.')
    return time(hours, minutes)


def _level(value):
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError('Brightness must be a whole number from 0 to 100.')
    return value


def _first_valid_instant(local, zone):
    # A round-trip distinguishes nonexistent times from ambiguous ones.
    # A skipped civil date can require a full day of advancing.
    for _ in range(26 * 60 + 1):
        candidates = []
        for fold in (0, 1):
            candidate = local.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
            if candidate.astimezone(zone).replace(tzinfo=None) == local:
                candidates.append(candidate)
        if candidates:
            return min(candidates)
        local += timedelta(minutes=1)
    raise ValueError('Could not resolve a local transition in this time zone.')


@dataclass(frozen=True)
class FixedBrightnessSchedule:
    zone: str
    day_start: str
    night_start: str
    day_level: int
    night_level: int

    def __post_init__(self):
        if not isinstance(self.zone, str) or not self.zone:
            raise ValueError('Enter an IANA time zone.')
        try:
            ZoneInfo(self.zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError('Time zone unavailable; install IANA time-zone data or choose a valid zone.') from exc
        if parse_clock(self.day_start) == parse_clock(self.night_start):
            raise ValueError('Day and night must start at different times.')
        _level(self.day_level)
        _level(self.night_level)

    def target(self, instant):
        """Return (period, percent, stable transition ID) for an aware datetime."""
        if not isinstance(instant, datetime) or instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError('Supply a timezone-aware datetime.')
        zone = ZoneInfo(self.zone)
        now = instant.astimezone(timezone.utc)
        today = now.astimezone(zone).date()
        transitions = []
        for delta in range(-3, 1):
            day = today + timedelta(days=delta)
            for period, start, level in (('day', parse_clock(self.day_start), self.day_level),
                                         ('night', parse_clock(self.night_start), self.night_level)):
                local_start = datetime.combine(day, start)
                event = _first_valid_instant(local_start, zone)
                if event <= now:
                    transitions.append((event, local_start, period, level))
        if not transitions:
            raise ValueError('No applicable brightness transition found.')
        transition, _, period, level = max(transitions, key=lambda value: (value[0], value[1]))
        config = f'{self.zone}|{self.day_start}|{self.night_start}|{self.day_level}|{self.night_level}'
        suffix = hashlib.sha256(config.encode('utf-8')).hexdigest()[:8]
        return period, level, f'{transition:%Y%m%d%H%M}_{period}_{suffix}'

    def at(self, instant):
        """Return (period, percent) for an aware datetime; no side effects."""
        period, level, _ = self.target(instant)
        return period, level


def _astral():
    try:
        from astral import Observer
        from astral.sun import sunrise, sunset
    except ImportError as exc:
        raise ValueError('Sunrise/sunset scheduling needs Astral; install astral==3.2.') from exc
    return Observer, sunrise, sunset


@lru_cache(maxsize=128)
def _solar_events(zone_name, latitude, longitude, date):
    Observer, sunrise, sunset = _astral()
    observer = Observer(latitude=latitude, longitude=longitude)
    zone = ZoneInfo(zone_name)
    try:
        rise = sunrise(observer, date=date, tzinfo=zone).astimezone(timezone.utc)
        setting = sunset(observer, date=date, tzinfo=zone).astimezone(timezone.utc)
    except ValueError as exc:
        raise ValueError('Sunrise or sunset is unavailable for this date and location; choose fixed times.') from exc
    return rise, setting


@dataclass(frozen=True)
class SolarBrightnessSchedule:
    zone: str
    latitude: float
    longitude: float
    day_level: int
    night_level: int

    def __post_init__(self):
        if not isinstance(self.zone, str) or not self.zone:
            raise ValueError('Enter an IANA time zone.')
        try:
            ZoneInfo(self.zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError('Time zone unavailable; install IANA time-zone data or choose a valid zone.') from exc
        for value, limit in ((self.latitude, 90), (self.longitude, 180)):
            if type(value) not in (int, float) or not math.isfinite(value) or not -limit <= value <= limit:
                raise ValueError('Enter valid latitude and longitude in decimal degrees.')
        _level(self.day_level)
        _level(self.night_level)

    def events_on(self, local_date):
        """Return sunrise and sunset on the local date in the selected zone."""
        rise, setting = _solar_events(self.zone, self.latitude, self.longitude, local_date)
        zone = ZoneInfo(self.zone)
        return rise.astimezone(zone), setting.astimezone(zone)

    def target(self, instant):
        """Return (period, percent, stable transition ID) for an aware datetime."""
        if not isinstance(instant, datetime) or instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError('Supply a timezone-aware datetime.')
        now = instant.astimezone(timezone.utc)
        today = now.astimezone(ZoneInfo(self.zone)).date()
        rise, setting = _solar_events(self.zone, self.latitude, self.longitude, today)
        events = [(rise, 'day', self.day_level), (setting, 'night', self.night_level)]
        eligible = [event for event in events if event[0] <= now]
        if not eligible:
            yesterday = today - timedelta(days=1)
            rise, setting = _solar_events(self.zone, self.latitude, self.longitude, yesterday)
            eligible = [(rise, 'day', self.day_level), (setting, 'night', self.night_level)]
            eligible = [event for event in eligible if event[0] <= now]
        if not eligible:
            raise ValueError('Could not determine the current sunrise/sunset period; choose fixed times.')
        transition, period, level = max(eligible, key=lambda event: event[0])
        # Do not embed a hash of private location in a network-visible slot.
        # The UI supplies a local revision for edits, including location changes.
        config = f'solar|{self.day_level}|{self.night_level}'
        suffix = hashlib.sha256(config.encode('utf-8')).hexdigest()[:8]
        return period, level, f'{transition:%Y%m%d%H%M}_{period}_{suffix}'

    def at(self, instant):
        period, level, _ = self.target(instant)
        return period, level
