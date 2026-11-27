from datetime import date, datetime, timezone
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from deskbuddy.brightness_schedule import FixedBrightnessSchedule, SolarBrightnessSchedule, _astral, _solar_events


class FixedBrightnessScheduleTest(unittest.TestCase):
    def test_day_night_boundaries_and_zero(self):
        with patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            schedule = FixedBrightnessSchedule('test', '07:00', '21:30', 80, 0)
            for hour, minute, expected in ((6, 59, ('night', 0)), (7, 0, ('day', 80)),
                                           (21, 29, ('day', 80)), (21, 30, ('night', 0))):
                with self.subTest(hour=hour, minute=minute):
                    self.assertEqual(schedule.at(datetime(2026, 1, 1, hour, minute, tzinfo=timezone.utc)), expected)

    def test_day_period_can_cross_midnight(self):
        with patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            schedule = FixedBrightnessSchedule('test', '20:00', '06:00', 60, 5)
            self.assertEqual(schedule.at(datetime(2026, 1, 1, 23, tzinfo=timezone.utc)), ('day', 60))
            self.assertEqual(schedule.at(datetime(2026, 1, 2, 5, tzinfo=timezone.utc)), ('day', 60))
            self.assertEqual(schedule.at(datetime(2026, 1, 2, 6, tzinfo=timezone.utc)), ('night', 5))

    def test_transition_slot_survives_midnight_and_changes_on_edit(self):
        with patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            schedule = FixedBrightnessSchedule('test', '07:00', '21:00', 80, 0)
            before = schedule.target(datetime(2026, 1, 1, 23, tzinfo=timezone.utc))
            after = schedule.target(datetime(2026, 1, 2, 3, tzinfo=timezone.utc))
            self.assertEqual(before, after)
            edited = FixedBrightnessSchedule('test', '07:00', '21:00', 75, 0)
            self.assertNotEqual(before[2], edited.target(datetime(2026, 1, 2, 3, tzinfo=timezone.utc))[2])
            self.assertNotEqual(before[2], schedule.target(datetime(2026, 1, 2, 7, tzinfo=timezone.utc))[2])

    def test_invalid_input(self):
        with patch('deskbuddy.brightness_schedule.ZoneInfo', return_value=timezone.utc):
            for fields in (('07:00', '07:00', 70, 0), ('7:00', '20:00', 70, 0),
                           ('07:00', '20:00', True, 0), ('07:00', '20:00', 70, 101)):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    FixedBrightnessSchedule('test', *fields)
            schedule = FixedBrightnessSchedule('test', '07:00', '20:00', 70, 0)
            with self.assertRaises(ValueError):
                schedule.at(datetime(2026, 1, 1))
        with patch('deskbuddy.brightness_schedule.ZoneInfo', side_effect=ZoneInfoNotFoundError('missing')):
            with self.assertRaisesRegex(ValueError, 'Time zone unavailable'):
                FixedBrightnessSchedule('missing', '07:00', '20:00', 70, 0)

    def test_dst_gap_and_repeated_hour(self):
        try:
            ZoneInfo('America/Chicago')
        except ZoneInfoNotFoundError:
            self.skipTest('IANA tzdata not installed')
        gap = FixedBrightnessSchedule('America/Chicago', '02:30', '22:00', 80, 0)
        self.assertEqual(gap.at(datetime(2026, 3, 8, 7, 59, tzinfo=timezone.utc)), ('night', 0))
        self.assertEqual(gap.at(datetime(2026, 3, 8, 8, 0, tzinfo=timezone.utc)), ('day', 80))
        both_in_gap = FixedBrightnessSchedule('America/Chicago', '02:10', '02:50', 80, 0)
        self.assertEqual(both_in_gap.at(datetime(2026, 3, 8, 8, 0, tzinfo=timezone.utc)), ('night', 0))
        fold = FixedBrightnessSchedule('America/Chicago', '01:30', '22:00', 80, 0)
        self.assertEqual(fold.at(datetime(2026, 11, 1, 6, 29, tzinfo=timezone.utc)), ('night', 0))
        self.assertEqual(fold.at(datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)), ('day', 80))
        self.assertEqual(fold.at(datetime(2026, 11, 1, 7, 15, tzinfo=timezone.utc)), ('day', 80))


class SolarBrightnessScheduleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _astral()
            ZoneInfo('America/Chicago')
            ZoneInfo('Australia/Sydney')
            ZoneInfo('Europe/Oslo')
        except (ValueError, ZoneInfoNotFoundError):
            raise unittest.SkipTest('Astral and IANA time-zone data are needed for solar tests')

    def test_chicago_reference_and_boundaries(self):
        schedule = SolarBrightnessSchedule('America/Chicago', 41.8781, -87.6298, 80, 0)
        rise, setting = _solar_events('America/Chicago', 41.8781, -87.6298, date(2026, 6, 21))
        local_rise, local_setting = schedule.events_on(date(2026, 6, 21))
        self.assertEqual(local_rise.astimezone(timezone.utc), rise)
        self.assertEqual(local_setting.astimezone(timezone.utc), setting)
        # Chicago June solstice is about 05:15 / 20:29 CDT, UTC-5.
        self.assertLess(abs((rise - datetime(2026, 6, 21, 10, 15, tzinfo=timezone.utc)).total_seconds()), 300)
        self.assertLess(abs((setting - datetime(2026, 6, 22, 1, 29, tzinfo=timezone.utc)).total_seconds()), 300)
        self.assertEqual(schedule.at(datetime(2026, 6, 21, 10, 10, tzinfo=timezone.utc)), ('night', 0))
        self.assertEqual(schedule.at(datetime(2026, 6, 21, 10, 20, tzinfo=timezone.utc)), ('day', 80))
        self.assertEqual(schedule.at(datetime(2026, 6, 22, 1, 35, tzinfo=timezone.utc)), ('night', 0))
        night1 = schedule.target(datetime(2026, 6, 22, 2, tzinfo=timezone.utc))
        night2 = schedule.target(datetime(2026, 6, 22, 8, tzinfo=timezone.utc))
        self.assertEqual(night1, night2)
        changed = SolarBrightnessSchedule('America/Chicago', 41.8781, -87.6298, 75, 0)
        self.assertNotEqual(night1[2], changed.target(datetime(2026, 6, 22, 8, tzinfo=timezone.utc))[2])

    def test_southern_hemisphere_and_utc_date_boundary(self):
        schedule = SolarBrightnessSchedule('Australia/Sydney', -33.8688, 151.2093, 100, 10)
        self.assertEqual(schedule.at(datetime(2026, 12, 20, 19, tzinfo=timezone.utc)), ('day', 100))
        self.assertEqual(schedule.at(datetime(2026, 12, 21, 10, tzinfo=timezone.utc)), ('night', 10))
        before = schedule.target(datetime(2026, 12, 21, 13, tzinfo=timezone.utc))
        after = schedule.target(datetime(2026, 12, 21, 16, tzinfo=timezone.utc))
        self.assertEqual(before, after)

    def test_polar_and_invalid_inputs_fail_clearly(self):
        polar = SolarBrightnessSchedule('Europe/Oslo', 78.2232, 15.6469, 100, 0)
        with self.assertRaisesRegex(ValueError, 'Sunrise or sunset is unavailable'):
            polar.target(datetime(2026, 6, 21, 12, tzinfo=timezone.utc))
        for lat, lon in ((float('nan'), 0), (91, 0), (0, 181), (True, 0)):
            with self.subTest(lat=lat, lon=lon), self.assertRaises(ValueError):
                SolarBrightnessSchedule('UTC', lat, lon, 100, 0)
        with self.assertRaises(ValueError):
            SolarBrightnessSchedule('UTC', 0, 0, 100, 0).target(datetime(2026, 1, 1))


if __name__ == '__main__':
    unittest.main()
