import json
from pathlib import Path
import tempfile
import unittest

from deskbuddy.model import Model, load_state, save_state


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.model = Model(self.clock)

    def start(self, minutes=1, mode="down"):
        self.model.configure_timer("Focus", minutes, mode)
        self.model.start_timer()

    def test_motion_defaults_on_and_keeps_a_saved_reduced_motion_choice(self):
        self.assertFalse(self.model.reduced_motion)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            self.assertFalse(load_state(path).reduced_motion)
            older = self.model.snapshot()
            del older['reduced_motion']
            save_state(path, self.model, snapshot=older)
            self.assertFalse(load_state(path).reduced_motion)
            self.model.reduced_motion = True
            save_state(path, self.model)
            self.assertTrue(load_state(path).reduced_motion)

    def test_pause_resume_excludes_paused_time(self):
        self.start()
        self.clock.now += 15
        self.model.pause_timer()
        self.clock.now += 100
        self.assertEqual(self.model.timer.reading(self.clock()), 45)
        self.model.start_timer()
        self.clock.now += 20
        self.assertEqual(self.model.timer.reading(self.clock()), 25)

    def test_expiration_after_sleep_creates_only_one_persistent_notice(self):
        self.start()
        self.clock.now += 10000
        self.assertTrue(self.model.tick())
        for _ in range(3):
            self.assertFalse(self.model.tick())
        self.assertEqual(len(self.model.alerts), 1)
        self.assertTrue(self.model.timer.finished)
        self.assertFalse(self.model.timer.running)

    def test_count_up_passes_reference_duration_without_finishing(self):
        self.start(mode="up")
        self.clock.now += 150
        self.model.tick()
        self.assertEqual(self.model.timer.reading(self.clock()), 150)
        self.assertFalse(self.model.timer.finished)
        self.assertEqual(self.model.alerts, [])

    def test_running_timers_ignore_forward_and_backward_wall_clock_changes(self):
        for mode, first, second in (("down", 50, 30), ("up", 10, 30)):
            with self.subTest(mode=mode):
                elapsed = Clock()
                self.model = Model(self.clock, timer_clock=elapsed)
                self.start(mode=mode)
                self.clock.now += 3600
                elapsed.now += 10
                self.assertFalse(self.model.tick())
                self.assertEqual(self.model.timer_reading(), first)
                self.clock.now -= 7200
                elapsed.now += 20
                self.assertFalse(self.model.tick())
                self.assertEqual(self.model.timer_reading(), second)

    def test_pause_after_elapsed_clock_jump_finishes_only_once(self):
        elapsed = Clock()
        self.model = Model(self.clock, timer_clock=elapsed)
        self.start()
        elapsed.now += 90
        self.model.pause_timer()
        self.assertEqual(self.model.timer_reading(), 0)
        self.assertTrue(self.model.timer.finished)
        self.assertFalse(self.model.tick())
        self.assertEqual([alert.key for alert in self.model.alerts], ["timer:finished"])

    def test_overlapping_alerts_reveal_next_without_losing_timer(self):
        self.start()
        self.model.update_session("coding", "Coding", 1, "approval")
        self.clock.now += 61
        self.model.tick()
        self.model.test_name()
        self.assertEqual([a.kind for a in self.model.queue()], ["timer", "name", "input"])
        self.model.acknowledge(self.model.queue()[0].key)
        self.assertEqual(self.model.queue()[0].kind, "name")
        self.model.acknowledge("demo:name")
        self.assertEqual(self.model.queue()[0].kind, "input")
        self.assertEqual(self.model.sessions["coding"].status, "approval")

    def test_calendar_is_top_priority_in_arrival_order(self):
        self.start()
        self.model.update_session("coding", "Coding", 1, "approval")
        self.model.notify("reply", "reply", "Reply ready", "")
        self.model.test_calendar()
        self.assertEqual(self.model.attention().foreground.key, "demo:calendar")
        self.assertEqual(self.model.mood(), "attention")
        self.clock.now += 61
        self.model.tick()
        self.model.test_name()
        self.assertEqual([a.kind for a in self.model.queue()], ["calendar", "timer", "name", "input", "reply"])
        self.assertTrue(self.model.acknowledge("demo:calendar"))
        self.assertEqual(self.model.attention().foreground.key, "timer:finished")
        self.model.test_calendar()
        self.model.clear_simulations()
        self.assertEqual(self.model.attention().foreground.key, "timer:finished")
        self.assertNotIn("calendar", [a.kind for a in self.model.queue()])

    def test_prism_pulses_are_opt_in_and_persist(self):
        older_state = self.model.snapshot()
        del older_state["prism_pulses"]
        self.assertFalse(Model.restore(older_state).prism_pulses)
        self.model.prism_pulses = True
        self.assertTrue(Model.restore(self.model.snapshot()).prism_pulses)

    def test_prism_idle_sleep_is_opt_in_and_preserves_timeout(self):
        old_state = self.model.snapshot()
        del old_state["prism_idle_sleep"], old_state["prism_idle_minutes"]
        restored = Model.restore(old_state, self.clock)
        self.assertFalse(restored.prism_idle_sleep)
        self.assertEqual(restored.prism_idle_minutes, 5)
        self.model.prism_idle_sleep = True
        self.model.prism_idle_minutes = 12
        restored = Model.restore(self.model.snapshot(), self.clock)
        self.assertTrue(restored.prism_idle_sleep)
        self.assertEqual(restored.prism_idle_minutes, 12)
        for bad in (0, -1, True, "5", 1441):
            with self.subTest(timeout=bad), self.assertRaises(ValueError):
                Model.restore({**self.model.snapshot(), "prism_idle_minutes": bad}, self.clock)

    def test_dismissing_input_does_not_approve_or_mark_session_done(self):
        self.model.update_session("coding", "Coding", 1, "approval")
        self.model.acknowledge(self.model.queue()[0].key)
        self.assertEqual(self.model.counts(), (0, 1, 0))
        self.assertEqual(self.model.mood(), "attention")

    def test_resolving_one_test_request_leaves_other_alerts_and_sessions_alone(self):
        self.model.update_session("coding", "Coding", 1, "question")
        self.model.update_session("writing", "Writing", 1, "approval")
        self.model.codex_event("Stop", "live", "original")
        self.model.acknowledge(self.model.queue()[0].key)
        self.assertEqual(set(self.model.waiting_test_inputs()), {"coding", "writing"})
        self.assertTrue(self.model.resolve_test_input("coding"))
        self.assertEqual(self.model.sessions["coding"].status, "working")
        self.assertEqual(self.model.sessions["coding"].turn, 1)
        self.assertEqual([alert.kind for alert in self.model.queue()], ["input", "reply"])
        self.assertFalse(self.model.resolve_test_input("codex:live"))
        self.assertTrue(self.model.resolve_test_input("writing"))
        self.assertEqual(self.model.counts(), (2, 0, 1))
        self.assertFalse(self.model.resolve_test_input("coding"))

    def test_stale_turn_and_duplicate_ready_do_not_recreate_unread_notice(self):
        self.model.update_session("coding", "Coding", 2, "ready")
        self.model.acknowledge(self.model.queue()[0].key)
        self.assertFalse(self.model.update_session("coding", "Coding", 2, "ready"))
        self.assertFalse(self.model.update_session("coding", "Coding", 1, "working"))
        self.assertEqual(self.model.alerts, [])
        self.assertEqual(self.model.sessions["coding"].status, "ready")

    def test_two_sessions_are_independent(self):
        self.model.update_session("coding", "Coding", 1, "ready")
        self.model.update_session("writing", "Writing", 1, "approval")
        self.model.update_session("coding", "Coding", 2, "working")
        self.assertEqual(self.model.counts(), (1, 1, 1))
        self.assertIn("Writing", self.model.queue()[0].detail)

    def test_fresh_replies_break_through_then_restore_question_and_working(self):
        self.model.update_session("coding", "Coding", 1, "working")
        self.model.update_session("writing", "Writing", 1, "question")
        self.model.notify("first", "reply", "First reply", "")
        self.assertEqual(self.model.attention().foreground.key, "first")
        self.clock.now += 6
        self.model.notify("second", "reply", "Second reply", "")
        self.assertEqual(self.model.attention().foreground.key, "second")
        self.model.test_name()
        self.assertEqual(self.model.attention().foreground.kind, "name")
        self.model.acknowledge("demo:name")
        self.assertEqual(self.model.attention().foreground.key, "second")
        self.clock.now += 9
        self.assertEqual([alert.key for alert in self.model.attention().parked_replies], ["first"])
        self.clock.now += 6
        self.assertEqual(self.model.attention().foreground.kind, "input")
        self.assertEqual([alert.key for alert in self.model.attention().parked_replies], ["first", "second"])
        self.model.update_session("writing", "Writing", 2, "working")
        self.assertIsNone(self.model.attention().foreground)
        self.assertEqual(self.model.mood(), "working")
        self.model.acknowledge("second")
        self.assertEqual([alert.key for alert in self.model.attention().parked_replies], ["first"])

    def test_dismiss_all_clears_parked_and_foreground_notices_but_retains_live_approval(self):
        self.model.codex_event("Stop", "read-chat", "turn")
        reply = self.model.alerts[0]
        reply.created -= 16
        self.model.codex_event("UserPromptSubmit", "working-chat", "active")
        self.model.codex_event("QuestionOpened", "working-chat", "question")
        self.model.codex_event("ApprovalOpened", "working-chat", None)
        self.model.test_calendar()
        self.model.test_name()
        self.model.notify("timer:finished", "timer", "Time is up", "Timer finished")

        self.assertEqual(self.model.attention().parked_replies, [reply])
        self.assertTrue(self.model.dismiss_all())
        self.assertEqual([alert.notice_type for alert in self.model.queue()], ["approval"])
        self.assertEqual(self.model.counts(), (1, 1, 0))
        self.assertFalse(self.model.dismiss_all())
        self.assertFalse(self.model.codex_event("Stop", "read-chat", "turn"))
        self.assertEqual(self.model.snapshot()["alerts"], [])

    def test_repeated_name_alerts_coalesce_until_acknowledged(self):
        for _ in range(5):
            self.model.test_name()
        self.assertEqual(len(self.model.alerts), 1)
        self.assertEqual(self.model.alerts[0].count, 5)

    def test_reset_and_clear_simulations_do_not_drop_other_alerts(self):
        self.start()
        self.clock.now += 61
        self.model.tick()
        self.model.test_name()
        self.model.clear_simulations()
        self.assertEqual(self.model.queue()[0].kind, "timer")
        self.model.test_name()
        self.model.reset_timer()
        self.assertEqual(self.model.queue()[0].kind, "name")
        self.assertEqual(self.model.timer.value, 60)

    def test_restart_recovers_overdue_running_timer_without_demo_sessions(self):
        self.start()
        self.model.update_session("coding", "Coding", 1, "working")
        self.model.test_name()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            save_state(path, self.model)
            self.clock.now += 70
            restored = load_state(path, self.clock)
            self.assertTrue(restored.timer.finished)
            self.assertEqual([a.kind for a in restored.alerts], ["timer"])
            self.assertEqual(restored.sessions, {})

    def test_prism_completion_is_for_one_persisted_countdown_run(self):
        self.start()
        initial_run = self.model.countdown_run
        restored = Model.restore(self.model.snapshot(), self.clock)
        self.assertEqual(restored.countdown_run, initial_run)
        self.assertTrue(restored.finish_countdown(initial_run))
        self.assertFalse(restored.finish_countdown(initial_run))
        self.assertFalse(restored.tick())
        self.assertEqual([(notice.key, notice.count) for notice in restored.alerts], [("timer:finished", 1)])

        self.model.pause_timer()
        self.model.start_timer()
        self.assertNotEqual(self.model.countdown_run, initial_run)
        self.assertFalse(self.model.finish_countdown(initial_run))
        self.assertTrue(self.model.timer.running)
        self.model.reset_timer()
        self.assertIsNone(self.model.countdown_run)

    def test_old_running_countdown_gains_an_identity(self):
        self.start()
        previous = self.model.snapshot()
        del previous["countdown_run"]
        restored = Model.restore(previous, self.clock)
        self.assertRegex(restored.countdown_run, r"^[0-9a-f]{16}$")
        self.assertEqual(restored.timer_reading(), self.model.timer_reading())

    def test_restart_uses_the_checkpoint_after_a_wall_clock_change(self):
        elapsed = Clock()
        self.model = Model(self.clock, timer_clock=elapsed)
        self.start()
        elapsed.now += 15
        self.clock.now += 3600
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            save_state(path, self.model)
            timer = json.loads(path.read_text(encoding="utf-8"))["timer"]
            self.assertEqual((timer["anchor"], timer["value"]), (self.clock(), 45))
            self.clock.now += 8
            elapsed.now = 1  # The OS uptime can reset after a reboot.
            restored = load_state(path, self.clock, timer_clock=elapsed)
            self.assertEqual(restored.timer_reading(), 37)
            self.clock.now -= 7200
            elapsed.now += 7
            self.assertEqual(restored.timer_reading(), 30)

    def test_legacy_running_timer_recovers_from_its_original_wall_anchor(self):
        legacy = self.model.snapshot()
        legacy["timer"].update(mode="up", value=12, anchor=980, running=True)
        elapsed = Clock()
        restored = Model.restore(legacy, self.clock, timer_clock=elapsed)
        self.assertEqual(restored.timer_reading(), 32)
        elapsed.now += 6
        self.assertEqual(restored.timer_reading(), 38)

    def test_acknowledged_completion_does_not_return_after_restart(self):
        self.start()
        self.clock.now += 61
        self.model.tick()
        self.model.acknowledge("timer:finished")
        restored = Model.restore(self.model.snapshot(), self.clock)
        self.assertTrue(restored.timer.finished)
        self.assertEqual(restored.alerts, [])

    def test_pending_completion_survives_restart(self):
        self.start()
        self.clock.now += 61
        self.model.tick()
        restored = Model.restore(self.model.snapshot(), self.clock)
        self.assertEqual(restored.queue()[0].kind, "timer")

    def test_invalid_durations_leave_existing_timer_untouched(self):
        original = self.model.timer
        for minutes in (float("nan"), float("inf"), -1, 0, 1441):
            with self.assertRaises(ValueError):
                self.model.configure_timer("Oops", minutes, "down")
            self.assertIs(self.model.timer, original)

    def test_corrupt_state_is_preserved_for_inspection(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            path.write_text("not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_state(path, self.clock)
            self.assertEqual(path.read_text(encoding="utf-8"), "not json")

    def test_invalid_saved_deadlines_are_rejected(self):
        for invalid in ("yesterday", float("nan"), True):
            data = self.model.snapshot()
            data["timer"]["anchor"] = invalid
            data["timer"]["running"] = True
            with self.assertRaises(ValueError):
                Model.restore(data, self.clock)


if __name__ == "__main__":
    unittest.main()
