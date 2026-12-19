import unittest
from datetime import datetime, timezone
from zhigeng.schedule import due_slot, next_run, SHANGHAI


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.settings = {"morning_time": "08:00", "evening_time": "20:00", "schedule_enabled": True}

    def dt(self, h, m=0, day=27):
        return datetime(2026, 11, day, h, m, tzinfo=SHANGHAI)

    def test_two_slots_and_no_early_push(self):
        self.assertIsNone(due_slot(self.dt(7, 59), self.settings, set()))
        self.assertEqual(due_slot(self.dt(8), self.settings, set()), "2026-11-27:morning")
        self.assertEqual(due_slot(self.dt(20), self.settings, set()), "2026-11-27:evening")

    def test_restart_deduplicates_and_evening_skips_missed_morning(self):
        self.assertIsNone(due_slot(self.dt(9), self.settings, {"2026-11-27:morning"}))
        self.assertEqual(due_slot(self.dt(21), self.settings, set()), "2026-11-27:evening")
        self.assertIsNone(due_slot(self.dt(21), self.settings, {"2026-11-27:evening"}))

    def test_does_not_replay_yesterday(self):
        self.assertIsNone(due_slot(self.dt(1, day=28), self.settings, set()))
        self.assertEqual(next_run(self.dt(21), self.settings), self.dt(8, day=28))

    def test_timezone_is_not_host_local(self):
        utc = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(due_slot(utc, self.settings, set()), "2026-11-27:morning")

    def test_custom_times_and_disabled(self):
        self.settings.update(morning_time="09:30", evening_time="19:15")
        self.assertIsNone(due_slot(self.dt(9, 29), self.settings, set()))
        self.assertEqual(next_run(self.dt(9, 30), self.settings), self.dt(19, 15))
        self.settings["schedule_enabled"] = False
        self.assertIsNone(due_slot(self.dt(22), self.settings, set()))
        self.assertIsNone(next_run(self.dt(22), self.settings))


if __name__ == "__main__":
    unittest.main()
