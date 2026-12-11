"""Build the original robot's 52-pixel instrument-panel symbols."""
from math import cos, pi, sin
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root), str(root / ".local/image-tools")]
from PIL import Image, ImageDraw
from deskbuddy.symbols import EXHAUSTED_ART, SYMBOL_LOOP_ROLES, TILE_SIZE, exhausted_frame_ms

INK = "#101d26"
MINT = "#9fe6c7"
COLORS = dict(idle=MINT, working="#abceff", attention="#ffd097", name="#eebce3", done="#a1edaa")
FIELDS = dict(attention="#7b451b", name="#742b61", done="#235d3d")
SCREEN = (7, 13, 44, 40)


def panel():
    image = Image.new("RGB", (TILE_SIZE, TILE_SIZE))
    d = ImageDraw.Draw(image)
    outline = [(7, 8), (20, 8), (20, 5), (30, 5), (30, 8), (43, 8),
               (49, 14), (49, 40), (43, 46), (8, 46), (2, 40), (2, 14)]
    d.polygon(outline, fill="#607e88")
    d.line(outline[:7], fill="#c4dadd", width=2)
    d.rectangle((22, 3, 28, 5), fill=MINT)
    d.rectangle((25, 1, 26, 3), fill=MINT)
    d.rounded_rectangle((6, 12, 45, 41), radius=5, fill=INK, outline="#324951")
    for x in (8, 40):
        d.line((x, 44, x+3, 44), fill="#d4d9bd")
    return image


def eyes(draw, pose, color, *, tired=False, closing=0):
    # The sockets stay put while the gaze travels. Lower lids fold into
    # two shallow curves that remain readable in the held sleeping pose.
    glance = (0, -3, 3)[pose]
    for x in (17, 34):
        if tired and closing < 7:
            # Occlude the full eye and pupil together. The continuous, level
            # upper lid dips one pixel in the middle as it grows heavier.
            draw.rounded_rectangle((x-6, 19, x+6, 32), radius=4, fill=color)
            draw.rounded_rectangle((x+glance-2, 21, x+glance+2, 30), radius=2, fill=INK)
            edge = 25 + closing
            draw.rounded_rectangle((x-6, 19, x+6, edge), radius=3, fill="#783f47")
            draw.line(((x-6, edge-1), (x-3, edge), (x+3, edge), (x+6, edge-1)),
                      fill="#ac5757", width=1)
            continue
        top = (23 if tired else 19) + closing
        if top < 30:
            draw.rounded_rectangle((x-6, top, x+6, 32), radius=min(4, (32-top)//2), fill=color)
            draw.rounded_rectangle((x+glance-2, top+1, x+glance+2, 31), radius=1, fill=INK)
        else:
            draw.line(((x-5, 29), (x-3, 31), (x+2, 31), (x+5, 28)), fill=color, width=2)


def gear(d, y, pose, color, scale=1):
    points = []
    for tooth in range(8):
        for step, radius in ((-.5, 9), (-.26, 13), (.26, 13), (.5, 9)):
            a = (tooth+step+pose/3)*pi/4
            points.append((round(26+scale*radius*cos(a)), round(y+scale*radius*sin(a))))
    d.polygon(points, fill=color)
    for radius, fill in ((5, INK), (2, color)):
        r = round(radius*scale)
        d.ellipse((26-r, y-r, 26+r, y+r), fill=fill)


def symbol(role, pose=0, closing=0):
    low = role.startswith("low_")
    role = role.removeprefix("low_")
    field = Image.new("RGB", (TILE_SIZE, TILE_SIZE), FIELDS.get(role, INK))
    d = ImageDraw.Draw(field)
    color = "#ff736b" if low else COLORS[role]
    y = (26, 25, 27)[pose]
    if role == "working" and closing < 5:
        gear(d, y, pose+closing, color, 1-closing/5)
    elif role in ("idle", "working"):
        lid = max(0, closing-4) if role == "working" else closing
        eyes(d, pose, "#beb9f2" if closing >= 10 else color, tired=low, closing=lid)
        if closing >= 12:
            # A rising sleep mark adds a silhouette cue even on a dim screen.
            top = 22 - (closing-12)
            d.line(((32, top), (38, top), (32, top+5), (38, top+5)), fill="#beb9f2", width=2)
    elif role == "attention":
        d.polygon(((26, y-10), (40, y+10), (12, y+10)), fill=color)
        d.rectangle((25, y-5, 27, y+2), fill=INK)
        d.rectangle((25, y+5, 27, y+7), fill=INK)
    elif role == "name":
        for rad in (7, 13+pose):
            box = (26-rad, y-rad, 26+rad, y+rad)
            d.arc(box, -55, 55, fill=color, width=3)
            d.arc(box, 125, 235, fill=color, width=3)
        d.ellipse((23, y-4, 29, y+2), fill=color)
        d.polygon(((26, y+1), (21, y+11), (31, y+11)), fill=color)
    elif role == "done":
        d.line(((14, y), (23, y+8), (38, y-9)), fill=color, width=5, joint="curve")
    image = panel()
    aperture = Image.new("L", image.size)
    ImageDraw.Draw(aperture).rounded_rectangle(SCREEN, radius=4, fill=255)
    image.paste(field, mask=aperture)
    return image


def build():
    folder = root / "assets/pets/robot/symbols"
    folder.mkdir(parents=True, exist_ok=True)
    motion = Image.new("RGB", (2*TILE_SIZE, len(SYMBOL_LOOP_ROLES)*TILE_SIZE))
    for row, role in enumerate(SYMBOL_LOOP_ROLES):
        symbol(role).save(folder / f"{role}.png")
        for pose in (1, 2):
            motion.paste(symbol(role, pose), ((pose-1)*TILE_SIZE, row*TILE_SIZE))
    motion.save(folder / "status-motion.png")
    frames = len(exhausted_frame_ms())+1
    for role in EXHAUSTED_ART:
        base = {"exhausted": "idle", "exhausted_idle": "low_idle", "exhausted_working": "low_working"}[role]
        strip = Image.new("RGB", (frames*TILE_SIZE, TILE_SIZE))
        for frame in range(frames):
            strip.paste(symbol(base, closing=frame), (frame*TILE_SIZE, 0))
        strip.save(folder / f"{role}.png")


if __name__ == "__main__":
    build()
