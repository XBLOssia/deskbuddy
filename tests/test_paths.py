import sys
from pathlib import Path
import unittest
from unittest.mock import patch

from deskbuddy.paths import asset_root, data_root


class PathsTest(unittest.TestCase):
    def test_source_uses_checkout_for_data(self):
        with patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(data_root(), asset_root())

    def test_frozen_data_stays_beside_executable(self):
        executable = Path.cwd() / 'portable' / 'Desk Buddy.exe'
        with patch.object(sys, 'frozen', True, create=True), patch.object(sys, 'executable', str(executable)):
            self.assertEqual(data_root(), executable.parent.resolve())


if __name__ == '__main__':
    unittest.main()
