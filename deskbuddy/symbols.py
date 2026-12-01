"""Load the square Diogenes status sprites for the desktop preview."""
from functools import lru_cache
import json
import tkinter as tk

from .paths import asset_root

ROLES = ('idle', 'working', 'attention', 'done', 'name', 'exhausted')
TILE_SIZE = 52


@lru_cache(maxsize=1)
def exhausted_frame_ms():
    manifest = sprite_path("exhausted").parents[1] / "appearance.json"
    return tuple(json.loads(manifest.read_text(encoding="utf-8"))["exhausted_frame_ms"])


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
        if mood == 'exhausted':
            original = getattr(canvas, '_exhausted_strip', None)
            if original is None:
                original = canvas._exhausted_strip = tk.PhotoImage(master=canvas, file=str(sprite_path(mood)))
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
