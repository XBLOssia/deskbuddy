import unittest

from deskbuddy.sprites import png_dimensions
from deskbuddy.symbols import ROLES, TILE_SIZE, sprite_path


class SymbolTest(unittest.TestCase):
    def test_each_symbol_has_a_distinct_square_sprite_that_fits_above_the_footer(self):
        sprites = set()
        for role in ROLES:
            path = sprite_path(role)
            self.assertEqual(png_dimensions(path), (TILE_SIZE, TILE_SIZE), role)
            sprites.add(path.read_bytes())
        self.assertEqual(TILE_SIZE * 4, 208)
        self.assertEqual(len(sprites), len(ROLES))

    def test_unknown_role_rejected(self):
        with self.assertRaises(ValueError):
            sprite_path('unknown')


if __name__ == '__main__':
    unittest.main()
