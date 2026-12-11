"""Clock settings and the display layers shared by the preview and the prism."""

from dataclasses import asdict, dataclass
from math import cos, pi, sin
import os
from pathlib import Path
import struct
import time

from .paths import asset_root, data_root
from .sprites import ROW_FRAMES, frame_box
from .symbols import TILE_SIZE, motion_path, sprite_path


FONTS = {"bangers": "Bangers", "sans": "Sans serif", "serif": "Serif", "segments": "Seven-segment"}
HANDS = {"cathedral": "Cathedral", "mercedes": "Mercedes", "sword": "Sword"}
LEGENDS = {"cardinal": "12, 3, 6, 9", "even": "12, 2, 4, 6, 8, 10", "dive": "Dive markers", "none": "No legend"}
DATES = {"none": "Off", "3": "3", "4:30": "4:30", "6": "6"}
BG, PRIMARY, SECONDARY = (5, 9, 14), (255, 245, 223), (135, 202, 255)
ACCENT, RIM, MARK = (255, 210, 156), (41, 73, 105), (72, 126, 174)
SIZE = 240
LARGE = (40, 62, 14)  # Digit width, tile height, colon width.
SMALL = (12, 18, 6)
PET = (60, 62)
OFFLINE = (86, 22)
DIAL = (120, 103, 72)
GLYPHS = "0123456789:"


@dataclass(frozen=True)
class ClockOptions:
    face: str = "digital"
    font: str = "bangers"
    hands: str = "mercedes"
    legend: str = "cardinal"
    date: str = "none"
    seconds: bool = False
    placement: str = "idle"
    transparent: bool = False

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid idle clock settings.")
        values = asdict(cls())
        choices = {"face": ("digital", "analog"), "font": FONTS, "hands": HANDS, "legend": LEGENDS,
                   "date": DATES, "placement": ("idle", "main", "overlay")}
        for field, options in choices.items():
            value = data.get(field, values[field])
            if not isinstance(value, str) or value not in options:
                raise ValueError("Invalid idle clock settings.")
            values[field] = value
        for field in ("seconds", "transparent"):
            values[field] = data.get(field, False)
            if type(values[field]) is not bool:
                raise ValueError("Invalid clock setting.")
        return cls(**values)


def image_tools():
    # The source launcher can use the existing local image tools install.
    import sys
    folder = data_root() / ".local" / "image-tools"
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.append(str(folder))
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    return Image, ImageDraw, ImageFont, ImageOps


def point(x, y, length, degrees):
    radians = degrees*pi/180
    return round(x+length*sin(radians)), round(y-length*cos(radians))


def date_position(position):
    x, y, r = DIAL
    angle = {"3": 90, "4:30": 135, "6": 180}[position]
    return point(x, y, r-(37 if position == "4:30" else 25), angle)


def capsule(draw, center, width, height, color):
    x, y = center
    draw.rounded_rectangle((x-width//2, y-height//2, x+width//2, y+height//2), radius=height//2, fill=color)


def clock_font(key, size):
    _, _, fonts, _ = image_tools()
    if key == "bangers":
        return fonts.truetype(str(asset_root() / "assets" / "clock" / "Bangers-Regular.ttf"), size)
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    system = "georgiab.ttf" if key == "serif" else "seguisb.ttf"
    fallback = "DejaVuSerif-Bold.ttf" if key == "serif" else "DejaVuSans-Bold.ttf"
    for path in (windows / system, fallback):
        try:
            return fonts.truetype(str(path), size)
        except OSError:
            pass
    return fonts.load_default(size=size)


def clock_background(options):
    image, draws, _, _ = image_tools()
    surface = image.new("RGB", (SIZE, SIZE), BG)
    draw = draws.Draw(surface)
    lane = 224 if options.face == "analog" else 219
    draw.line((37, lane, 203, lane), fill=RIM)
    for x, sign in ((37, 1), (203, -1)):
        draw.line((x, lane, x, lane-5, x+6*sign, lane-5, x+6*sign, lane-2), fill=RIM)
    if options.face == "digital":
        return surface
    x, y, r = DIAL
    ring = r+4
    draw.ellipse((x-ring, y-ring, x+ring, y+ring), outline=RIM)
    if options.legend != "none":
        for mark in range(60):
            major = mark % 5 == 0
            color = SECONDARY if mark % 15 == 0 else MARK if major else RIM
            draw.line((point(x, y, r-(6 if major else 2), 6*mark), point(x, y, r, 6*mark)),
                      fill=color, width=2 if major else 1)
    labels = {"cardinal": (0, 3, 6, 9), "even": (0, 2, 4, 6, 8, 10), "dive": range(12), "none": ()}
    for hour in labels[options.legend]:
        if str(hour) == options.date:
            continue
        a, b = point(x, y, r-20, hour*30)
        if options.legend != "dive":
            draw.text((a, b), str(hour or 12), font=clock_font("sans", 15), fill=PRIMARY, anchor="mm")
        elif hour == 0:
            draw.polygon(((a-7, b-5), (a+7, b-5), (a, b+7)), fill=PRIMARY)
        elif hour in (3, 9):
            draw.line((a-6, b, a+6, b), fill=PRIMARY, width=4)
        elif hour == 6:
            draw.line((a, b-6, a, b+6), fill=PRIMARY, width=4)
        else:
            draw.ellipse((a-3, b-3, a+3, b+3), fill=PRIMARY)
    if options.date != "none":
        center = date_position(options.date)
        capsule(draw, center, 32, 20, SECONDARY)
        capsule(draw, center, 26, 14, (0, 0, 0))
    return surface


def offline_tile():
    image, draws, _, _ = image_tools()
    tile = image.new("RGB", OFFLINE, BG)
    draw = draws.Draw(tile)
    face = clock_font("sans", 15)
    x = round((OFFLINE[0]-25-face.getlength("Offline"))/2)
    # Draw separate signal segments so the low-resolution slash never touches them.
    for segment in (((0, 9), (2, 7), (3, 7)), ((8, 5), (12, 5), (16, 6), (20, 9)),
                    ((4, 13), (6, 11)), ((13, 10), (15, 11), (17, 13)), ((3, 2), (18, 21))):
        draw.line([(x+a, b) for a, b in segment], fill=ACCENT, width=2)
    draw.ellipse((x+8, 16, x+11, 19), fill=ACCENT)
    draw.text((x+25, 11), "Offline", font=face, fill=ACCENT, anchor="lm")
    return tile


def segment(draw, char, width, height, color):
    if char == ":":
        for y in (height//3, 2*height//3):
            draw.ellipse((width//2-3, y-3, width//2+3, y+3), fill=color)
        return
    x1, x2 = 6, width-7
    y1, y2, y3 = 6, height//2, height-7
    ends = ((x1+3,y1,x2-3,y1), (x2,y1+4,x2,y2-4), (x2,y2+4,x2,y3-4),
            (x1+3,y3,x2-3,y3), (x1,y2+4,x1,y3-4), (x1,y1+4,x1,y2-4), (x1+3,y2,x2-3,y2))
    for key in ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")[int(char)]:
        draw.line(ends[ord(key)-97], fill=color, width=5)


def digits(key, dimensions, color, background):
    image, draws, _, _ = image_tools()
    width, height, colon = dimensions
    size = 72 if height == LARGE[1] else 16
    face = clock_font(key if key != "segments" else "sans", size)
    while max(face.getbbox(c)[2]-face.getbbox(c)[0] for c in GLYPHS[:10]) > width-2:
        size -= 1
        face = clock_font(key if key != "segments" else "sans", size)
    tiles = []
    for char in GLYPHS:
        span = colon if char == ":" else width
        tile = image.new("RGB", (span, height), background)
        draw = draws.Draw(tile)
        if key == "segments" and dimensions == LARGE:
            segment(draw, char, span, height, color)
        else:
            draw.text((span//2, height-5 if dimensions == LARGE else height-4),
                      char, font=face, fill=color, anchor="ms")
        tiles.append(tile)
    return tiles


def pet_tiles(pet_source, analog):
    images, _, _, ops = image_tools()
    base = getattr(pet_source, "base", pet_source)
    sheet = None
    if base is not None:
        with images.open(base.path) as source:
            sheet = source.convert("RGBA")
    else:
        with images.open(sprite_path("idle", "robot")) as rest, images.open(motion_path("robot")) as motion:
            idle_faces = [rest.convert("RGBA")]
            for column in range(2):
                x = column*TILE_SIZE
                idle_faces.append(motion.crop((x, 0, x+TILE_SIZE, TILE_SIZE)).convert("RGBA"))
        for face in idle_faces:
            # Pure black is the area outside the case in the symbol artwork.
            face.putalpha(face.convert("L").point(lambda value: 255 if value else 0))
    tiles = []
    for i in range(ROW_FRAMES[4]):
        tile = images.new("RGBA", PET)
        if sheet is None:
            lift = (0, 5, 10, 5, 0)[i]
            tile.alpha_composite(idle_faces[(0, 2, 2, 2, 1)[i]], ((PET[0]-TILE_SIZE)//2, PET[1]-TILE_SIZE-lift))
        else:
            cell = sheet.crop(frame_box(4, i))
            lift = 0
            if not cell.getbbox():
                cell = sheet.crop(frame_box(0, 0))
                lift = (0, 4, 8, 4, 0)[i]
            cell.thumbnail((51, 54) if analog else PET, images.Resampling.LANCZOS)
            tile.alpha_composite(cell, ((PET[0]-cell.width)//2, PET[1]-cell.height-lift))
        tiles.append(tile)
    return tiles + [ops.mirror(tile) for tile in tiles]


def pet_pose(milliseconds, motion):
    if not motion:
        return 120, 0
    step = (milliseconds//140) % 56
    left = step >= 28
    half = step % 28
    travel = min(6, max(0, half % 14-3))
    position = 9*(6*(half//14)+travel)
    frame = (travel*4+3)//6
    return (174-position, frame+5) if left else (66+position, frame)


def rgb565(image, *, transparent=False):
    pixels = bytearray()
    key = 0xf81f
    flatten_pixels = getattr(image, "get_flattened_data", None)
    source = flatten_pixels() if flatten_pixels is not None else image.getdata()
    for pixel in source:
        r, g, b = pixel[:3]
        if transparent:
            alpha = pixel[3]
            if alpha < 96:
                pixels.extend(struct.pack("<H", key))
                continue
            r, g, b = ((channel*alpha+base*(255-alpha))//255 for channel, base in zip((r, g, b), BG))
        color = ((r & 0xf8)<<8) | ((g & 0xfc)<<3) | (b>>3)
        pixels.extend(struct.pack("<H", color-1 if transparent and color == key else color))
    return bytes(pixels)


class ClockArtwork:
    def __init__(self, options, pet_source):
        self.options = options
        self.analog = options.face == "analog"
        self.background = clock_background(options)
        self.large = digits(options.font, LARGE, PRIMARY, BG)
        self.small = digits("sans" if self.analog else options.font, SMALL,
                            PRIMARY if self.analog else SECONDARY, (0, 0, 0) if self.analog else BG)
        self.offline = offline_tile()
        self.pet = pet_tiles(pet_source, self.analog)

    def overlay_tile(self, now):
        image, _, _, _ = image_tools()
        if self.analog:
            return self.analog_overlay(now)
        tile = image.new("RGBA", (116 if self.options.seconds else 91, 33),
                         (0, 0, 0, 0) if self.options.transparent else BG)
        x = 2
        for i, char in enumerate(now.strftime("%H:%M:%S" if self.options.seconds else "%H:%M")):
            src = self.large[GLYPHS.index(char)]
            step = 2 if i < 5 else 4
            for y in range(src.height//step):
                for dx in range(src.width//step):
                    color = src.getpixel((dx*step, y*step))
                    if color != BG:
                        tile.putpixel((x+dx, y+(1 if i < 5 else 16)), color + (255,))
            x += src.width//step
        return tile

    def analog_overlay(self, now):
        image, draws, _, _ = image_tools()
        tile = image.new("RGBA", (240, 208), (0, 0, 0, 148))
        draw = draws.Draw(tile)
        x, y, _ = DIAL
        opts = self.options
        font = clock_font("sans", 14)
        if opts.legend != "none":
            for i in range(60):
                major = i % 5 == 0
                draw.line((point(x,y,90,i*6), point(x,y,81 if major else 87,i*6)),
                          fill=PRIMARY if major else "#9dabae")
            if opts.legend == "dive":
                draw.polygon(((x-5,y-80),(x+5,y-80),(x,y-73)), fill=PRIMARY)
            else:
                for hour in range(0, 12, 3 if opts.legend == "cardinal" else 2):
                    if str(hour) == opts.date:
                        continue
                    draw.text(point(x,y,72,hour*30), str(hour or 12), font=font, anchor="mm", fill=PRIMARY)
        if opts.date != "none":
            pos = {"3": (178,103), "4:30": (161,144), "6": (120,161)}[opts.date]
            capsule(draw, pos, 32, 20, SECONDARY)
            capsule(draw, pos, 26, 14, "black")
            draw.text(pos, f"{now.day:02}", anchor="mm", fill=PRIMARY, font=font)
        draw_hand(draw,x,y,49,(now.hour+now.minute/60)*30,opts.hands,True)
        draw_hand(draw,x,y,76,now.minute*6,opts.hands,False)
        if opts.seconds:
            draw.line((point(x,y,-10,now.second*6),point(x,y,84,now.second*6)), fill=ACCENT)
        draw.ellipse((x-4,y-4,x+4,y+4), fill=PRIMARY)
        draw.ellipse((x-1,y-1,x+1,y+1), fill=BG)
        return tile

    def payload(self):
        header = b"IC"+bytes((self.analog, self.options.seconds, tuple(HANDS).index(self.options.hands),
                              tuple(DATES).index(self.options.date)))
        layers = [self.background, *self.large, *self.small, self.offline]
        return header+b"".join(rgb565(layer) for layer in layers)+b"".join(rgb565(layer, transparent=True) for layer in self.pet)

    def preview(self, now, *, offline=False, motion=True, milliseconds=None):
        _, draws, _, _ = image_tools()
        screen = self.background.copy()
        opts = self.options

        def glyphs(value, tiles, x, y):
            for char in value:
                tile = tiles[GLYPHS.index(char)]
                screen.paste(tile, (x, y))
                x += tile.width

        if self.analog:
            if opts.date != "none":
                x, y = date_position(opts.date)
                # Only paste the ink so no square corners cover the blue capsule rim.
                for i, char in enumerate(f"{now.day:02}"):
                    tile = self.small[int(char)].crop((0, 2, SMALL[0], 16))
                    screen.paste(tile, (x-SMALL[0]+i*SMALL[0], y-7), tile.convert("L"))
            draw = draws.Draw(screen)
            x, y, r = DIAL
            draw_hand(draw, x, y, r*0.52, (now.hour+now.minute/60)*30, opts.hands, True)
            draw_hand(draw, x, y, r*0.85, now.minute*6, opts.hands, False)
            if opts.seconds:
                draw.line((point(x, y, -12, now.second*6), point(x, y, r-5, now.second*6)), fill=ACCENT)
            draw.ellipse((x-4, y-4, x+4, y+4), fill=PRIMARY)
            draw.ellipse((x-2, y-2, x+2, y+2), fill=BG)
        else:
            x = (SIZE-(4*LARGE[0]+LARGE[2]+(2*SMALL[0]+SMALL[2]+6 if opts.seconds else 0)))//2
            glyphs(f"{now.hour:02}:{now.minute:02}", self.large, x, 62)
            if opts.seconds:
                glyphs(f":{now.second:02}", self.small, x+4*LARGE[0]+LARGE[2]+6, 105)
        if offline:
            screen.paste(self.offline, ((SIZE-OFFLINE[0])//2, 6))
        tick = int(time.monotonic()*1000) if milliseconds is None else milliseconds
        x, frame = pet_pose(tick, motion)
        tile = self.pet[frame]
        screen.paste(tile, (x-PET[0]//2, (222 if self.analog else 217)-PET[1]), tile)
        return screen


def draw_hand(draw, cx, cy, length, angle, style, hour):
    ry = angle*pi/180

    def polygon(points, color):
        draw.polygon([(round(cx+x*cos(ry)+y*sin(ry)), round(cy+x*sin(ry)-y*cos(ry))) for x, y in points], fill=color)

    color = PRIMARY if hour else SECONDARY
    if style == "mercedes":
        polygon(((-3,-5),(-3,length-7),(0,length),(3,length-7),(3,-5)), color)
        if hour:
            x, y = point(cx, cy, length*0.68, angle)
            draw.ellipse((x-9,y-9,x+9,y+9), fill=color)
            draw.ellipse((x-6,y-6,x+6,y+6), fill=BG)
            for step in (0, 120, 240):
                draw.line(((x,y), point(x,y,7,angle+step)), fill=color, width=2)
        return
    width = 8 if hour else 6
    start, shoulder = (0.43, 0.71) if style == "cathedral" else (0.32, 0.80)
    polygon(((-3,-5),(-3,length*0.18),(-width,length*start),(-width,length*shoulder),
             (0,length),(width,length*shoulder),(width,length*start),(3,length*0.18),(3,-5)), color)
    inner = BG if style == "cathedral" else MARK
    iw = 2.5 if style == "cathedral" else 3.5
    polygon(((0,length*0.86),(-iw,length*0.66),(0,length*0.49),(iw,length*0.66)), inner)
