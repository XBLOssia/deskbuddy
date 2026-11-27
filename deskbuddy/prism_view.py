"""Local display-view preference for the prism preview."""
import json
import os
from pathlib import Path

MODES = ('character', 'symbol')


def read_view(path):
    path = Path(path)
    if not path.exists():
        return None
    if path.stat().st_size > 4096:
        raise ValueError('Prism view settings are too large.')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('mode') not in MODES:
        raise ValueError('Invalid prism view settings.')
    return data['mode']


def write_view(path, mode):
    if mode not in MODES:
        raise ValueError('Invalid prism view setting.')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    try:
        temp.write_text(json.dumps({'mode': mode}) + '\n', encoding='utf-8')
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
