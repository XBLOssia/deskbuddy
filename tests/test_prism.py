import json
import queue
import socket
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from deskbuddy.codex_usage import UsageReading
from deskbuddy.connectivity import connection_issue
from deskbuddy.model import Model
from deskbuddy.prism import LINK_INTERVAL_SECONDS, PrismLink, display_state, display_snapshot, load_pairing
from deskbuddy.quiet_hours import QuietHours
from deskbuddy.system_load import CORE_BUSY, GPU_BUSY


class PrismTest(unittest.TestCase):
    def test_quiet_hours_keep_alert_counts_and_use_the_countdown_deadline(self):
        sent = queue.Queue()

        def exchange(link, message):
            version = message.split("\t")[1].strip()
            if version.startswith("V"):
                sent.put(message.strip().split("\t"))
            return {"CAPS": b"OK V6", "CAPS TIMER": b"OK V9"}.get(version, b"OK")

        with patch.object(PrismLink, "exchange", exchange):
            link = PrismLink("192.0.2.10", "a" * 32)

            def status_with(state, pulse):
                for _ in range(6):
                    fields = sent.get(timeout=2)
                    if fields[2] == state and fields[9:11] == [str(pulse), "2"]:
                        return fields
                self.fail(f"Missing {state} with pulse {pulse} and two pending alerts")

            try:
                with patch("deskbuddy.quiet_hours.datetime") as local:
                    # The foreground is still in the 21:59 minute. The armed
                    # countdown will end after the boundary at 22:00.
                    wall = 10000
                    local.fromtimestamp.side_effect = lambda stamp: MagicMock(
                        **{"strftime.return_value": "21:59" if stamp < wall + 2 else "22:00"})
                    hours = QuietHours(enabled=True)
                    with patch("deskbuddy.prism.time.time", return_value=wall), patch(
                            "deskbuddy.prism.elapsed_time", return_value=50):
                        link.set_alert_pulses(True, hours)
                        link.set_snapshot(("NAME TEST", "N", 0, 0, 2, 0),
                                          countdown=("0000000000000001", 54, 4000))
                        fields = status_with("NAME TEST", 1)
                        self.assertEqual(fields[-4:], ["0000000000000001", "4000", "4000", "0"])
                    with patch("deskbuddy.prism.time.time", return_value=wall + 2):
                        link.set_snapshot(("TIMER DONE", "N", 0, 0, 2, 0))
                        status_with("TIMER DONE", 0)
                        link.set_snapshot(("NAME TEST", "N", 0, 0, 2, 0))
                        status_with("NAME TEST", 0)
                        link.set_alert_pulses(True, QuietHours(enabled=True, allow_name_pulses=True))
                        status_with("NAME TEST", 1)
            finally:
                link.close()
                link.thread.join(timeout=2)

    def test_load_flag_changes_keep_timer_and_alerts_and_fall_back_for_legacy(self):
        for capability, version in ((b"OK V10", "V10"), (b"ERR", "V9")):
            sent = queue.Queue()

            def exchange(link, message):
                sent.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS LOAD\n"):
                    return capability
                if message.endswith("\tCAPS TIMER\n"):
                    return b"OK V9"
                if message.endswith("\tCAPS INPUT\n"):
                    return b"OK INPUT"
                return b"OK"

            with self.subTest(version=version), patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.10", "a" * 32)
                try:
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS\n"))
                    self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                    model = Model()
                    model.start_timer()
                    timer = (model.countdown_run, model.timer.anchor + model.timer.value, 1500000)
                    snapshot = ("INPUT NEEDED", "RD", 42, 525, 2, 1)
                    link.set_snapshot(snapshot, countdown=timer, load_flags=CORE_BUSY | GPU_BUSY)
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS LOAD\n"))
                    if version == "V9":
                        self.assertTrue(sent.get(timeout=2).endswith("\tCAPS TIMER\n"))
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS INPUT\n"))
                    message = sent.get(timeout=2)
                    self.assertIn(f"\t{version}\tINPUT NEEDED\tRD\t42\t525\tN\tnone\tkeep\t0\t2\t1\t0\t", message)
                    self.assertIn(f"\t{model.countdown_run}\t", message)
                    self.assertTrue(message.endswith("\t1500000\t0\t6\n" if version == "V10" else "\t1500000\t0\n"))
                    link.set_snapshot(snapshot, countdown=timer)
                    cleared = sent.get(timeout=2)
                    if version == "V10":
                        self.assertTrue(cleared.endswith("\t1500000\t0\t0\n"))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_connection_state_preserves_timer_and_yields_to_alerts(self):
        model = Model()
        self.assertIsNone(connection_issue(None, {"Codex": None}))
        model.start_timer()
        model.connection_issue = connection_issue(False, {"Codex": False})
        self.assertEqual(model.mood(), "connection")
        self.assertEqual(model.status(), "No internet connection")
        self.assertEqual(display_snapshot(model, True)[:2], ("NO INTERNET", "RD"))
        self.assertNotIn("connection_issue", model.snapshot())
        model.connection_issue = connection_issue(True, {"Codex": False})
        self.assertEqual(display_state(model), "CODEX OFFLINE")
        model.test_name()
        self.assertEqual(display_state(model), "NAME TEST")
        model.clear_simulations()
        model.connection_issue = connection_issue(True, {"Codex": True, "ComfyUI": False})
        self.assertEqual(model.status(), "ComfyUI unavailable")
        self.assertEqual(display_state(model), "COMFYUI OFFLINE")
        self.assertEqual(connection_issue(True, {"Other": False}).prism_label, "SERVICE OFFLINE")
        model.connection_issue = connection_issue(True, {"Codex": True, "ComfyUI": True})
        self.assertEqual(display_state(model), "TIMER RUNNING")

    def test_connection_capability_preserves_countdown_and_clears_on_recovery(self):
        for capability, state in ((b"OK HEALTH", "CODEX OFFLINE"), (b"ERR", "TIMER RUNNING")):
            sent = queue.Queue()

            def exchange(link, message):
                sent.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS HEALTH\n"):
                    return capability
                return b"OK"

            with self.subTest(capability=capability), patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.10", "a" * 32)
                try:
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS\n"))
                    self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                    link.set_snapshot(("CODEX OFFLINE", "RD", 42, 525, 2, 0))
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS HEALTH\n"))
                    message = sent.get(timeout=2)
                    self.assertIn(f"\tV6\t{state}\tRD\t42\t525\t", message)
                    self.assertTrue(message.endswith("\t0\t2\n"))
                    link.set_snapshot(("IDLE", "N", 0, 0, 0, 0))
                    self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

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

    def test_live_name_label_and_older_firmware_count_fallback(self):
        model = Model()
        model.test_name()
        model.heard_name()
        model.clear_simulations()
        snapshot = display_snapshot(model, False)
        self.assertEqual(snapshot, ('NAME ALERT', 'N', 0, 0, 1, 0))
        self.assertFalse(model.attention().foreground.simulated)

        for cap, state, pulse in ((b'OK NAME', 'NAME ALERT', 1), (b'ERR', 'IDLE', 0)):
            messages = queue.Queue()

            def exchange(link, message):
                messages.put(message)
                if message.endswith('\tCAPS NAME\n'):
                    return cap
                return b'OK V6' if message.endswith('\tCAPS\n') else b'OK'

            with self.subTest(cap=cap), patch.object(PrismLink, 'exchange', exchange):
                link = PrismLink('192.0.2.10', 'a' * 32)
                try:
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                    self.assertIn('\tV6\tIDLE\t', messages.get(timeout=2))
                    link.set_alert_pulses(True)
                    link.set_snapshot(snapshot)
                    sent = []
                    while not sent or not sent[-1].endswith(f'\t{pulse}\t1\n'):
                        sent.append(messages.get(timeout=2))
                    self.assertIn('\tCAPS NAME\n', ''.join(sent))
                    self.assertTrue(sent[-1].endswith(f'\tV6\t{state}\tN\t0\t0\tN\tnone\tkeep\t{pulse}\t1\n'))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_prism_negotiates_input_label_and_clears_it_on_answer(self):
        for cap, state in ((b'OK INPUT', 'INPUT NEEDED'), (b'ERR', 'IDLE')):
            messages = queue.Queue()

            def exchange(link, message):
                messages.put(message)
                if message.endswith('\tCAPS INPUT\n'):
                    return cap
                return b'OK V6' if message.endswith('\tCAPS\n') else b'OK'

            with self.subTest(cap=cap), patch.object(PrismLink, 'exchange', exchange):
                link = PrismLink('192.0.2.10', 'a' * 32)
                model = Model()
                try:
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                    self.assertIn('\tV6\tIDLE\t', messages.get(timeout=2))
                    model.codex_event('QuestionOpened', 'watched', 'first')
                    link.set_snapshot(display_snapshot(model, False))
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS INPUT\n'))
                    self.assertTrue(messages.get(timeout=2).endswith(f'\tV6\t{state}\tN\t0\t0\tN\tnone\tkeep\t0\t1\n'))
                    model.codex_event('QuestionResolved', 'watched', 'first')
                    link.set_snapshot(display_snapshot(model, False))
                    self.assertTrue(messages.get(timeout=2).endswith('\tV6\tIDLE\tN\t0\t0\tN\tnone\tkeep\t0\t0\n'))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_prism_negotiates_calendar_label_and_preserves_count_on_older_firmware(self):
        model = Model()
        model.test_calendar()
        snapshot = display_snapshot(model, False)
        self.assertEqual(snapshot, ("CALENDAR TEST", "N", 0, 0, 1, 0))
        for caps, expected in ((b"OK CALENDAR", "CALENDAR TEST"), (b"ERR", "IDLE")):
            messages = queue.Queue()

            def exchange(link, message):
                messages.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS CALENDAR\n"):
                    return caps
                return b"OK"

            with self.subTest(caps=caps), patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.10", "a" * 32)
                try:
                    self.assertTrue(messages.get(timeout=2).endswith("\tCAPS\n"))
                    self.assertIn("\tV6\tIDLE\t", messages.get(timeout=2))
                    link.set_snapshot(snapshot)
                    self.assertTrue(messages.get(timeout=2).endswith("\tCAPS CALENDAR\n"))
                    self.assertTrue(messages.get(timeout=2).endswith(f"\tV6\t{expected}\tN\t0\t0\tN\tnone\tkeep\t0\t1\n"))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_prism_negotiates_usage_label_and_sends_animation_only_when_supported(self):
        for caps, state, animate in ((b"OK USAGE", "USAGE OUT TEST", 1), (b"ERR", "IDLE", 0)):
            messages = queue.Queue()

            def exchange(link, message):
                messages.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS USAGE\n"):
                    return caps
                if message.endswith("\tCAPS LOOP\n"):
                    return b"ERR"
                return b"OK"

            with self.subTest(caps=caps), patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.10", "a" * 32)
                try:
                    messages.get(timeout=2)
                    messages.get(timeout=2)
                    model = Model()
                    model.codex_usage = UsageReading("exhausted", simulated=True)
                    with link.lock:
                        link.usage_animation = True
                    link.set_snapshot(display_snapshot(model, False))
                    self.assertTrue(messages.get(timeout=2).endswith("\tCAPS LOOP\n"))
                    message = messages.get(timeout=2)
                    if "\tV6\tIDLE\t" in message:
                        message = messages.get(timeout=2)
                    self.assertTrue(message.endswith("\tCAPS USAGE\n"))
                    self.assertTrue(messages.get(timeout=2).endswith(
                        f"\tV6\t{state}\tN\t0\t0\tN\tnone\tkeep\t{animate}\t0\n"))
                    link.set_usage_animation(False)
                    self.assertTrue(messages.get(timeout=2).endswith(
                        f"\tV6\t{state}\tN\t0\t0\tN\tnone\tkeep\t0\t0\n"))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_low_working_artwork_uses_the_capability_and_keeps_working_on_older_firmware(self):
        for capability, state in ((b"OK LOW", "WORKING / USAGE LOW"), (b"ERR", "CODEX WORKING")):
            sent = queue.Queue()

            def exchange(link, message):
                sent.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS LOW\n"):
                    return capability
                if message.endswith("\tCAPS CODEX\n"):
                    return b"OK CODEX"
                return b"OK"

            with self.subTest(capability=capability), patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.10", "a" * 32)
                try:
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS\n"))
                    self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                    link.set_snapshot(("WORKING / USAGE LOW", "N", 0, 0, 0, 0))
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS LOW\n"))
                    if capability == b"ERR":
                        self.assertTrue(sent.get(timeout=2).endswith("\tCAPS CODEX\n"))
                    self.assertIn(f"\tV6\t{state}\t", sent.get(timeout=2))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_recovery_animation_falls_back_to_idle_on_older_prisms(self):
        for capability, state in ((b"OK RECOVERY", "RECOVERY TEST"), (b"ERR", "IDLE")):
            sent = queue.Queue()

            def exchange(link, message):
                sent.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS RECOVERY\n"):
                    return capability
                if message.endswith("\tCAPS LOOP\n"):
                    return b"ERR"
                return b"OK"

            with self.subTest(capability=capability), patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.10", "a" * 32)
                try:
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS\n"))
                    self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                    with link.lock:
                        link.usage_animation = True
                    link.set_snapshot(("RECOVERY TEST", "N", 0, 0, 0, 0))
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS LOOP\n"))
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS RECOVERY\n"))
                    message = sent.get(timeout=2)
                    self.assertIn(f"\tV6\t{state}\t", message)
                    self.assertTrue(message.endswith("\t1\t0\n" if state == "RECOVERY TEST" else "\t0\t0\n"))
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_status_loop_has_its_own_bit_and_can_be_disabled(self):
        sent = queue.Queue()

        def exchange(link, message):
            sent.put(message)
            if message.endswith("\tCAPS\n"):
                return b"OK V6"
            if message.endswith("\tCAPS LOOP\n"):
                return b"OK V11"
            return b"OK"

        with patch.object(PrismLink, "exchange", exchange):
            link = PrismLink("192.0.2.10", "a" * 32)
            try:
                self.assertTrue(sent.get(timeout=2).endswith("\tCAPS\n"))
                self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                link.set_usage_animation(True)
                self.assertTrue(sent.get(timeout=2).endswith("\tCAPS LOOP\n"))
                motion = sent.get(timeout=2).strip().split("\t")
                self.assertEqual(motion[1], "V11")
                self.assertEqual((motion[9], motion[-1]), ("0", "1"))
                with link.lock:
                    link.alert_pulses = True
                link.set_snapshot(("NAME TEST", "N", 0, 0, 3, 2), load_flags=6)
                motion = sent.get(timeout=2).strip().split("\t")
                self.assertEqual(motion[9:12], ["1", "3", "2"])
                self.assertEqual(motion[-2:], ["6", "1"])
                link.set_usage_animation(False)
                still = sent.get(timeout=2).strip().split("\t")
                self.assertEqual(still[:-1], motion[:-1])
                self.assertEqual(still[-1], "0")
            finally:
                link.close()
                link.thread.join(timeout=2)

    def test_comfyui_queue_preserves_alert_count_and_clears_with_v12(self):
        for capability in (b"OK V12", b"ERR"):
            sent = queue.Queue()

            def exchange(link, message):
                sent.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS COMFY\n"):
                    return capability
                return b"OK"

            with self.subTest(capability=capability), patch.object(PrismLink, "exchange", exchange):
                link = PrismLink("192.0.2.10", "a" * 32)
                try:
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS\n"))
                    self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                    link.set_snapshot(("COMFYUI WORKING", "N", 0, 0, 0, 0), queued_jobs=3)
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS COMFY\n"))
                    working = sent.get(timeout=2).strip().split("\t")
                    if capability == b"ERR":
                        self.assertEqual(working[1:3], ["V6", "WORKING TEST"])
                        continue
                    self.assertEqual(working[1:3], ["V12", "COMFYUI WORKING"])
                    self.assertEqual(working[-3:], ["0", "0", "3"])
                    link.set_snapshot(("NAME TEST", "N", 0, 0, 2, 1), queued_jobs=3)
                    foreground = sent.get(timeout=2).strip().split("\t")
                    self.assertEqual((foreground[2], foreground[10:12], foreground[-1]), ("NAME TEST", ["2", "1"], "3"))
                    link.set_snapshot(("NAME TEST", "N", 0, 0, 2, 1))
                    cleared = sent.get(timeout=2).strip().split("\t")
                    self.assertEqual(cleared[:-1], foreground[:-1])
                    self.assertEqual(cleared[-1], "0")
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_timer_snapshot_survives_overlapping_attention(self):
        now = [100.0]
        model = Model(clock=lambda: now[0])
        model.configure_timer('test', 1, 'down')
        self.assertEqual(display_snapshot(model, False), ('IDLE', 'N', 0, 0, 0, 0))
        model.start_timer()
        now[0] += 15
        self.assertEqual(display_snapshot(model, True), ('TIMER RUNNING', 'RD', 45, 750, 0, 0))
        model.test_name()
        model.test_name()
        self.assertEqual(display_snapshot(model, True), ('NAME TEST', 'RD', 45, 750, 1, 0))
        model.update_session('demo', 'Demo', 1, 'approval')
        model.pause_timer()
        now[0] += 10
        self.assertEqual(display_snapshot(model, True), ('NAME TEST', 'PD', 45, 750, 2, 0))
        model.acknowledge('demo:name')
        self.assertEqual(display_snapshot(model, True), ('INPUT TEST', 'PD', 45, 750, 1, 0))

    def test_countdown_negotiates_v9_and_reconciles_the_same_run(self):
        for version, capability in (("V9", b"OK V9"), ("V6", b"ERR")):
            sent = queue.Queue()

            def exchange(link, message):
                sent.put(message)
                if message.endswith("\tCAPS\n"):
                    return b"OK V6"
                if message.endswith("\tCAPS TIMER\n"):
                    return capability
                if "\tV9\tTIMER RUNNING\tRD\t" in message:
                    return b"OK DONE"
                return b"OK"

            with self.subTest(version=version), patch.object(PrismLink, "exchange", exchange), \
                    patch("deskbuddy.prism.elapsed_time", return_value=140.0):
                link = PrismLink("192.0.2.10", "a" * 32)
                run = "c" * 16
                try:
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS\n"))
                    self.assertIn("\tV6\tIDLE\t", sent.get(timeout=2))
                    link.set_snapshot(("TIMER RUNNING", "RD", 30, 500, 0, 0),
                                      countdown=(run, 160.5, 60_000))
                    self.assertTrue(sent.get(timeout=2).endswith("\tCAPS TIMER\n"))
                    start = sent.get(timeout=2)
                    self.assertIn(f"\t{version}\tTIMER RUNNING\tRD\t", start)
                    if version == "V9":
                        self.assertTrue(start.endswith(f"\t{run}\t20500\t60000\t0\n"))
                        link.set_snapshot(("TIMER DONE", "F", 0, 0, 1, 0))
                        final = sent.get(timeout=2)
                        self.assertIn("\tV9\tTIMER DONE\tF\t", final)
                        self.assertTrue(final.endswith("\t-\t0\t0\t0\n"))
                        self.assertEqual(link.take_finished_countdown(), run)
                        self.assertIsNone(link.take_finished_countdown())
                    else:
                        self.assertNotIn(run, start)
                        self.assertIn("newer prism firmware", link.countdown_status())
                finally:
                    link.close()
                    link.thread.join(timeout=2)

    def test_countup_and_finished_snapshots(self):
        now = [20.0]
        model = Model(clock=lambda: now[0])
        model.configure_timer('test', 1, 'up')
        model.start_timer()
        now[0] += 75
        self.assertEqual(display_snapshot(model, True), ('TIMER RUNNING', 'RU', 75, 1000, 0, 0))
        model.reset_timer()
        model.configure_timer('test', 1, 'down')
        model.start_timer()
        now[0] += 60
        model.tick()
        self.assertEqual(display_snapshot(model, True), ('TIMER DONE', 'F', 0, 0, 1, 0))

    def test_timer_snapshot_tracks_elapsed_time_during_wall_clock_changes(self):
        wall, elapsed = [1000.0], [50.0]
        model = Model(clock=lambda: wall[0], timer_clock=lambda: elapsed[0])
        model.configure_timer('test', 1, 'down')
        model.start_timer()
        wall[0] += 3600
        elapsed[0] += 15
        self.assertEqual(display_snapshot(model, True), ('TIMER RUNNING', 'RD', 45, 750, 0, 0))
        wall[0] -= 7200
        elapsed[0] += 45
        self.assertTrue(model.tick())
        self.assertEqual(display_snapshot(model, True), ('TIMER DONE', 'F', 0, 0, 1, 0))

    def test_prism_count_bounds(self):
        now = [0.0]
        model = Model(clock=lambda: now[0])
        for i in range(103):
            model.notify(f'notice:{i}', 'reply', 'Ready', '', simulated=True)
        self.assertEqual(display_snapshot(model, False), ('REPLY TEST', 'N', 0, 0, 100, 0))
        now[0] += 15
        self.assertEqual(display_snapshot(model, False), ('IDLE', 'N', 0, 0, 100, 100))

    def test_link_switches_between_unconfigured_scheduled_and_manual_protocol(self):
        messages = queue.Queue()
        class Connection:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def settimeout(self, value): pass
            def sendall(self, value):
                self.response = b'ERR\n' if value.endswith(b'\tCAPS\n') else b'OK\n'
                messages.put(value.decode('ascii'))
            def recv(self, size): return self.response
        with patch('deskbuddy.prism.socket.create_connection', return_value=Connection()):
            link = PrismLink('192.0.2.10', 'a' * 32)
            try:
                self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                self.assertIn('\tV2\t', messages.get(timeout=2))
                link.set_schedule(0, '20261126_night')
                self.assertTrue(messages.get(timeout=2).endswith('\t0\t20261126_night\n'))
                link.set_schedule(None, None)
                self.assertTrue(messages.get(timeout=2).endswith('\tM\tmanual\n'))
                # Repeated disabled updates must not revert to V2.
                link.set_schedule(None, None)
                link.set_snapshot(('TIMER RUNNING', 'RD', 20, 200))
                self.assertTrue(messages.get(timeout=2).endswith('\tM\tmanual\n'))
                for bad in ((-1, 'slot'), (101, 'slot'), (True, 'slot'), (10, 'bad\tslot'), (10, 'x' * 33)):
                    with self.subTest(bad=bad), self.assertRaises(ValueError):
                        link.set_schedule(*bad)
            finally:
                link.close()
                link.thread.join(timeout=2)

    def test_exchange_requires_a_complete_acknowledgement_line(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        link = SimpleNamespace(host="192.0.2.10")
        with patch("deskbuddy.prism.socket.create_connection", return_value=connection):
            connection.recv.side_effect = [b"O", b"K\r", b"\n"]
            self.assertEqual(PrismLink.exchange(link, "fixture\n"), b"OK")
            connection.recv.side_effect = [b"OK", b""]
            with self.assertRaisesRegex(OSError, "incomplete prism response"):
                PrismLink.exchange(link, "fixture\n")

    def test_reconnect_waits_and_replays_latest_state_and_manual_brightness(self):
        messages = queue.Queue()
        retry = queue.Queue()
        offline = Event()
        retry_ready = Event()

        class Connection:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def settimeout(self, value): pass
            def sendall(self, value):
                self.response = b'ERR\n' if value.endswith(b'\tCAPS\n') else b'OK\n'
                messages.put(value.decode('ascii'))
            def recv(self, size): return self.response

        def connect(*args, **kwargs):
            if offline.is_set():
                raise socket.timeout('offline')
            return Connection()

        def wait_for_retry(seconds):
            retry.put(seconds)
            retry_ready.wait(timeout=3)
            return link.stop_event.is_set()

        with patch('deskbuddy.prism.socket.create_connection', side_effect=connect) as connection:
            link = PrismLink('192.0.2.10', 'a' * 32)
            try:
                self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                self.assertIn('\tV2\tIDLE\t', messages.get(timeout=2))
                with patch.object(link.stop_event, 'wait', side_effect=wait_for_retry):
                    offline.set()
                    link.set_snapshot(('TIMER RUNNING', 'RD', 20, 200))
                    self.assertEqual(retry.get(timeout=2), LINK_INTERVAL_SECONDS)
                    self.assertEqual(link.status, 'Disconnected; retrying')
                    attempt_count = connection.call_count
                    link.set_snapshot(('TIMER RUNNING', 'RD', 19, 190))
                    link.set_schedule(None, None, force_clear=True)
                    link.set_snapshot(('TIMER DONE', 'F', 0, 0))
                    self.assertTrue(link.wake.is_set())
                    self.assertEqual(connection.call_count, attempt_count)
                    offline.clear()
                    retry_ready.set()
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                    self.assertTrue(messages.get(timeout=2).endswith('\tV3\tTIMER DONE\tF\t0\t0\tM\tmanual\n'))
            finally:
                link.close()
                retry_ready.set()
                link.thread.join(timeout=2)

    def test_symbol_mode_preserves_schedule_and_can_return_to_character(self):
        messages = queue.Queue()
        class Connection:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def settimeout(self, value): pass
            def sendall(self, value):
                self.response = b'ERR\n' if value.endswith(b'\tCAPS\n') else b'OK\n'
                messages.put(value.decode('ascii'))
            def recv(self, size): return self.response
        with patch('deskbuddy.prism.socket.create_connection', return_value=Connection()):
            link = PrismLink('192.0.2.10', 'a' * 32)
            try:
                self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                self.assertIn('\tV2\t', messages.get(timeout=2))
                link.set_display_mode('symbol')
                self.assertTrue(messages.get(timeout=2).endswith('\tN\tnone\tsymbol\n'))
                link.set_schedule(20, 'night_slot')
                self.assertTrue(messages.get(timeout=2).endswith('\t20\tnight_slot\tsymbol\n'))
                link.set_snapshot(('NAME TEST', 'RD', 42, 700))
                self.assertIn('\tV4\tNAME TEST\tRD\t42\t700\t', messages.get(timeout=2))
                link.set_alert_pulses(True)
                pulse = messages.get(timeout=2)
                self.assertIn('\tV5\tNAME TEST\tRD\t42\t700\t', pulse)
                self.assertTrue(pulse.endswith('\t20\tnight_slot\tsymbol\n'))
                link.set_snapshot(('INPUT TEST', 'RD', 42, 700))
                self.assertIn('\tV4\tINPUT TEST\t', messages.get(timeout=2))
                link.set_display_mode('character')
                self.assertTrue(messages.get(timeout=2).endswith('\t20\tnight_slot\tcharacter\n'))
                with self.assertRaises(ValueError):
                    link.set_display_mode('unknown')
            finally:
                link.close()
                link.thread.join(timeout=2)

    def test_count_protocol_preserves_settings_and_sends_count_only_changes(self):
        messages = queue.Queue()

        def exchange(link, message):
            messages.put(message)
            return b'OK V6' if message.endswith('\tCAPS\n') else b'OK'

        with patch.object(PrismLink, 'exchange', exchange):
            link = PrismLink('192.0.2.10', 'a' * 32)
            try:
                self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                self.assertTrue(messages.get(timeout=2).endswith('\tV6\tIDLE\tN\t0\t0\tN\tnone\tkeep\t0\t0\n'))
                link.set_schedule(20, 'night_slot')
                self.assertTrue(messages.get(timeout=2).endswith('\t20\tnight_slot\tkeep\t0\t0\n'))
                link.set_display_mode('symbol')
                self.assertTrue(messages.get(timeout=2).endswith('\t20\tnight_slot\tsymbol\t0\t0\n'))
                link.set_alert_pulses(True)
                messages.get(timeout=2)
                link.set_snapshot(('NAME TEST', 'PD', 42, 700, 2))
                self.assertTrue(messages.get(timeout=2).endswith('\tV6\tNAME TEST\tPD\t42\t700\t20\tnight_slot\tsymbol\t1\t2\n'))
                link.set_snapshot(('NAME TEST', 'PD', 42, 700, 3))
                self.assertTrue(messages.get(timeout=2).endswith('\t20\tnight_slot\tsymbol\t1\t3\n'))
                link.set_snapshot(('INPUT TEST', 'PD', 42, 700, 0))
                self.assertTrue(messages.get(timeout=2).endswith('\tV6\tINPUT TEST\tPD\t42\t700\t20\tnight_slot\tsymbol\t0\t0\n'))
            finally:
                link.close()
                link.thread.join(timeout=2)

    def test_badge_negotiation_and_clearing_preserve_legacy_firmware(self):
        for badge_cap in (b'OK V7', b'ERR'):
            messages = queue.Queue()

            def exchange(link, message):
                messages.put(message)
                if message.endswith('\tCAPS BADGE\n'):
                    return badge_cap
                if message.endswith('\tCAPS\n'):
                    return b'OK V6'
                return b'OK'

            with self.subTest(badge_cap=badge_cap), patch.object(PrismLink, 'exchange', exchange):
                link = PrismLink('192.0.2.10', 'a' * 32)
                try:
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                    self.assertIn('\tV6\tIDLE\t', messages.get(timeout=2))
                    link.set_snapshot(('WORKING TEST', 'RD', 10, 200, 2, 2))
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS BADGE\n'))
                    version = 'V7' if badge_cap == b'OK V7' else 'V6'
                    suffix = '\t2' if version == 'V7' else ''
                    self.assertTrue(messages.get(timeout=2).endswith(
                        f'\t{version}\tWORKING TEST\tRD\t10\t200\tN\tnone\tkeep\t0\t2{suffix}\n'))
                    link.set_snapshot(('WORKING TEST', 'RD', 9, 180, 0, 0))
                    cleared = '\t0' if version == 'V7' else ''
                    self.assertTrue(messages.get(timeout=2).endswith(f'\tkeep\t0\t0{cleared}\n'))
                finally:
                    link.close()
                    link.thread.join(timeout=2)


    def test_idle_sleep_combines_with_brightness_and_falls_back_on_old_firmware(self):
        for sleep_cap in (b'OK V8', b'ERR'):
            messages = queue.Queue()

            def exchange(link, message):
                messages.put(message)
                if message.endswith('\tCAPS SLEEP\n'):
                    return sleep_cap
                if message.endswith('\tCAPS\n'):
                    return b'OK V6'
                return b'OK'

            with self.subTest(sleep_cap=sleep_cap), patch.object(PrismLink, 'exchange', exchange):
                link = PrismLink('192.0.2.10', 'a' * 32)
                try:
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS\n'))
                    self.assertIn('\tV6\tIDLE\t', messages.get(timeout=2))
                    link.set_schedule(0, 'night')
                    self.assertTrue(messages.get(timeout=2).endswith('\t0\tnight\tkeep\t0\t0\n'))
                    link.set_idle_sleep(5)
                    self.assertTrue(messages.get(timeout=2).endswith('\tCAPS SLEEP\n'))
                    setting = messages.get(timeout=2)
                    if sleep_cap == b'OK V8':
                        self.assertIn('\tV8\tIDLE\t', setting)
                        self.assertTrue(setting.endswith('\t0\tnight\tkeep\t0\t0\t0\t5\n'))
                        link.set_snapshot(('IDLE', 'N', 0, 0, 2, 2))
                        self.assertTrue(messages.get(timeout=2).endswith('\t0\tnight\tkeep\t0\t2\t2\t5\n'))
                        link.set_snapshot(('INPUT TEST', 'N', 0, 0, 2, 1))
                        self.assertTrue(messages.get(timeout=2).endswith('\t0\tnight\tkeep\t0\t2\t1\t0\n'))
                        link.set_snapshot(('IDLE', 'N', 0, 0, 1, 1))
                        self.assertTrue(messages.get(timeout=2).endswith('\t0\tnight\tkeep\t0\t1\t1\t5\n'))
                        link.set_snapshot(('IDLE', 'N', 0, 0, 0, 0))
                        self.assertTrue(messages.get(timeout=2).endswith('\t0\tnight\tkeep\t0\t0\t0\t5\n'))
                    else:
                        self.assertIn('\tV6\tIDLE\t', setting)
                        self.assertTrue(setting.endswith('\t0\tnight\tkeep\t0\t0\n'))
                        self.assertFalse(link.idle_sleep_supported)
                    link.set_idle_sleep(0)
                    cleared = messages.get(timeout=2)
                    self.assertIn('\t0\tnight\tkeep\t', cleared)
                    self.assertTrue(cleared.endswith('\t0\t0\t0\t0\n' if sleep_cap == b'OK V8' else '\t0\t0\n'))
                    with self.assertRaises(ValueError):
                        link.set_idle_sleep(1441)
                finally:
                    link.close()
                    link.thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
