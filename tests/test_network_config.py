import unittest

from deskbuddy.network_config import validate_static, validate_trial_address


class NetworkConfigTest(unittest.TestCase):
    def test_usb_trial_checks_address_before_sending_pairing_key(self):
        self.assertEqual(validate_trial_address('192.0.2.20', None, '192.0.2.10'), '192.0.2.20')
        self.assertEqual(validate_trial_address('1.1.1.1', '1.1.1.1', '192.0.2.10'), '1.1.1.1')
        for host in ('example.com', '127.0.0.1', '0.0.0.0', '224.0.0.1', '1.1.1.1'):
            with self.subTest(host=host), self.assertRaises(ValueError):
                validate_trial_address(host, None, '192.0.2.10')
        with self.assertRaises(ValueError):
            validate_trial_address('192.0.2.20', '192.0.2.25', '192.0.2.10')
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
