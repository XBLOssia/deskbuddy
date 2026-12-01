"""Draw the red low-usage variants from the approved Diogenes artwork."""

from colorsys import hls_to_rgb, rgb_to_hls
from pathlib import Path

from draw_symbols import Image, draw_tile


ROOT = Path(__file__).resolve().parents[2]
PET = ROOT / "assets" / "pets" / "diogenes"
CELL_WIDTH, CELL_HEIGHT = 192, 208
# Horizontal bounds of the painted band at each height, following the rim.
BAND_BOUNDS = (
    (48, 81, 115), (59, 59, 104), (71, 47, 94), (86, 37, 82),
    (108, 32, 76), (130, 33, 77), (150, 38, 87), (165, 46, 102),
    (179, 56, 116), (189, 70, 132), (197, 80, 144), (205, 90, 144),
)


def recolor_portrait(image, mode):
    """Repaint only the colored pigment on the two existing pot treatments."""
    output = image.convert("RGBA")
    pixels = output.load()
    for (top, start_left, start_right), (bottom, stop_left, stop_right) in zip(BAND_BOUNDS, BAND_BOUNDS[1:]):
        for y in range(top, bottom):
            along = (y - top) / (bottom - top)
            left = round(start_left + (stop_left - start_left) * along)
            right = round(start_right + (stop_right - start_right) * along)
            for x in range(left, right):
                red, green, blue, alpha = pixels[x, y]
                if not alpha:
                    continue
                if mode == "idle":
                    weight = min(1, (blue - red - 9) / 22)
                    if weight <= 0 or blue <= green:
                        continue
                    _, light, saturation = rgb_to_hls(red / 255, green / 255, blue / 255)
                    crimson = tuple(round(channel * 255) for channel in
                                    hls_to_rgb(.985, min(1, light + .035), min(1, saturation * 1.10)))
                else:
                    weight = min(1, (red - blue + 23) / 48)
                    if weight <= 0:
                        continue
                    crimson = (min(255, round(red * 1.04 + 26)), round(green * .36 + 7), round(blue * .42 + 12))
                pixels[x, y] = tuple(round(original + (target - original) * weight)
                                     for original, target in zip((red, green, blue), crimson)) + (alpha,)
    return output


def main():
    idle = Image.new("RGBA", (CELL_WIDTH * 6, CELL_HEIGHT))
    with Image.open(PET / "spritesheet.png") as sheet:
        for frame in range(6):
            x = frame * CELL_WIDTH
            cell = sheet.crop((x, 0, x + CELL_WIDTH, CELL_HEIGHT))
            idle.paste(recolor_portrait(cell, "idle"), (x, 0))
    idle.save(PET / "skins" / "low_idle.png", optimize=True)
    with Image.open(PET / "skins" / "working.png") as working:
        recolor_portrait(working, "working").save(PET / "skins" / "low_working.png", optimize=True)
    for mode in ("idle", "working"):
        draw_tile(mode, low_usage=True).save(PET / "symbols" / f"low_{mode}.png", optimize=True)


if __name__ == "__main__":
    main()
