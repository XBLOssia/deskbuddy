"""Load the square Diogenes status sprites for the desktop preview."""
import tkinter as tk

from .paths import asset_root

ROLES = ('idle', 'working', 'attention', 'done', 'name')
TILE_SIZE = 52


def sprite_path(role):
    if role not in ROLES:
        raise ValueError('Unknown symbol role')
    return asset_root() / 'assets' / 'pets' / 'diogenes' / 'symbols' / f'{role}.png'


def draw_symbol(canvas, mood, size=240):
    """Scale by whole pixels to keep the sprite edges sharp."""
    zoom = max(1, round(size / 60))
    cache = getattr(canvas, '_symbol_images', None)
    if cache is None:
        cache = canvas._symbol_images = {}
    if (mood, zoom) not in cache:
        original = tk.PhotoImage(master=canvas, file=str(sprite_path(mood)))
        cache[mood, zoom] = original.zoom(zoom)
    width = TILE_SIZE * zoom
    canvas.create_rectangle(0, 0, size, width, fill='black', outline='')
    canvas.create_image((size - width) // 2, 0, anchor='nw', image=cache[mood, zoom])
