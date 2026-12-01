"""Redraw the Diogenes pot motifs on a 52×52 pixel grid."""
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / '.local' / 'image-tools'))
from PIL import Image, ImageDraw

PALETTES = {
    'idle': ('#b6a98c', '#eee4c8', '#fff4d7'),
    'working': ('#8ca5bd', '#233f66', '#365d8b'),
    'attention': ('#b87836', '#f4c36c', '#ffdb91'),
    'done': ('#71945f', '#d0e3b5', '#e6f2cf'),
    'name': ('#9271aa', '#d2b3e3', '#ebcef3'),
}

WORKING_PATH = [(29, 15), (19, 15), (19, 21), (40, 21), (40, 10),
                (11, 10), (11, 26), (40, 26), (40, 41), (11, 41),
                (11, 31), (32, 31), (32, 36), (22, 36)]


def tile_base(role):
    rim, field, light = PALETTES[role]
    image = Image.new('RGB', (52, 52), '#000000')
    draw = ImageDraw.Draw(image)
    draw.polygon([(8, 2), (43, 2), (49, 8), (49, 43), (43, 49), (8, 49), (2, 43), (2, 8)], fill=rim)
    draw.polygon([(8, 3), (43, 3), (48, 8), (48, 42), (42, 47), (9, 47), (3, 41), (3, 8)], fill=light)
    draw.polygon([(9, 5), (42, 5), (46, 9), (46, 42), (42, 46), (9, 46), (5, 42), (5, 9)], fill=field)
    return image


def project(x, y):
    x, y = x - 25, y - 25
    return 25 + .91*x + .16*y + .003*x*y, 24 - .23*x + .88*y


def tilted_stroke(draw, path, radius, offset, color):
    dx, dy = offset
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        left, right = min(x0, x1) - radius, max(x0, x1) + radius
        top, bottom = min(y0, y1) - radius, max(y0, y1) + radius
        quad = [project(left, top), project(right, top), project(right, bottom), project(left, bottom)]
        draw.polygon([(round(x + dx), round(y + dy)) for x, y in quad], fill=color)


def tilted_polygon(draw, points, color, offset=(0, 0)):
    dx, dy = offset
    draw.polygon([(round(x + dx), round(y + dy)) for x, y in
                  (project(*point) for point in points)], fill=color)


def relief(draw, path, width, face, edge, shadow):
    tilted_stroke(draw, path, width, (1.4, 2.1), shadow)
    tilted_stroke(draw, path, width, (.65, 1.0), edge)
    tilted_stroke(draw, path, width, (0, 0), face)


def draw_tile(role, *, low_usage=False):
    image = tile_base(role)
    draw = ImageDraw.Draw(image)

    if role == 'idle':
        shade, face, light, glint = (('#5a1725', '#ae2639', '#d84650', '#f38280') if low_usage else
                                     ('#1a2b51', '#19386b', '#3565ad', '#719bd2'))
        path = [(10, 40), (10, 10), (40, 10), (40, 40), (19, 40),
                (19, 19), (32, 19), (32, 31), (26, 31), (26, 26)]
        tilted_stroke(draw, path, 1.8, (2, 3), '#cbba92')
        tilted_stroke(draw, path, 1.8, (1, 2), shade)
        tilted_stroke(draw, path, 1.8, (0, 0), face)
        tilted_stroke(draw, path, 1.15, (-.35, -.45), light)
        for highlight in [((12, 9), (33, 9)), ((21, 18), (30, 18)), ((39, 12), (39, 22))]:
            draw.line([tuple(round(p) for p in project(x, y)) for x, y in highlight], fill=glint)
    elif role == 'working':
        shade, edge, face, glint = (('#451827', '#a72f47', '#ff6e66', '#ffaca0') if low_usage else
                                    ('#102847', '#9b8864', '#eedcaa', '#fff3d0'))
        # The shallower relief keeps the gap between the connected bands open.
        tilted_stroke(draw, WORKING_PATH, 1.15, (1.0, 1.8), shade)
        tilted_stroke(draw, WORKING_PATH, 1.15, (0, .6), edge)
        tilted_stroke(draw, WORKING_PATH, 1.02, (0, 0), face)
        highlights = [((13, 9.5), (36, 9.5)), ((13, 25.5), (37, 25.5)),
                      ((13, 30.5), (29, 30.5)), ((23, 14.5), (29, 14.5))]
        for segment in highlights:
            draw.line([tuple(round(p) for p in project(x, y)) for x, y in segment], fill=glint)
    elif role == 'attention':
        face, edge, shadow = '#343875', '#24244d', '#b67b3e'
        key = [(9, 39), (9, 12), (29, 12), (29, 38), (16, 38),
               (16, 20), (22, 20), (22, 29)]
        relief(draw, key, 1.55, face, edge, shadow)
        for y in (17, 33):
            outside = [(39, y - 5), (44, y), (39, y + 5), (34, y)]
            inside = [(39, y - 2), (41, y), (39, y + 2), (37, y)]
            tilted_polygon(draw, outside, shadow, (1.4, 2.1))
            tilted_polygon(draw, outside, edge, (.6, 1.0))
            tilted_polygon(draw, outside, face)
            tilted_polygon(draw, inside, '#ffdc94')
    elif role == 'done':
        # A single diagonal laurel branch follows the painted pot band.
        stem = [(12, 42), (17, 38), (21, 33), (26, 27), (30, 21), (33, 14), (36, 10)]
        leaves = [
            [(32, 17), (30, 11), (37, 7), (43, 7), (39, 13)],
            [(29, 23), (24, 19), (22, 11), (29, 14), (31, 19)],
            [(26, 28), (32, 22), (43, 18), (40, 24), (34, 28)],
            [(22, 33), (15, 29), (12, 20), (20, 24), (24, 28)],
            [(19, 36), (27, 33), (39, 31), (34, 37), (27, 39)],
            [(16, 39), (10, 35), (8, 28), (14, 31), (18, 36)],
            [(13, 42), (20, 40), (30, 40), (25, 44), (17, 44)],
        ]
        for leaf in leaves:
            tilted_polygon(draw, leaf, '#93ae78', (1.1, 1.7))
            tilted_polygon(draw, leaf, '#20462e', (.4, .8))
        for i, leaf in enumerate(leaves):
            tilted_polygon(draw, leaf, '#347249' if i % 2 else '#488556')
        draw.line([tuple(round(p) for p in project(x, y)) for x, y in stem], fill='#1a482c', width=3)
    elif role == 'name':
        face, edge, shadow = '#68368b', '#482164', '#a37ab8'
        for y in (6, 33):
            chevron = [(9, y), (25, y + 6), (41, y), (41, y + 4),
                       (25, y + 10), (9, y + 4)]
            tilted_polygon(draw, chevron, shadow, (1.4, 2.1))
            tilted_polygon(draw, chevron, edge, (.65, 1.0))
            tilted_polygon(draw, chevron, face)
        key = [(12, 29), (12, 19), (38, 19), (38, 29),
               (20, 29), (20, 24), (31, 24)]
        relief(draw, key, 1.45, face, edge, shadow)
    return image


if __name__ == '__main__':
    output = root / 'assets' / 'pets' / 'diogenes' / 'symbols'
    output.mkdir(parents=True, exist_ok=True)
    for role in PALETTES:
        draw_tile(role).save(output / f'{role}.png', optimize=True)
