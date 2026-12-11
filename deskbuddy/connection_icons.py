"""Share the stock connection glyphs between the windows and firmware build."""

from math import cos, radians, sin


INK = "#e3f1f5"
SLASH = "#ffad68"


def signal_arc(radius):
    return tuple((50 + radius * cos(radians(angle)), 77 + radius * sin(radians(angle)))
                 for angle in range(-140, -39, 4))


def icon_strokes(icon, background):
    if icon == "network":
        paths = tuple(signal_arc(radius) for radius in (52, 36, 20)) + (((50, 77), (50, 78)),)
    else:
        paths = (((25, 24), (75, 24), (82, 31), (82, 62), (75, 69), (48, 69),
                  (28, 82), (28, 69), (25, 69), (18, 62), (18, 31), (25, 24)),
                 ((33, 41), (67, 41)), ((33, 53), (56, 53)))
    yield from ((points, 6, INK) for points in paths)
    slash = ((19, 15), (81, 85))
    yield slash, 15, background
    yield slash, 7, SLASH


def draw_connection_icon(canvas, icon, size, *, offset_x=0):
    scale = size * .008
    origin = size * .10
    for points, width, color in icon_strokes(icon, canvas.cget("bg")):
        coordinates = tuple(v for x, y in points for v in (offset_x + origin + x * scale, origin + y * scale))
        canvas.create_line(*coordinates, width=width * scale, fill=color,
                           capstyle="round", joinstyle="round", tags="connection_icon")
