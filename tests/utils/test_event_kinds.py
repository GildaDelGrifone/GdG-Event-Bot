import unittest
from datetime import datetime

from utils.event_kinds import end_date_tuple, event_end_datetime, event_last_day, is_multi_day, is_reminder, runs_on

ONE_DAY = {"kind": "reminder", "date": "Venerdì 25-12-2026 20:45", "normalized_date": "25-12-2026"}
WEEKEND = {"kind": "reminder", "date": "Sabato 12-12-2026 10:00", "normalized_date": "12-12-2026",
           "end_date": "Lunedì 14-12-2026", "normalized_end_date": "14-12-2026"}
TABLE = {"date": "Venerdì 04-09-2026 21:00", "normalized_date": "04-09-2026"}


class TestEventKinds(unittest.TestCase):
    def test_is_reminder(self):
        self.assertTrue(is_reminder(ONE_DAY))
        self.assertFalse(is_reminder(TABLE))
        self.assertFalse(is_reminder({"kind": "event"}))
        self.assertFalse(is_reminder(None))

    def test_last_day(self):
        self.assertEqual(event_last_day(WEEKEND), (2026, 12, 14))
        self.assertEqual(event_last_day(ONE_DAY), (2026, 12, 25))
        self.assertEqual(event_last_day(TABLE), (2026, 9, 4))
        self.assertIsNone(event_last_day({"kind": "reminder"}))

    def test_end_dates_are_ignored_on_play_events_and_when_not_after_the_start(self):
        self.assertIsNone(end_date_tuple({**TABLE, "normalized_end_date": "06-09-2026"}))
        self.assertFalse(is_multi_day({**WEEKEND, "normalized_end_date": "12-12-2026", "end_date": None}))
        self.assertTrue(is_multi_day(WEEKEND))

    def test_runs_on(self):
        self.assertTrue(runs_on(WEEKEND, (2026, 12, 13)))
        self.assertTrue(runs_on(WEEKEND, (2026, 12, 14)))
        self.assertFalse(runs_on(WEEKEND, (2026, 12, 15)))
        self.assertTrue(runs_on(TABLE, (2026, 9, 4)))
        self.assertFalse(runs_on(TABLE, (2026, 9, 5)))

    def test_end_datetime(self):
        start = datetime(2026, 12, 12, 10, 0)
        # no end time written: the start's time on the last day, plus the default length
        self.assertEqual(event_end_datetime(WEEKEND, start, 4), datetime(2026, 12, 14, 14, 0))
        with_time = {**WEEKEND, "end_date": "Lunedì 14-12-2026 18:30"}
        self.assertEqual(event_end_datetime(with_time, start, 4), datetime(2026, 12, 14, 18, 30))
        self.assertEqual(event_end_datetime(ONE_DAY, datetime(2026, 12, 25, 20, 45), 4), datetime(2026, 12, 26, 0, 45))


if __name__ == "__main__":
    unittest.main()
