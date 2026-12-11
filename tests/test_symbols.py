import tkinter as tk
import unittest

from deskbuddy.sprites import STATUS_LOOPS, SYMBOL_POSE_MS, closing_frame, png_dimensions, status_frame
from deskbuddy.symbols import (EXHAUSTED_ART, ROLES, SYMBOL_LOOP_ROLES, TILE_SIZE, draw_symbol, motion_path,
                               exhausted_frame_ms, recovery_frame_ms, sprite_path)


class SymbolTest(unittest.TestCase):
    def test_each_symbol_has_a_distinct_square_sprite_that_fits_above_the_footer(self):
        sprites = set()
        for pack in ("diogenes", "robot"):
            for role in ROLES:
                path = sprite_path(role, pack)
                frames = len(exhausted_frame_ms()) + 1 if role in EXHAUSTED_ART else 1
                self.assertEqual(png_dimensions(path), (TILE_SIZE * frames, TILE_SIZE), (pack, role))
                sprites.add(path.read_bytes())
        self.assertEqual(TILE_SIZE * 4, 208)
        self.assertEqual(len(sprites), 2 * len(ROLES))

    def test_unknown_role_rejected(self):
        with self.assertRaises(ValueError):
            sprite_path('unknown')

    def test_every_robot_frame_preserves_the_case_around_the_rounded_screen(self):
        try:
            from PIL import Image, ImageChops, ImageDraw
        except ImportError:
            self.skipTest("Robot artwork check requires Pillow.")
        with Image.open(sprite_path("idle", "robot")) as rest:
            case = rest.convert("RGB")
        outside = Image.new("L", case.size, 255)
        ImageDraw.Draw(outside).rounded_rectangle((7, 13, 44, 40), radius=4, fill=0)
        paths = [motion_path("robot"), *(sprite_path(role, "robot") for role in ROLES)]
        for path in paths:
            with Image.open(path) as sheet:
                for y in range(0, sheet.height, TILE_SIZE):
                    for x in range(0, sheet.width, TILE_SIZE):
                        frame = sheet.crop((x, y, x+TILE_SIZE, y+TILE_SIZE)).convert("RGB")
                        delta = ImageChops.difference(frame, case)
                        self.assertIsNone(Image.composite(delta, Image.new("RGB", case.size), outside).getbbox(),
                                          (path.name, x, y))

    def test_status_loops_repeat_two_poses_at_each_roles_pace(self):
        for role, (rest, alternate, x, y) in STATUS_LOOPS.items():
            with self.subTest(role=role):
                cycle = rest + alternate
                self.assertNotEqual((x, y), (0, 0))
                self.assertEqual([status_frame(role, ms / 1000) for ms in
                                  (0, rest - 1, rest + 1, cycle - 1, cycle + 1, cycle + rest + 1)],
                                 [0, 0, 1, 1, 0, 1])
                self.assertEqual([status_frame(role, ms / 1000, symbol=True) for ms in
                                  (0, rest + 1, rest + SYMBOL_POSE_MS + 1, rest + 2 * SYMBOL_POSE_MS + 1)],
                                 [0, 1, 2, 0])

    def test_symbol_poses_change_the_glyph_with_a_pixel_identical_border(self):
        root = tk.Tk()
        root.withdraw()
        try:
            canvas = tk.Canvas(root)
            for role in SYMBOL_LOOP_ROLES:
                with self.subTest(role=role):
                    for frame in range(3):
                        canvas.delete('all')
                        draw_symbol(canvas, role, size=60, frame=frame)
                        self.assertEqual(canvas.coords(canvas.find_all()[-1]), [4, 0])
                    rest, first, second = (canvas._symbol_images[role, 1, i] for i in range(3))
                    differences = [0, 0, 0]
                    for y in range(TILE_SIZE):
                        for x in range(TILE_SIZE):
                            a, b, c = (tile.get(x, y) for tile in (rest, first, second))
                            inside_field = (5 <= min(x, y) and max(x, y) <= 46 and
                                            14 <= x + y <= 88 and abs(x - y) <= 37)
                            if not inside_field:
                                self.assertEqual(a, b, (role, x, y))
                                self.assertEqual(a, c, (role, x, y))
                            differences[0] += a != b
                            differences[1] += a != c
                            differences[2] += b != c
                    self.assertGreater(min(differences), 200)
        finally:
            root.destroy()

    def test_closing_animation_uses_the_individual_durations_and_holds(self):
        timings = exhausted_frame_ms()
        count = len(timings) + 1
        self.assertEqual(closing_frame(.749, count, timings), 0)
        self.assertEqual(closing_frame(.750, count, timings), 1)
        self.assertEqual(closing_frame(.816, count, timings), 2)
        self.assertEqual(closing_frame(10, count, timings), count - 1)
        self.assertEqual(closing_frame(.220, 6), 1)
        recovery = recovery_frame_ms(timings)
        self.assertEqual(len(recovery), count - 1)
        self.assertEqual(count - 1 - closing_frame(0, count, recovery), count - 1)
        self.assertEqual(count - 1 - closing_frame(10, count, recovery), 0)


if __name__ == '__main__':
    unittest.main()
