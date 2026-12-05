"""Redraw the Diogenes pot motifs on a 52×52 pixel grid."""
from math import cos, radians, sin
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / '.local' / 'image-tools'))
sys.path.insert(0, str(root))
from PIL import Image, ImageDraw
from deskbuddy.sprites import SYMBOL_MOTION_FRAMES
from deskbuddy.symbols import SYMBOL_LOOP_ROLES, TILE_SIZE, motion_path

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
FIELD = [(9, 5), (42, 5), (46, 9), (46, 42), (42, 46), (9, 46), (5, 42), (5, 9)]
# Angle, width, height, and offset for the two moving poses. Each motif
# compresses into the first lean and rebounds in the opposite direction.
POSES = {
    'idle': ((-9, 1.04, .85, -.8, 1.7), (9, .92, 1.07, .8, -1.2)),
    'working': ((-13, 1.09, .81, -.8, 1.8), (12, .93, 1.07, 1, -1.6)),
    'attention': ((-11, 1.04, .82, -1, 1.7), (11, .94, 1.06, .8, -1.3)),
    'done': ((-12, 1.02, .82, -1, 1.7), (12, .96, 1.05, .7, -1.3)),
    'name': ((-10, 1.04, .81, -.9, 1.8), (10, .93, 1.04, .9, -1.3)),
}


def tile_base(role):
    rim, field, light = PALETTES[role]
    image = Image.new('RGB', (52, 52), '#000000')
    draw = ImageDraw.Draw(image)
    draw.polygon([(8, 2), (43, 2), (49, 8), (49, 43), (43, 49), (8, 49), (2, 43), (2, 8)], fill=rim)
    draw.polygon([(8, 3), (43, 3), (48, 8), (48, 42), (42, 47), (9, 47), (3, 41), (3, 8)], fill=light)
    draw.polygon(FIELD, fill=field)
    return image


def project(x, y):
    x, y = x - 25, y - 25
    return 25 + .91*x + .16*y + .003*x*y, 24 - .23*x + .88*y


class Motif:
    def __init__(self, image, pose):
        self.draw = ImageDraw.Draw(image)
        self.pose = None
        if pose:
            angle, width, height, dx, dy = pose
            self.pose = cos(radians(angle)), sin(radians(angle)), width, height, dx, dy

    def points(self, points, offset=(0, 0)):
        dx, dy = offset
        for point in points:
            x, y = project(*point)
            x, y = x + dx, y + dy
            if self.pose:
                c, s, width, height, move_x, move_y = self.pose
                x, y = (x - 25) * width, (y - 25) * height
                x, y = 25 + x*c - y*s + move_x, 25 + x*s + y*c + move_y
            yield round(x), round(y)

    def polygon(self, points, color, offset=(0, 0)):
        self.draw.polygon(list(self.points(points, offset)), fill=color)

    def line(self, points, color, width=1):
        self.draw.line(list(self.points(points)), fill=color, width=width)

    def stroke(self, path, radius, offset, color):
        for (x0, y0), (x1, y1) in zip(path, path[1:]):
            left, right = min(x0, x1) - radius, max(x0, x1) + radius
            top, bottom = min(y0, y1) - radius, max(y0, y1) + radius
            self.polygon([(left, top), (right, top), (right, bottom), (left, bottom)], color, offset)

    def relief(self, path, width, face, edge, shadow):
        self.stroke(path, width, (1.4, 2.1), shadow)
        self.stroke(path, width, (.65, 1.0), edge)
        self.stroke(path, width, (0, 0), face)


def draw_tile(role, *, low_usage=False, frame=0):
    image = draw_tile(role, low_usage=low_usage) if frame else tile_base(role)
    glyph = Image.new('RGB', image.size, PALETTES[role][1]) if frame else image
    motif = Motif(glyph, POSES[role][frame - 1] if frame else None)

    if role == 'idle':
        shade, face, light, glint = (('#5a1725', '#ae2639', '#d84650', '#f38280') if low_usage else
                                     ('#1a2b51', '#19386b', '#3565ad', '#719bd2'))
        path = [(10, 40), (10, 10), (40, 10), (40, 40), (19, 40),
                (19, 19), (32, 19), (32, 31), (26, 31), (26, 26)]
        motif.stroke(path, 1.8, (2, 3), '#cbba92')
        motif.stroke(path, 1.8, (1, 2), shade)
        motif.stroke(path, 1.8, (0, 0), face)
        motif.stroke(path, 1.15, (-.35, -.45), light)
        for highlight in [((12, 9), (33, 9)), ((21, 18), (30, 18)), ((39, 12), (39, 22))]:
            motif.line(highlight, glint)
    elif role == 'working':
        shade, edge, face, glint = (('#451827', '#a72f47', '#ff6e66', '#ffaca0') if low_usage else
                                    ('#102847', '#9b8864', '#eedcaa', '#fff3d0'))
        # The shallower relief keeps the gap between the connected bands open.
        motif.stroke(WORKING_PATH, 1.15, (1.0, 1.8), shade)
        motif.stroke(WORKING_PATH, 1.15, (0, .6), edge)
        motif.stroke(WORKING_PATH, 1.02, (0, 0), face)
        highlights = [((13, 9.5), (36, 9.5)), ((13, 25.5), (37, 25.5)),
                      ((13, 30.5), (29, 30.5)), ((23, 14.5), (29, 14.5))]
        for segment in highlights:
            motif.line(segment, glint)
    elif role == 'attention':
        face, edge, shadow = '#343875', '#24244d', '#b67b3e'
        key = [(9, 39), (9, 12), (29, 12), (29, 38), (16, 38),
               (16, 20), (22, 20), (22, 29)]
        motif.relief(key, 1.55, face, edge, shadow)
        for y in (17, 33):
            outside = [(39, y - 5), (44, y), (39, y + 5), (34, y)]
            inside = [(39, y - 2), (41, y), (39, y + 2), (37, y)]
            motif.polygon(outside, shadow, (1.4, 2.1))
            motif.polygon(outside, edge, (.6, 1.0))
            motif.polygon(outside, face)
            motif.polygon(inside, '#ffdc94')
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
            motif.polygon(leaf, '#93ae78', (1.1, 1.7))
            motif.polygon(leaf, '#20462e', (.4, .8))
        for i, leaf in enumerate(leaves):
            motif.polygon(leaf, '#347249' if i % 2 else '#488556')
        motif.line(stem, '#1a482c', width=3)
    elif role == 'name':
        face, edge, shadow = '#68368b', '#482164', '#a37ab8'
        for y in (6, 33):
            chevron = [(9, y), (25, y + 6), (41, y), (41, y + 4),
                       (25, y + 10), (9, y + 4)]
            motif.polygon(chevron, shadow, (1.4, 2.1))
            motif.polygon(chevron, edge, (.65, 1.0))
            motif.polygon(chevron, face)
        key = [(12, 29), (12, 19), (38, 19), (38, 29),
               (20, 29), (20, 24), (31, 24)]
        motif.relief(key, 1.45, face, edge, shadow)
    if frame:
        mask = Image.new('1', image.size)
        ImageDraw.Draw(mask).polygon(FIELD, fill=1)
        image.paste(glyph, mask=mask)
    return image


if __name__ == '__main__':
    output = root / 'assets' / 'pets' / 'diogenes' / 'symbols'
    output.mkdir(parents=True, exist_ok=True)
    for role in PALETTES:
        draw_tile(role).save(output / f'{role}.png', optimize=True)
    sheet = Image.new('RGB', (TILE_SIZE * SYMBOL_MOTION_FRAMES, TILE_SIZE * len(SYMBOL_LOOP_ROLES)))
    for row, role in enumerate(SYMBOL_LOOP_ROLES):
        for pose in range(1, SYMBOL_MOTION_FRAMES + 1):
            tile = draw_tile(role.removeprefix('low_'), low_usage=role.startswith('low_'), frame=pose)
            sheet.paste(tile, ((pose - 1) * TILE_SIZE, row * TILE_SIZE))
    sheet.save(motion_path(), optimize=True)
