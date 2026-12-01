import unittest

from deskbuddy.sprites import closing_frame, png_dimensions
from deskbuddy.symbols import EXHAUSTED_ART, ROLES, TILE_SIZE, exhausted_frame_ms, recovery_frame_ms, sprite_path


class SymbolTest(unittest.TestCase):
    def test_each_symbol_has_a_distinct_square_sprite_that_fits_above_the_footer(self):
        sprites = set()
        for role in ROLES:
            path = sprite_path(role)
            frames = len(exhausted_frame_ms()) + 1 if role in EXHAUSTED_ART else 1
            self.assertEqual(png_dimensions(path), (TILE_SIZE * frames, TILE_SIZE), role)
            sprites.add(path.read_bytes())
        self.assertEqual(TILE_SIZE * 4, 208)
        self.assertEqual(len(sprites), len(ROLES))

    def test_unknown_role_rejected(self):
        with self.assertRaises(ValueError):
            sprite_path('unknown')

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
