"""Render the Diogenes usage animation and matching square sign."""

from math import cos, exp, hypot, sin, sqrt
import os
from pathlib import Path
import sys

from draw_symbols import Image, ImageDraw, draw_tile, tile_base
from PIL import ImageChops, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from deskbuddy.symbols import exhausted_frame_ms

PET = ROOT / "assets" / "pets" / "diogenes"
SOURCE = PET / "skins" / "default.png"
SIZE = (192, 208)
SCALE = 3
HI = tuple(n * SCALE for n in SIZE)
SQ = Image.Resampling.LANCZOS
SIGN_FONT = os.environ.get("DESKBUDDY_SIGN_FONT", "C:/Windows/Fonts/georgiab.ttf")


def point(x, y):
    return round(x * SCALE), round(y * SCALE)


def curve(start, segments):
    """Sample cubic curves drawn in the original 192-by-208 coordinates."""
    output = [point(*start)]
    for handle_a, handle_b, end in segments:
        for step in range(1, 15):
            t = step / 14
            u = 1 - t
            output.append(point(*(u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * d
                                  for a, b, c, d in zip(start, handle_a, handle_b, end))))
        start = end
    return output


def mask(start, segments):
    result = Image.new("L", HI)
    ImageDraw.Draw(result).polygon(curve(start, segments), fill=255)
    return result


def face_mask():
    return mask((110, 72), [
        ((119, 63), (143, 60), (155, 70)),
        ((164, 76), (161, 94), (167, 100)),
        ((171, 105), (177, 111), (171, 122)),
        ((165, 126), (164, 131), (168, 137)),
        ((174, 151), (168, 164), (162, 174)),
        ((157, 184), (152, 184), (144, 190)),
        ((139, 189), (125, 179), (117, 173)),
        ((108, 165), (94, 160), (90, 147)),
        ((85, 139), (91, 132), (88, 126)),
        ((86, 117), (96, 117), (91, 110)),
        ((85, 109), (84, 104), (88, 98)),
        ((85, 92), (91, 87), (96, 86)),
        ((98, 76), (105, 75), (110, 72)),
    ]).filter(ImageFilter.GaussianBlur(1.2))


def retreat(empty, cutout, opening, scale, center, dim):
    frame = empty.copy()
    head = cutout.resize(tuple(round(n * scale) for n in cutout.size), SQ)
    if dim:
        color = Image.new("RGBA", head.size, "#24171c")
        alpha = head.getchannel("A")
        head = Image.blend(head, color, dim)
        head.putalpha(alpha)
    x, y = center
    layer = Image.new("RGBA", HI)
    layer.alpha_composite(head, (round((x - 134 * scale) * SCALE), round((y - 126 * scale) * SCALE)))
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), opening))
    frame.alpha_composite(layer)
    return frame


def sign(hook, angle):
    """Paint the board with a sign-painter's border and a dry-brushed edge."""
    layer = Image.new("RGBA", HI)
    d = ImageDraw.Draw(layer)
    hx, hy = hook
    left, top, right, bottom = hx - 53.5, hy + 30, hx + 53.5, hy + 87
    cords = [point(left + 14, top + 5), point(hx, hy), point(right - 14, top + 5)]
    d.line(cords, fill="#3c2421", width=4 * SCALE, joint="curve")
    d.line(cords, fill="#e2b883", width=2 * SCALE, joint="curve")
    d.rounded_rectangle((*point(left + 2, top + 3), *point(right + 1, bottom + 3)),
                        radius=5 * SCALE, fill="#231922")
    d.rounded_rectangle((*point(left, top), *point(right, bottom)), radius=5 * SCALE,
                        fill="#1e3653", outline="#d8ad73", width=2 * SCALE)
    d.rounded_rectangle((*point(left + 4, top + 4), *point(right - 4, bottom - 4)),
                        radius=3 * SCALE, outline="#7f91a6", width=SCALE)
    for x in (left + 8, right - 8):
        d.ellipse((*point(x - 1.3, top + 4), *point(x + 1.3, top + 6.5)), fill="#f6cb8e")
        d.ellipse((*point(x - 1.05, bottom - 6), *point(x + 1.05, bottom - 3.9)), fill="#b58b5d")
    font = ImageFont.truetype(SIGN_FONT, 20 * SCALE)
    for text, baseline in (("Be back", top + 25.5), ("later", top + 47)):
        d.text(point(hx, baseline + 1), text, font=font, fill="#162538", anchor="ms")
        d.text(point(hx, baseline), text, font=font, fill="#fff0ce", anchor="ms")
    return layer.rotate(angle, Image.Resampling.BICUBIC, center=point(hx, hy))


OUTER = (122, 123, 65.3, 73)
OPENING = (124.2, 123, 57.8, 62.0)
SEAM = (
    (50, 128), (55, 101), (60, 90), (70, 77), (80, 69), (90, 65), (100, 62),
    (112, 62), (122, 62), (132, 65), (142, 69), (152, 73), (162, 81), (172, 88),
    (182, 100), (191, 115), (196, 128), (202, 128),
)


def mix(a, b, t):
    return a + (b - a) * t


def left_edge(y, oval):
    cx, cy, rx, ry = oval
    return cx - rx * sqrt(max(0, 1 - ((y - cy) / ry) ** 2))


def round_base(original, rim=(228, 221, 211)):
    """Preserve the glazed body and Greek key while changing the front profile."""
    ceramic = Image.new("RGBA", HI)
    take = original.load()
    put = ceramic.load()
    mouth = Image.new("L", HI)
    mouth_mask = mouth.load()
    # Stretch only the front of the body across the new seam. The rear and
    # belly stay registered to the original Diogenes artwork.
    ix = 0
    for row in range(HI[1]):
        y = row / SCALE
        if y < 49.5 or y > 201:
            continue
        while ix + 1 < len(SEAM) - 1 and y >= SEAM[ix + 1][0]:
            ix += 1
        y0, x0 = SEAM[ix]
        y1, x1 = SEAM[ix + 1]
        old_edge = mix(x0, x1, max(0, (y - y0) / (y1 - y0)))
        new_edge = left_edge(y, OUTER)
        if y < 52:
            new_edge = mix(old_edge, new_edge, (y - 49.5) / 2.5)
        if y > 194:
            new_edge = mix(new_edge, old_edge, min(1, (y - 194) / 4))
        pivot = 0.36 * min(old_edge, new_edge)
        body_scale = (old_edge - pivot) / (new_edge - pivot)
        for col in range(min(HI[0], round((new_edge + 3.2) * SCALE))):
            x = col / SCALE
            sx = x if x <= pivot else pivot + (x - pivot) * body_scale
            sample = sx * SCALE
            first = int(sample)
            if first + 1 < HI[0]:
                put[col, row] = tuple(round(mix(a, b, sample - first)) for a, b in
                                      zip(take[first, row], take[first + 1, row]))

    cx, cy, rx, ry = OUTER
    ix, iy, irx, iry = OPENING
    for row in range(round((cy - ry) * SCALE), round((cy + ry) * SCALE) + 1):
        y = row / SCALE
        for col in range(round((cx - rx) * SCALE), round((cx + rx) * SCALE) + 1):
            x = col / SCALE
            u, v = (x - cx) / rx, (y - cy) / ry
            r = hypot(u, v)
            if r > 1:
                continue
            du, dv = (x - ix) / irx, (y - iy) / iry
            hole_r = hypot(du, dv)
            if hole_r <= 1:
                mouth_mask[col, row] = 255
                # A softly illuminated inner wall and deep brown shadow
                # keep the round edge legible throughout the retreat.
                edge_light = 0.40 * hole_r ** 4 * (0.35 + 0.65 * max(0, 0.75 * du + 0.50 * dv))
                glaze = 0.18 * exp(-((du - .61) / .59) ** 2 - ((dv - .53) / .65) ** 2)
                tone = edge_light + glaze
                color = (21 + 124 * tone, 15 + 82 * tone, 21 + 60 * tone)
            else:
                rim_depth = (hole_r - 1) / (hole_r - r)
                # The rounded clay bevel catches light on the upper left
                # and drops steeply into the glazed mouth at the inner edge.
                diffuse = 15 * (-0.62 * u - 0.78 * v)
                bevel = (
                    -76 * exp(-rim_depth * 10)
                    + 16 * exp(-((rim_depth - .63) / .23) ** 2)
                    - 30 * exp(-(1 - rim_depth) * 16)
                )
                grain = 2.0 * sin(x * 2.3 + y * 1.6) * cos(y * 0.95)
                grain += 3.0 * sin(y * .72 + 0.47 * x) * sin(y * 1.85 - x * .39)
                warmth = 3 * sin(x * .23 + y * .13)
                tone = diffuse + bevel + grain
                color = (rim[0] + tone, rim[1] + tone - warmth, rim[2] + tone - warmth)
            put[col, row] = tuple(max(0, min(255, round(c))) for c in color) + (255,)
    return ceramic, mouth


def pinch(anchor, releasing=False):
    """Paint a bare hand with a bent index finger, thumb, and folded knuckles."""
    skin = Image.new("RGBA", HI)
    d = ImageDraw.Draw(skin)
    ax, ay = anchor

    def traces(start, turns):
        return curve((start[0] + ax, start[1] + ay), [
            tuple((x + ax, y + ay) for x, y in turn) for turn in turns
        ])

    def shape(start, turns, fill, outline=None):
        points = traces(start, turns)
        d.polygon(points, fill=fill)
        if outline:
            d.line(points + [points[0]], fill=outline, width=2, joint="curve")

    # A short foreshortened forearm tapers into the palm and falls into
    # shadow on the side nearest the interior of the pot.
    shape((-32, 33), [
        ((-29, 25), (-21, 17), (-15, 13)), ((-12, 11), (-12, 8), (-10, 5)),
        ((-8, 3), (-6, 4), (-3, 7)), ((-2, 9), (-2, 11), (-4, 14)),
        ((-11, 18), (-15, 25), (-18, 30)), ((-24, 36), (-30, 36), (-32, 33)),
    ], "#a86b47", "#4d3028")
    shape((-26, 29), [
        ((-24, 22), (-17, 16), (-13, 13)), ((-9, 10), (-8, 8), (-6, 9)),
        ((-4, 10), (-5, 13), (-9, 16)), ((-15, 18), (-18, 24), (-21, 27)),
        ((-23, 30), (-24, 31), (-26, 29)),
    ], "#cd905f")
    lift = -1.8 if releasing else 0
    shape((-13, 13), [
        ((-14, 11), (-14, 8), (-12, 5)), ((-11, 3), (-10, 1), (-8, 0)),
        ((-7, -1), (-6, -1), (-5, -.7)), ((-4, -2), (-3, -3), (-2, -2.4)),
        ((-1, -4.5 + lift), (1.6, -5.4 + lift), (3, -4 + lift)),
        ((4.1, -2.8 + lift), (2.6, -1.7 + lift), (1.6, -1.5 + lift)),
        ((.7, -1 + lift), (.6, 0), (.3, .9)),
        ((1.3, .2), (3.2, -.4), (3.5, 1.1)),
        ((4.1, 2.6), (2.7, 3.9), (1.1, 4.8)),
        ((-.1, 5.6), (-.5, 6.4), (-1.3, 8.3)),
        ((-2.3, 11.3), (-5.2, 13), (-8.4, 13.7)),
        ((-10.3, 14.1), (-11.9, 14), (-13, 13)),
    ], "#dba273", "#57352c")
    d.line(traces((-11.7, 9.3), [
        ((-11, 5.5), (-9.1, 3.2), (-7.8, 2.9)),
        ((-7.1, 2.4), (-6.7, 2.8), (-6.5, 3.3)),
    ]), fill="#f2c69a", width=3)
    d.line(traces((-7.7, 3.9), [((-6.8, 2.1), (-5.8, 1.1), (-5, 1.1))]),
           fill="#91573d", width=2)
    d.line(traces((-5.4, 3.4), [((-4.3, 1.5), (-3.6, .3), (-2.8, .2))]),
           fill="#8a523a", width=2)
    d.line(traces((-5.3, 9.4), [((-4.2, 6.7), (-2.2, 4.8), (-.9, 4.3))]),
           fill="#a3694a", width=2)
    d.line(traces((-.9, -2 + lift), [((0, -3.9 + lift), (1.3, -4.1 + lift), (2.1, -3.4 + lift))]),
           fill="#fbe1ad", width=2)
    d.line(traces((.1, 2.4), [((.8, 1.8), (2.1, 1.5), (2.5, 1.6))]), fill="#f8d2a2", width=2)
    # Shade the end inside the pot so the arm emerges from darkness and
    # the viewer's eye goes directly to the fingers at the cord.
    shade = Image.new("L", HI)
    draw = ImageDraw.Draw(shade)
    for row in range(max(0, int((ay + 11) * SCALE)), min(HI[1], int((ay + 38) * SCALE))):
        darkness = min(222, round(max(0, (row / SCALE - ay - 11) / 22) ** 1.6 * 210))
        draw.line((0, row, HI[0], row), fill=darkness)
    dark = Image.new("RGBA", HI, "#23191e")
    dark.putalpha(skin.getchannel("A"))
    skin = Image.composite(dark, skin, shade)
    fade = Image.new("L", HI, 255)
    draw = ImageDraw.Draw(fade)
    for row in range(int((ay + 21) * SCALE), min(HI[1], int((ay + 38) * SCALE))):
        opacity = round(255 * max(0, 1 - (row / SCALE - ay - 21) / 12))
        draw.line((0, row, HI[0], row), fill=opacity)
    skin.putalpha(ImageChops.multiply(skin.getchannel("A"), fade))
    return skin


def sign_frame(base, hook, angle, hand=None, fastened=False):
    frame = base.copy()
    gesture = pinch(*hand) if hand else None
    if gesture is not None:
        frame.alpha_composite(gesture)
    frame.alpha_composite(sign(hook, angle))
    if fastened:
        x, y = hook
        d = ImageDraw.Draw(frame)
        d.ellipse((*point(x - 2.15, y - 2.0), *point(x + 2.15, y + 2.0)),
                  fill="#e9c082", outline="#60412e", width=2)
        d.point(point(x - .7, y - .9), fill="#fff0c8")
    if gesture is not None and not hand[1]:
        # Only the fingertips overlap the cord. The board stays in front
        # of his palm and forearm while he hoists it into place.
        end = round((hand[0][1] + 7) * SCALE)
        frame.alpha_composite(gesture.crop((0, 0, HI[0], end)))
    return frame


def portrait_frames(base, actor, opening):
    frames = [retreat(base, actor, opening, scale, center, shade)
              for scale, center, shade in [
                  (1.07, (134, 124), 0), (.91, (122, 120), .08), (.73, (107, 119), .21),
                  (.45, (93, 118), .42), (.21, (81, 116), .61),
              ]]
    frames.append(base)
    frames.append(sign_frame(base, (112, 93), 11, ((112, 93), False)))
    frames.append(sign_frame(base, (122, 75), 5, ((122, 75), False)))
    hook = (125, 61.5)
    frames.append(sign_frame(base, hook, 4.5, (hook, False), fastened=True))
    frames.append(sign_frame(base, hook, 0, ((113, 78), True), fastened=True))
    frames.extend(sign_frame(base, hook, angle, fastened=True) for angle in (-7, -8, -4, 2, 4, 2, 0))
    return [frame.resize(SIZE, SQ) for frame in frames]


def character_art():
    with Image.open(SOURCE) as original:
        source = original.convert("RGBA").resize(HI, SQ)
    blue_base, opening = round_base(source)
    actor = source.copy()
    actor.putalpha(face_mask())
    art = {"exhausted": portrait_frames(blue_base, actor, opening)}
    for activity in ("idle", "working"):
        with Image.open(PET / "skins" / f"low_{activity}.png") as strip:
            portrait = strip.crop((0, 0, *SIZE)).convert("RGBA").resize(HI, SQ)
        rim = (99, 134, 170) if activity == "working" else (228, 221, 211)
        base, opening = round_base(portrait, rim)
        art[f"exhausted_{activity}"] = portrait_frames(base, actor, opening)
    motion = portrait_frames(Image.new("RGBA", HI), actor, opening)
    return art, motion


GLYPHS = {
    "A": (2, 5, 7, 5, 5),
    "B": (6, 5, 6, 5, 6),
    "C": (3, 4, 4, 4, 3),
    "E": (7, 4, 6, 4, 7),
    "K": (5, 5, 6, 5, 5),
    "L": (4, 4, 4, 4, 7),
    "R": (6, 5, 6, 5, 5),
    "T": (7, 2, 2, 2, 2),
}


def pixel_text(draw, label, cx, y):
    left = cx - (4 * len(label) - 1) // 2
    for column, letter in enumerate(label):
        for row, bits in enumerate(GLYPHS.get(letter, (0,) * 5)):
            for bit in range(3):
                if bits & (4 >> bit):
                    draw.point((left + 4 * column + bit, y + row), fill="#fff0cf")


def symbol_sign(base, hook, angle):
    layer = Image.new("RGBA", base.size)
    draw = ImageDraw.Draw(layer)
    x, y = hook
    draw.line([(x - 12, y + 10), hook, (x + 12, y + 10)], fill="#d6b27c", width=1)
    draw.rounded_rectangle((x - 19, y + 10, x + 19, y + 29), radius=2,
                           fill="#38282d")
    draw.rounded_rectangle((x - 19, y + 9, x + 18, y + 27), radius=2,
                           fill="#233c60", outline="#d1a773")
    draw.line((x - 15, y + 11, x + 14, y + 11), fill="#718394")
    pixel_text(draw, "BE BACK", x, y + 13)
    pixel_text(draw, "LATER", x, y + 20)
    swung = layer.rotate(angle, Image.Resampling.NEAREST, center=hook)
    frame = base.copy()
    frame.paste(swung, (0, 0), swung)
    ImageDraw.Draw(frame).point(hook, fill="#efcc89")
    return frame


def symbol_frames(activity="idle", *, low_usage=False):
    motif = draw_tile(activity, low_usage=low_usage)
    empty = tile_base(activity)
    draw = ImageDraw.Draw(empty)
    draw.polygon([(11, 7), (40, 7), (44, 11), (44, 40), (40, 44),
                  (11, 44), (7, 40), (7, 11)], fill="#963346" if low_usage else "#755d58")
    draw.polygon([(12, 9), (39, 9), (42, 12), (42, 39), (39, 42),
                  (12, 42), (9, 39), (9, 12)], fill="#241d27")
    frames = [Image.blend(motif, empty, depth) for depth in (0, .21, .42, .63, .84, 1)]
    for hook, angle in (((21, 17), 11), ((23, 12), 7), ((26, 8), 5), ((26, 8), 0)):
        frames.append(symbol_sign(empty, hook, angle))
    frames.extend(symbol_sign(empty, (26, 8), angle) for angle in (-7, -8, -4, 2, 4, 2, 0))
    return frames


def save_strip(frames, path):
    width, height = frames[0].size
    strip = Image.new(frames[0].mode, (width * len(frames), height))
    for index, frame in enumerate(frames):
        strip.paste(frame, (index * width, 0))
    strip.save(path, optimize=True)


if __name__ == "__main__":
    portraits, motion = character_art()
    save_strip(motion, PET / "skins" / "usage_motion.png")
    for name, frames in portraits.items():
        symbols = (symbol_frames() if name == "exhausted"
                   else symbol_frames(name.removeprefix("exhausted_"), low_usage=True))
        if len(frames) != len(symbols) or len(frames) != len(exhausted_frame_ms()) + 1:
            raise ValueError("Closing artwork and frame timing do not match.")
        save_strip(frames, PET / "skins" / f"{name}.png")
        save_strip(symbols, PET / "symbols" / f"{name}.png")
