"""Read and write optional local brightness schedule settings."""
from dataclasses import asdict
import json
import os
from pathlib import Path

from .brightness_schedule import FixedBrightnessSchedule, SolarBrightnessSchedule

KEYS = ('mode', 'zone', 'city', 'manual_coordinates', 'day_start', 'night_start',
        'latitude', 'longitude', 'day_level', 'night_level', 'revision')


def make_schedule(data):
    mode = data.get('mode', 'fixed')
    if mode not in ('fixed', 'solar'):
        raise ValueError('Unknown brightness schedule mode.')
    keys = (('zone', 'day_start', 'night_start', 'day_level', 'night_level') if mode == 'fixed'
            else ('zone', 'latitude', 'longitude', 'day_level', 'night_level'))
    cls = FixedBrightnessSchedule if mode == 'fixed' else SolarBrightnessSchedule
    try:
        return cls(**{key: data[key] for key in keys})
    except (TypeError, KeyError) as exc:
        raise ValueError('Incomplete brightness schedule settings.') from exc


def normalize(data):
    if not isinstance(data, dict) or type(data.get('enabled')) is not bool:
        raise ValueError('Invalid brightness schedule settings.')
    if ('city' in data and not isinstance(data['city'], str) or
            'manual_coordinates' in data and type(data['manual_coordinates']) is not bool):
        raise ValueError('Invalid brightness schedule location settings.')
    result = {'enabled': data['enabled'], **{key: data[key] for key in KEYS if key in data}}
    if data['enabled']:
        schedule = make_schedule(data)
        result.update(asdict(schedule))
    return result


def read_schedule(path):
    path = Path(path)
    if not path.exists():
        return None
    if path.stat().st_size > 16384:
        raise ValueError('Brightness settings file is too large.')
    data = json.loads(path.read_text(encoding='utf-8'))
    return normalize(data)


def write_schedule(path, data):
    path = Path(path)
    data = normalize(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    try:
        temp.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
    return data
