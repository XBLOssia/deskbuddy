"""Shared artwork for the desktop preview and the prism's idle graphs."""

from functools import lru_cache
from io import BytesIO
from itertools import groupby

from .idle_clock import PET, SIZE, clock_font, image_tools, pet_pose
from .system_load import HISTORY_POINTS


IDLE_DISPLAYS = {
    "clock": "Clock",
    "blank": "Screen off",
    "keep": "Keep default display",
    "cpu": "CPU only",
    "gpu": "GPU only",
    "split": "CPU + GPU",
    "cpu_pet": "CPU + pet",
    "gpu_pet": "GPU + pet",
}
GRAPH_MODES = {mode: index for index, mode in enumerate(("cpu", "gpu", "split", "cpu_pet", "gpu_pet"), 1)}
DEFAULT_DISPLAYS = {"idle": "Pet status", "main": "Clock", "overlay": "Clock over status icon (Symbol view)",
                    **{mode: IDLE_DISPLAYS[mode] for mode in GRAPH_MODES}}
PET_MODES = {"cpu_pet", "gpu_pet"}
EMPTY_HISTORY = ((None, None),) * HISTORY_POINTS
GRAPH_MAX_BYTES = 12288
COLORS = (("#78e8de", "#142e33"), ("#ffd084", "#352a1b"))
GRID, TEXT, MUTED = "#26363d", "#eef2ee", "#a3b7bf"
LEFT, RIGHT = 35, 225


@lru_cache(maxsize=8)
def graph_font(size):
    return clock_font("sans", size)


def plot(draw, series, channel, heading, top, bottom, *, time_axis=None, compact=False):
    accent, fill = COLORS[channel]
    readings = [None if value is None else round(max(0, min(100, value))) for value in series]
    reading = "—" if readings[-1] is None else f"{readings[-1]}%"
    draw.text((13, heading), ("CPU", "GPU")[channel], font=graph_font(18 if compact else 22),
              fill=TEXT, anchor="lt")
    draw.text((RIGHT, heading - 2), reading, font=graph_font(22 if compact else 31), fill=accent, anchor="rt")
    runs = []
    for valid, group in groupby(enumerate(readings), key=lambda row: row[1] is not None):
        if valid:
            runs.append([(round(LEFT + i * (RIGHT - LEFT) / (HISTORY_POINTS - 1)),
                          round(bottom - value * (bottom - top) / 100)) for i, value in group])
    for run in runs:
        draw.polygon([(run[0][0], bottom), *run, (run[-1][0], bottom)], fill=fill)
    for x in (LEFT, (LEFT + RIGHT) // 2, RIGHT):
        draw.line((x, top, x, bottom), fill=GRID)
    for value in (100, 50, 0):
        y = bottom - (bottom - top) * value // 100
        draw.line((LEFT, y, RIGHT, y), fill=GRID)
        draw.text((28, y), str(value), font=graph_font(11), fill=MUTED, anchor="rm")
    for run in runs:
        if len(run) == 1:
            draw.point(run[0], fill=accent)
        else:
            draw.line(run, fill=accent, width=2, joint="curve")
    if readings[-1] is not None:
        x, y = runs[-1][-1]
        draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=accent)
    if time_axis is not None:
        for x, label, anchor in ((LEFT, "-2m", "lt"), ((LEFT + RIGHT) // 2, "-1m", "mt"),
                                 (RIGHT, "Now", "rt")):
            draw.text((x, time_axis), label, font=graph_font(11), fill=MUTED, anchor=anchor)


@lru_cache(maxsize=8)
def graph_art(mode, history, main=False):
    images, draws, _, _ = image_tools()
    image = images.new("RGB", (SIZE, SIZE), "black")
    draw = draws.Draw(image)
    cpu, gpu = tuple(zip(*history))
    if mode == "split":
        plot(draw, cpu, 0, 11, 38, 99, compact=True)
        draw.line((13, 110, RIGHT, 110), fill=GRID)
        plot(draw, gpu, 1, 123, 151, 202 if main else 213, time_axis=211 if main else 224, compact=True)
    else:
        channel = int(mode.startswith("gpu"))
        series = (cpu, gpu)[channel]
        if mode in PET_MODES:
            plot(draw, series, channel, 13, 53, 137 if main else 150, time_axis=148 if main else 162)
            floor = 215 if main else 229
            draw.line((21, floor, 219, floor), fill="#243f43")
        else:
            plot(draw, series, channel, 16, 63, 195, time_axis=211)
    return image.quantize(colors=64)


@lru_cache(maxsize=12)
def graph_png(mode, history, main=False):
    image = graph_art(mode, history, main)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    if len(data) > GRAPH_MAX_BYTES:
        raise ValueError("Prism graph image is too large.")
    return data


def graph_preview(mode, history, tiles, milliseconds, motion, offline=False, *, main=False):
    # Use the same indexed colors that the prism receives.
    image = graph_art(mode, history, main).convert("RGB")
    if mode in PET_MODES:
        x, frame = pet_pose(milliseconds, motion)
        tile = tiles[frame]
        image.paste(tile, (x - PET[0] // 2, (214 if main else 228) - PET[1]), tile)
    if offline:
        _, draws, _, _ = image_tools()
        draws.Draw(image).text((120, 4), "OFFLINE", font=graph_font(10), fill=TEXT, anchor="mt")
    return image
