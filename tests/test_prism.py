import json
from pathlib import Path
import tempfile
import unittest

from deskbuddy.model import Model
from deskbuddy.prism import display_state, load_pairing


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

if __name__ == '__main__':
    unittest.main()
