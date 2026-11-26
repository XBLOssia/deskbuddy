import unittest

from deskbuddy.network_config import validate_static


class NetworkConfigTest(unittest.TestCase):
    def test_valid_static_settings_are_normalized(self):
        self.assertEqual(validate_static('192.0.2.20', '255.255.255.0', '192.0.2.1', '1.1.1.1'),
                         ('192.0.2.20', '255.255.255.0', '192.0.2.1', '1.1.1.1'))

    def test_invalid_combinations_are_rejected(self):
        for values in (
            ('192.0.2.0', '255.255.255.0', '192.0.2.1', '1.1.1.1'),
            ('192.0.2.20', '255.0.255.0', '192.0.2.1', '1.1.1.1'),
            ('192.0.2.20', '255.255.255.0', '192.0.3.1', '1.1.1.1'),
            ('192.0.2.20', '255.255.255.0', '192.0.2.20', '1.1.1.1'),
            ('192.0.2.20', '255.255.255.0', '192.0.2.1', '0.0.0.0'),
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate_static(*values)


if __name__ == '__main__':
    unittest.main()
