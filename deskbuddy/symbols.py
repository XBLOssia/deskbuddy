"""Load the square Diogenes status sprites for the desktop preview."""
from functools import lru_cache
import json
import tkinter as tk

from .paths import asset_root
from .sprites import STATUS_LOOPS

EXHAUSTED_ART = ('exhausted', 'exhausted_idle', 'exhausted_working')
SYMBOL_LOOP_ROLES = (*STATUS_LOOPS, 'low_idle', 'low_working')
ROLES = SYMBOL_LOOP_ROLES + EXHAUSTED_ART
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


def motion_path():
    return sprite_path('idle').with_name('status-motion.png')


def draw_symbol(canvas, mood, size=240, frame=0):
    """Scale by whole pixels to keep the sprite edges sharp."""
    zoom = max(1, round(size / 60))
    cache = getattr(canvas, '_symbol_images', None)
    if cache is None:
        cache = canvas._symbol_images = {}
    key = (mood, zoom, frame)
    if key not in cache:
        if mood in EXHAUSTED_ART or frame:
            strips = getattr(canvas, '_symbol_strips', None)
            if strips is None:
                strips = canvas._symbol_strips = {}
            if mood in EXHAUSTED_ART:
                path, column, row = sprite_path(mood), frame, 0
            else:
                path, column, row = motion_path(), frame - 1, SYMBOL_LOOP_ROLES.index(mood)
            original = strips.get(path)
            if original is None:
                original = strips[path] = tk.PhotoImage(master=canvas, file=str(path))
            cell = tk.PhotoImage(master=canvas, width=TILE_SIZE, height=TILE_SIZE)
            x, y = column * TILE_SIZE, row * TILE_SIZE
            cell.tk.call(str(cell), 'copy', str(original), '-from', x, y, x + TILE_SIZE, y + TILE_SIZE)
            original = cell
        else:
            original = tk.PhotoImage(master=canvas, file=str(sprite_path(mood)))
        cache[key] = original.zoom(zoom)
    width = TILE_SIZE * zoom
    canvas.create_rectangle(0, 0, size, width, fill='black', outline='')
    canvas.create_image((size - width) // 2, 0, anchor='nw', image=cache[key])
