"""Load the square status sprites for a bundled pet."""
from functools import lru_cache
import json
import tkinter as tk

from .paths import asset_root
from .sprites import STATUS_LOOPS, fit_factor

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


def sprite_path(role, pack="diogenes"):
    if role not in ROLES or pack not in ("robot", "diogenes"):
        raise ValueError('Unknown symbol role or pack')
    return asset_root() / 'assets' / 'pets' / pack / 'symbols' / f'{role}.png'


def motion_path(pack="diogenes"):
    return sprite_path('idle', pack).with_name('status-motion.png')


def draw_symbol(canvas, mood, size=240, frame=0, *, pack="diogenes"):
    """Scale by whole pixels to keep the sprite edges sharp."""
    zoom = 4 * fit_factor(size * 208 / 240)
    if getattr(canvas, '_symbol_pack', None) != pack:
        canvas._symbol_pack = pack
        canvas._symbol_images = {}
        canvas._symbol_strips = {}
    cache = canvas._symbol_images
    key = (mood, zoom, frame)
    if key not in cache:
        if mood in EXHAUSTED_ART or frame:
            strips = canvas._symbol_strips
            if mood in EXHAUSTED_ART:
                path, column, row = sprite_path(mood, pack), frame, 0
            else:
                path, column, row = motion_path(pack), frame - 1, SYMBOL_LOOP_ROLES.index(mood)
            original = strips.get(path)
            if original is None:
                original = strips[path] = tk.PhotoImage(master=canvas, file=str(path))
            cell = tk.PhotoImage(master=canvas, width=TILE_SIZE, height=TILE_SIZE)
            x, y = column * TILE_SIZE, row * TILE_SIZE
            cell.tk.call(str(cell), 'copy', str(original), '-from', x, y, x + TILE_SIZE, y + TILE_SIZE)
            original = cell
        else:
            original = tk.PhotoImage(master=canvas, file=str(sprite_path(mood, pack)))
        cache[key] = original.zoom(zoom.numerator)
        if zoom.denominator != 1:
            cache[key] = cache[key].subsample(zoom.denominator)
    width = cache[key].width()
    canvas.create_rectangle(0, 0, size, width, fill='black', outline='')
    canvas.create_image((size - width) // 2, 0, anchor='nw', image=cache[key])
