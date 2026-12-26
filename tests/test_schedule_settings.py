import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import timezone

from deskbuddy.schedule_settings import read_schedule, write_schedule
from deskbuddy.app import App
from deskbuddy.prism_devices import PrismDevice


class ScheduleSettingsTest(unittest.TestCase):
    def test_unavailable_solar_event_holds_last_target_and_retries(self):
        app = App.__new__(App)
        link = unittest.mock.Mock()
        app.prism_links = {"primary": link}
        app.schedule = unittest.mock.Mock()
        app.schedule.target.side_effect = ValueError('unavailable')
        app.schedule_config = {'mode': 'solar'}
        app.schedule_error = ''
        app.schedule_target_text = ''
        app.schedule_last_check = 0
        with patch('deskbuddy.app.time.monotonic', return_value=100):
            app.update_brightness_schedule()
        link.set_schedule.assert_not_called()
        self.assertIn('holding last brightness', app.schedule_error)
        with patch('deskbuddy.app.time.monotonic', return_value=159):
            app.update_brightness_schedule()
        self.assertEqual(app.schedule.target.call_count, 1)
        with patch('deskbuddy.app.time.monotonic', return_value=160):
            app.update_brightness_schedule()
        self.assertEqual(app.schedule.target.call_count, 2)

    def test_solar_wire_slot_is_opaque_and_stable(self):
        app = App.__new__(App)
        first, second = unittest.mock.Mock(), unittest.mock.Mock()
        app.prism_links = {"primary": first, "second": second}
        app.prism_devices = {key: PrismDevice(key, key, Path(".")) for key in app.prism_links}
        app.schedule = unittest.mock.Mock()
        app.schedule.target.return_value = ('night', 10, '202611260600_night_12345678')
        app.schedule_config = {'mode': 'solar', 'revision': 'a' * 32}
        app.schedule_error = ''
        app.schedule_target_text = ''
        app.schedule_last_check = 0
        with patch('deskbuddy.app.time.monotonic', return_value=100):
            app.update_brightness_schedule()
        level, slot = first.set_schedule.call_args.args
        second.set_schedule.assert_called_once_with(level, slot)
        self.assertEqual(level, 10)
        self.assertRegex(slot, r'^[0-9a-f]{24}$')
        self.assertNotIn('20261126', slot)
        with patch('deskbuddy.app.time.monotonic', return_value=101):
            app.update_brightness_schedule()
        self.assertEqual(first.set_schedule.call_args.args[1], slot)
        self.assertEqual(second.set_schedule.call_args.args[1], slot)

    def test_round_trip_and_disabled_preserves_values(self):
        with tempfile.TemporaryDirectory() as directory, patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            path = Path(directory) / 'schedule.json'
            self.assertIsNone(read_schedule(path))
            config = {'enabled': True, 'zone': 'UTC', 'day_start': '07:00', 'night_start': '21:00',
                      'day_level': 80, 'night_level': 0}
            self.assertEqual(write_schedule(path, config), config)
            self.assertEqual(read_schedule(path), config)
            config['enabled'] = False
            self.assertEqual(write_schedule(path, config), config)
            self.assertEqual(read_schedule(path), config)

    def test_invalid_write_keeps_previous_file(self):
        with tempfile.TemporaryDirectory() as directory, patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            path = Path(directory) / 'schedule.json'
            config = {'enabled': True, 'zone': 'UTC', 'day_start': '07:00', 'night_start': '21:00',
                      'day_level': 80, 'night_level': 0}
            write_schedule(path, config)
            with self.assertRaises(ValueError):
                write_schedule(path, {**config, 'night_level': 101})
            self.assertEqual(read_schedule(path), config)

    def test_solar_and_fixed_settings_survive_mode_switches(self):
        with tempfile.TemporaryDirectory() as directory, patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            path = Path(directory) / 'schedule.json'
            config = {'enabled': True, 'mode': 'solar', 'zone': 'UTC', 'latitude': 41.8, 'longitude': -87.6,
                      'day_start': '07:00', 'night_start': '21:00', 'day_level': 80, 'night_level': 0}
            with patch('deskbuddy.brightness_schedule._astral', return_value=(None, None, None)):
                self.assertEqual(write_schedule(path, config), config)
                self.assertEqual(read_schedule(path), config)
            fixed = {**config, 'mode': 'fixed'}
            self.assertEqual(write_schedule(path, fixed), fixed)
            self.assertEqual(read_schedule(path), fixed)

    def test_invalid_solar_values_do_not_replace_previous_schedule(self):
        with tempfile.TemporaryDirectory() as directory, patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            path = Path(directory) / 'schedule.json'
            fixed = {'enabled': True, 'zone': 'UTC', 'day_start': '07:00', 'night_start': '21:00',
                     'day_level': 80, 'night_level': 0}
            write_schedule(path, fixed)
            with patch('deskbuddy.brightness_schedule._astral', return_value=(None, None, None)), self.assertRaises(ValueError):
                write_schedule(path, {**fixed, 'mode': 'solar', 'latitude': 91, 'longitude': 0})
            self.assertEqual(read_schedule(path), fixed)

    def test_saved_solar_can_be_read_and_disabled_without_astral(self):
        with tempfile.TemporaryDirectory() as directory, patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            path = Path(directory) / 'schedule.json'
            config = {'enabled': True, 'mode': 'solar', 'zone': 'UTC', 'latitude': 41.8,
                      'longitude': -87.6, 'day_level': 80, 'night_level': 0, 'revision': 'a' * 32}
            with patch('deskbuddy.brightness_schedule._astral', side_effect=ValueError('Astral missing')):
                self.assertEqual(write_schedule(path, config), config)
                self.assertEqual(read_schedule(path), config)
                self.assertFalse(write_schedule(path, {**config, 'enabled': False})['enabled'])


if __name__ == '__main__':
    unittest.main()
