import tempfile
import unittest
from pathlib import Path

from deskbuddy.prism_view import read_view, write_view


class PrismViewTest(unittest.TestCase):
    def test_view_choice_round_trips_and_rejects_invalid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'view.json'
            self.assertIsNone(read_view(path))
            write_view(path, 'symbol')
            self.assertEqual(read_view(path), 'symbol')
            with self.assertRaises(ValueError):
                write_view(path, 'invalid')
            self.assertEqual(read_view(path), 'symbol')

    def test_corrupt_file_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'view.json'
            path.write_text('bad json', encoding='utf-8')
            with self.assertRaises(ValueError):
                read_view(path)
            self.assertEqual(path.read_text(encoding='utf-8'), 'bad json')
