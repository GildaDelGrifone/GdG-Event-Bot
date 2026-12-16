import json
import unittest
from datetime import date
from unittest.mock import patch

from core.ai_parser import GeminiQuotaError
from core.reminder_parser import build_reminder_data, parse_reminder_message

TEXT = '🎄 NATALE IN GILDA!\nVenerdì 25 dicembre dalle 20:45\nInfo nel <a href="https://t.me/+abc">topic</a>.'


def gemini(**answer):
    return patch("core.reminder_parser.generate_text", return_value=json.dumps(answer))


class TestParseReminderMessage(unittest.TestCase):
    def test_reads_gemini_json(self):
        with gemini(title="Natale in Gilda!", start_date="25-12-2026", start_time="20:45", end_date=None,
                    end_time="null") as generate:
            parsed = parse_reminder_message(TEXT, today=date(2026, 12, 16))
        self.assertEqual(parsed, {"title": "Natale in Gilda!", "start_date": "25-12-2026", "start_time": "20:45",
                                  "end_date": None, "end_time": None})
        self.assertIn("16-12-2026", generate.call_args.args[0])

    def test_unreadable_answer_gives_none(self):
        with patch("core.reminder_parser.generate_text", return_value="not json"):
            self.assertIsNone(parse_reminder_message(TEXT))

    def test_quota_error_is_raised(self):
        with patch("core.reminder_parser.generate_text", side_effect=GeminiQuotaError("429")):
            with self.assertRaises(GeminiQuotaError):
                parse_reminder_message(TEXT)


class TestBuildReminderData(unittest.TestCase):
    PARSED = {"title": "Natale in Gilda!", "start_date": "25-12-2026", "start_time": "20:45",
              "end_date": None, "end_time": None}

    def test_one_day_reminder_keeps_the_text_and_its_links(self):
        data = build_reminder_data(TEXT, self.PARSED)
        self.assertEqual(data["kind"], "reminder")
        self.assertEqual(data["title"], "Natale in Gilda!")
        self.assertEqual(data["date"], "Venerdì 25-12-2026 20:45")
        self.assertEqual(data["normalized_date"], "25-12-2026")
        self.assertIsNone(data["end_date"])
        self.assertIsNone(data["max_seats"])
        self.assertEqual((data["system"], data["host"]), ("", ""))
        self.assertIn('<a href="https://t.me/+abc">topic</a>', data["description"])

    def test_range_from_gemini(self):
        data = build_reminder_data(TEXT, {**self.PARSED, "start_date": "12-12-2026", "start_time": None,
                                          "end_date": "14-12-2026", "end_time": "18:00"})
        self.assertEqual(data["date"], "Sabato 12-12-2026")
        self.assertEqual(data["end_date"], "Lunedì 14-12-2026 18:00")
        self.assertEqual(data["normalized_end_date"], "14-12-2026")

    def test_typed_dates_win_and_drop_geminis_end(self):
        parsed = {**self.PARSED, "end_date": "27-12-2026"}
        data = build_reminder_data(TEXT, parsed, override_start="24-12-2026 21:00")
        self.assertEqual(data["date"], "Giovedì 24-12-2026 21:00")
        self.assertIsNone(data["end_date"])
        data = build_reminder_data(TEXT, parsed, override_start="24-12-2026", override_end="26-12-2026")
        self.assertEqual(data["normalized_end_date"], "26-12-2026")

    def test_end_not_after_the_start_is_dropped(self):
        data = build_reminder_data(TEXT, {**self.PARSED, "end_date": "25-12-2026", "end_time": "23:00"})
        self.assertIsNone(data["normalized_end_date"])

    def test_no_date_gives_none(self):
        self.assertIsNone(build_reminder_data(TEXT, {**self.PARSED, "start_date": None}))
        self.assertIsNone(build_reminder_data(TEXT, None))

    def test_title_falls_back_to_the_first_line(self):
        data = build_reminder_data(TEXT, None, override_start="25-12-2026")
        self.assertEqual(data["title"], "🎄 NATALE IN GILDA!")


if __name__ == "__main__":
    unittest.main()
