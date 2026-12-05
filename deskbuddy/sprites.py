"""Read exported Codex pet PNGs without changing their artwork or pet records."""

from bisect import bisect_right
from fractions import Fraction
from itertools import accumulate
import json
from pathlib import Path
import struct
import tkinter as tk


CELL = (192, 208)
MAX_STATUS_FRAMES = 24
DEFAULT_CLOSING_FRAME_MS = 200
ROW_FRAMES = (6, 8, 8, 4, 5, 8, 6, 6, 6, 8, 8)
# These are application roles, not a claim that a finished reply passed review.
ROLE_ROWS = {"idle": 0, "working": 7, "attention": 6, "name": 6, "done": 8, "exhausted": 0,
             "low_idle": 0, "low_working": 7, "exhausted_idle": 0, "exhausted_working": 7}
STRIP_ROLES = {"exhausted", "exhausted_idle", "exhausted_working", "low_idle", "low_working"}
# Rest/alternate hold times (ms) and the alternate pose on a 240 px canvas.
STATUS_LOOPS = {
    "idle": (1800, 500, 0, -4),
    "working": (650, 450, 4, -5),
    "attention": (1150, 450, 0, -5),
    "name": (950, 450, 0, -6),
    "done": (1450, 600, 0, -4),
}
SYMBOL_POSE_MS = 320
SYMBOL_MOTION_FRAMES = 2


def status_frame(role, elapsed, *, symbol=False):
    rest, alternate, _, _ = STATUS_LOOPS[role]
    if symbol:
        phase = int(elapsed * 1000) % (rest + SYMBOL_MOTION_FRAMES * SYMBOL_POSE_MS)
        return 0 if phase < rest else 1 + (phase - rest) // SYMBOL_POSE_MS
    return int(int(elapsed * 1000) % (rest + alternate) >= rest)


def closing_frame(elapsed, count, frame_ms=()):
    """Pick a frame for one playback and hold the final pose."""
    if frame_ms:
        return bisect_right(tuple(accumulate(frame_ms)), elapsed * 1000)
    return min(count - 1, int(elapsed * 1000 / DEFAULT_CLOSING_FRAME_MS))


def png_dimensions(path):
    """Check encoded dimensions before passing a potentially large file to Tk."""
    path = Path(path)
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("Pet PNG must be no larger than 20 MiB.")
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("Choose an exported PNG sprite sheet. WebP is not supported by this reader yet.")
    return struct.unpack(">II", header[16:24])


def png_layout(path):
    dimensions = png_dimensions(path)
    if dimensions not in ((1536, 1872), (1536, 2288)):
        raise ValueError("Expected a Codex pet sheet: 1536×1872 (v1) or 1536×2288 (v2).")
    return dimensions


def frame_box(row, frame):
    if type(row) is not int or not 0 <= row < len(ROW_FRAMES):
        raise ValueError("Unknown sprite row.")
    if type(frame) is not int or not 0 <= frame < ROW_FRAMES[row]:
        raise ValueError("Frame is outside the populated part of this row.")
    x, y = frame * CELL[0], row * CELL[1]
    return x, y, x + CELL[0], y + CELL[1]


def fit_factor(available):
    """A bounded integer zoom/subsample pair preserves alpha without dependencies."""
    limit = available / max(CELL)
    choices = [Fraction(n, d) for n in range(1, 13) for d in range(1, 9) if n / d <= limit]
    if not choices:
        raise ValueError("Sprite display area is too small.")
    return max(choices)


class PetSpriteSheet:
    def __init__(self, master, path):
        self.master = master
        self.path = Path(path).expanduser().resolve()
        self.dimensions = png_layout(self.path)
        try:
            self.image = tk.PhotoImage(master=master, file=str(self.path), format="png")
        except tk.TclError as exc:
            raise ValueError("The pet PNG could not be decoded.") from exc
        if (self.image.width(), self.image.height()) != self.dimensions:
            raise ValueError("Decoded sprite dimensions do not match the PNG header.")
        self.cache = {}

    def frames(self, role, available):
        row = ROLE_ROWS[role]
        factor = fit_factor(available)
        key = (row, factor)
        if key not in self.cache:
            output = []
            for frame in range(ROW_FRAMES[row]):
                cell = tk.PhotoImage(master=self.master, width=CELL[0], height=CELL[1])
                self.image.tk.call(str(cell), "copy", str(self.image), "-from", *frame_box(row, frame))
                if factor.numerator != 1:
                    cell = cell.zoom(factor.numerator)
                if factor.denominator != 1:
                    cell = cell.subsample(factor.denominator)
                output.append(cell)
            self.cache[key] = output
        return self.cache[key]


class PetStatusFrames:
    """One 192×208 status cell or a horizontal strip for the closing animation."""

    def __init__(self, master, path, *, allow_strip=False):
        path = Path(path)
        width, height = png_dimensions(path)
        self.count, extra = divmod(width, CELL[0])
        if height != CELL[1] or extra or not 1 <= self.count <= (MAX_STATUS_FRAMES if allow_strip else 1):
            raise ValueError("Status artwork must use 192×208 transparent PNG cells.")
        self.master = master
        try:
            self.image = tk.PhotoImage(master=master, file=str(path), format="png")
        except tk.TclError as exc:
            raise ValueError("The status skin PNG could not be decoded.") from exc
        self.cache = {}

    def frames(self, role, available):
        factor = fit_factor(available)
        if factor not in self.cache:
            frames = []
            for index in range(self.count):
                image = self.image
                if self.count > 1:
                    image = tk.PhotoImage(master=self.master, width=CELL[0], height=CELL[1])
                    x = index * CELL[0]
                    image.tk.call(str(image), "copy", str(self.image), "-from", x, 0, x + CELL[0], CELL[1])
                if factor.numerator != 1:
                    image = image.zoom(factor.numerator)
                if factor.denominator != 1:
                    image = image.subsample(factor.denominator)
                frames.append(image)
            self.cache[factor] = frames
        return self.cache[factor]


class PetAppearance:
    """Select independent approved pot treatments; never tint the face."""

    def __init__(self, master, manifest):
        manifest = Path(manifest).expanduser().resolve()
        if manifest.stat().st_size > 100_000:
            raise ValueError("Pet appearance configuration is too large.")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError("Unsupported pet appearance configuration.")
        base = data.get("base_sheet")
        skins = data.get("status_skins", {})
        if not isinstance(base, str) or not base or not isinstance(skins, dict):
            raise ValueError("Pet appearance needs a base_sheet and status_skins mapping.")
        self.base = PetSpriteSheet(master, manifest.parent / base)
        self.skins = {}
        for role, relative in skins.items():
            if role not in ROLE_ROWS or not isinstance(relative, str) or not relative:
                raise ValueError("Invalid pet status skin.")
            path = manifest.parent / relative
            dimensions = png_dimensions(path)
            if dimensions == CELL or (role in STRIP_ROLES and dimensions[1] == CELL[1]):
                self.skins[role] = PetStatusFrames(master, path, allow_strip=role in STRIP_ROLES)
            else:
                self.skins[role] = PetSpriteSheet(master, path)
        timings = data.get("exhausted_frame_ms", [])
        exhausted = self.skins.get("exhausted")
        if type(timings) is not list or (timings and (
            not isinstance(exhausted, PetStatusFrames) or len(timings) != exhausted.count - 1
            or any(type(ms) is not int or not 40 <= ms <= 5000 for ms in timings)
        )):
            raise ValueError("Exhausted timing needs one duration in milliseconds per frame before the final pose.")
        self.exhausted_frame_ms = tuple(timings)
        if timings and any(role in self.skins and (
                not isinstance(self.skins[role], PetStatusFrames) or self.skins[role].count != len(timings) + 1
        ) for role in ("exhausted_idle", "exhausted_working")):
            raise ValueError("Each closing artwork strip must match the closing frame timings.")

    def frames(self, role, available):
        return self.skins.get(role, self.base).frames(role, available)
