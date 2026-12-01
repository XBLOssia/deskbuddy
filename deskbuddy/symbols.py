"""Load the square Diogenes status sprites for the desktop preview."""
from functools import lru_cache
import json
import tkinter as tk

from .paths import asset_root

EXHAUSTED_ART = ('exhausted', 'exhausted_idle', 'exhausted_working')
ROLES = ('idle', 'working', 'attention', 'done', 'name', 'low_idle', 'low_working') + EXHAUSTED_ART
TILE_SIZE = 52


@lru_cache(maxsize=1)
def exhausted_frame_ms():
    manifest = sprite_path("exhausted").parents[1] / "appearance.json"
    return tuple(json.loads(manifest.read_text(encoding="utf-8"))["exhausted_frame_ms"])


def recovery_frame_ms(closing):
    return (300, *reversed(closing[1:])) if closing else ()


def sprite_path(role):
    if role not in ROLES:
        raise ValueError('Unknown symbol role')
    return asset_root() / 'assets' / 'pets' / 'diogenes' / 'symbols' / f'{role}.png'


def draw_symbol(canvas, mood, size=240, frame=0):
    """Scale by whole pixels to keep the sprite edges sharp."""
    zoom = max(1, round(size / 60))
    cache = getattr(canvas, '_symbol_images', None)
    if cache is None:
        cache = canvas._symbol_images = {}
    key = (mood, zoom, frame)
    if key not in cache:
        if mood in EXHAUSTED_ART:
            strips = getattr(canvas, '_usage_strips', None)
            if strips is None:
                strips = canvas._usage_strips = {}
            original = strips.get(mood)
            if original is None:
                original = strips[mood] = tk.PhotoImage(master=canvas, file=str(sprite_path(mood)))
            cell = tk.PhotoImage(master=canvas, width=TILE_SIZE, height=TILE_SIZE)
            x = frame * TILE_SIZE
            cell.tk.call(str(cell), 'copy', str(original), '-from', x, 0, x + TILE_SIZE, TILE_SIZE)
            original = cell
        else:
            original = tk.PhotoImage(master=canvas, file=str(sprite_path(mood)))
        cache[key] = original.zoom(zoom)
    width = TILE_SIZE * zoom
    canvas.create_rectangle(0, 0, size, width, fill='black', outline='')
    canvas.create_image((size - width) // 2, 0, anchor='nw', image=cache[key])
