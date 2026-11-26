import json
from pathlib import Path
import tempfile
import unittest

from deskbuddy.model import Model
from deskbuddy.prism import display_state, display_snapshot, load_pairing


class PrismTest(unittest.TestCase):
    def test_status_preserves_alert_priority_and_marks_tests(self):
        model = Model()
        self.assertEqual(display_state(model), 'IDLE')
        model.update_session('demo', 'Demo', 1, 'working')
        self.assertEqual(display_state(model), 'WORKING TEST')
        model.update_session('demo', 'Demo', 1, 'approval')
        self.assertEqual(display_state(model), 'INPUT TEST')
        model.test_name()
        self.assertEqual(display_state(model), 'NAME TEST')
        model.clear_simulations()
        model.notify('timer:finished', 'timer', 'Time is up', 'Done')
        self.assertEqual(display_state(model), 'TIMER DONE')

    def test_pairing_requires_ip_and_valid_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'pairing.json'
            self.assertIsNone(load_pairing(path))
            path.write_text(json.dumps({'host': '192.0.2.10', 'key': 'a' * 32}), encoding='utf-8')
            self.assertEqual(load_pairing(path), ('192.0.2.10', 'a' * 32))
            path.write_text(json.dumps({'host': '192.0.2.10', 'key': 'bad'}), encoding='utf-8')
            self.assertIsNone(load_pairing(path))

    def test_timer_snapshot_survives_overlapping_attention(self):
        now = [100.0]
        model = Model(clock=lambda: now[0])
        model.configure_timer('test', 1, 'down')
        self.assertEqual(display_snapshot(model, False), ('IDLE', 'N', 0, 0))
        model.start_timer()
        now[0] += 15
        self.assertEqual(display_snapshot(model, True), ('TIMER RUNNING', 'RD', 45, 750))
        model.test_name()
        self.assertEqual(display_snapshot(model, True), ('NAME TEST', 'RD', 45, 750))
        model.pause_timer()
        now[0] += 10
        self.assertEqual(display_snapshot(model, True), ('NAME TEST', 'PD', 45, 750))

    def test_countup_and_finished_snapshots(self):
        now = [20.0]
        model = Model(clock=lambda: now[0])
        model.configure_timer('test', 1, 'up')
        model.start_timer()
        now[0] += 75
        self.assertEqual(display_snapshot(model, True), ('TIMER RUNNING', 'RU', 75, 1000))
        model.reset_timer()
        model.configure_timer('test', 1, 'down')
        model.start_timer()
        now[0] += 60
        model.tick()
        self.assertEqual(display_snapshot(model, True), ('TIMER DONE', 'F', 0, 0))

if __name__ == '__main__':
    unittest.main()
