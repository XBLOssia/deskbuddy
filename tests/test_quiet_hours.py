from datetime import datetime
import unittest

from deskbuddy.model import Model
from deskbuddy.quiet_hours import QuietHours


class QuietHoursTests(unittest.TestCase):
    def test_window_includes_start_and_excludes_end(self):
        overnight = QuietHours(enabled=True, start="22:00", end="07:00")
        daytime = QuietHours(enabled=True, start="11:00", end="13:00")
        for hour, minute, sleeping, lunch in (
            (0, 0, True, False), (6, 59, True, False), (7, 0, False, False),
            (11, 0, False, True), (13, 0, False, False), (21, 59, False, False),
            (22, 0, True, False),
        ):
            with self.subTest(hour=hour, minute=minute):
                stamp = datetime(2026, 1, 15, hour, minute).timestamp()
                self.assertEqual(overnight.active_at(stamp), sleeping)
                self.assertEqual(daytime.active_at(stamp), lunch)
                self.assertFalse(QuietHours().active_at(stamp))

    def test_profiles_keep_the_preference_and_old_profiles_default_off(self):
        saved = Model().snapshot()
        saved.pop("quiet_hours")
        model = Model.restore(saved)
        self.assertFalse(model.quiet_hours.enabled)
        model.quiet_hours = QuietHours(True, "20:30", "06:00", True)
        self.assertEqual(Model.restore(model.snapshot()).quiet_hours, model.quiet_hours)

    def test_bad_times_and_flags_are_rejected(self):
        for data in ({"start": "24:00"}, {"end": "7:00"}, {"start": "07:00"},
                     {"enabled": 1}, {"allow_name_pulses": "yes"}, {"unknown": 1}, []):
            with self.subTest(data=data), self.assertRaises(ValueError):
                QuietHours.restore(data)
