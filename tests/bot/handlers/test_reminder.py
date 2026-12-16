import unittest
from unittest.mock import AsyncMock, patch

from bot.handlers.reminder import reminder_process_command, split_dates
from core.ai_parser import GeminiQuotaError
from core.db.connection import fetch_all
from tests.support.config import as_admin_chat
from tests.support.db import TempDBMixin
from tests.support.images import image_bytes
from tests.support.telegram import admin_update, make_context, make_message, telegram_photo

TEXT = "🎄 NATALE IN GILDA!\nVenerdì 25 dicembre dalle 20:45, festa per tutti."
PARSED = {"title": "Natale in Gilda!", "start_date": "25-12-2026", "start_time": "20:45", "end_date": None,
          "end_time": None}


def stored_events():
    return fetch_all("SELECT * FROM events ORDER BY id")


class TestSplitDates(unittest.TestCase):
    def test_leading_dates_and_text(self):
        self.assertEqual(split_dates("12-12-2026 10:00 14-12-2026 Testo"),
                         (["12-12-2026 10:00", "14-12-2026"], False, "Testo"))
        self.assertEqual(split_dates("oggi 21:00"), (["oggi 21:00"], False, ""))
        self.assertEqual(split_dates("Natale il 25-12-2026"), ([], False, "Natale il 25-12-2026"))
        self.assertEqual(split_dates(""), ([], False, ""))

    def test_the_signups_word_before_or_after_the_dates(self):
        self.assertEqual(split_dates("adesioni 25-12-2026 Testo"), (["25-12-2026"], True, "Testo"))
        self.assertEqual(split_dates("25-12-2026 Adesioni Testo"), (["25-12-2026"], True, "Testo"))
        self.assertEqual(split_dates("adesioni"), ([], True, ""))
        self.assertEqual(split_dates("Le adesioni sono aperte"), ([], False, "Le adesioni sono aperte"))


class TestReminderProcessCommand(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def run_command(self, update, parsed=PARSED, **patches):
        context = make_context()
        gemini = patches.pop("gemini", None) or patch("bot.handlers.reminder.parse_reminder_message", return_value=parsed)
        with as_admin_chat(DATA_DIR=self.temp_dir.name), gemini as parse, \
             patch("bot.handlers.reminder.send_admin_preview", AsyncMock(return_value=make_message(message_id=77))) as preview:
            await reminder_process_command(update, context)
        return context, parse, preview

    async def test_reply_to_a_photo_creates_a_pending_reminder_card(self):
        photo_msg = make_message(caption=TEXT, message_id=10, photo=[telegram_photo(image_bytes(40, 30))])
        update = admin_update("/reminder_process", reply_to=photo_msg)
        _context, parse, preview = await self.run_command(update)

        [event] = stored_events()
        self.assertEqual(event["kind"], "reminder")
        self.assertEqual(event["status"], "pending")
        self.assertEqual(event["date"], "Venerdì 25-12-2026 20:45")
        self.assertIsNone(event["max_seats"])
        self.assertEqual(event["admin_message_id"], 77)
        self.assertTrue(event["image_path"])
        parse.assert_called_once()

        card_text, image_path = preview.call_args.args[1], preview.call_args.args[2]
        self.assertTrue(card_text.startswith("📌 <b>Promemoria: Natale in Gilda!</b>"))
        self.assertNotIn("Sistema", card_text)
        self.assertNotIn("Posti", card_text)
        self.assertEqual(image_path, event["image_path"])
        update.message.reply_text.assert_called_once()

    async def test_typed_dates_set_start_and_end(self):
        update = admin_update(f"/reminder_process 12-12-2026 10:00 14-12-2026 {TEXT}")
        await self.run_command(update)

        [event] = stored_events()
        self.assertEqual(event["date"], "Sabato 12-12-2026 10:00")
        self.assertEqual(event["end_date"], "Lunedì 14-12-2026")
        self.assertEqual(event["description"], TEXT)

    async def test_adesioni_opens_the_signups_at_creation(self):
        await self.run_command(admin_update(f"/reminder_process adesioni {TEXT}"))
        [event] = stored_events()
        self.assertEqual(event["reminder_signups"], 1)

    async def test_no_date_creates_nothing_and_says_how_to_give_one(self):
        update = admin_update(f"/reminder_process {TEXT}")
        await self.run_command(update, parsed={**PARSED, "start_date": None})

        self.assertEqual(stored_events(), [])
        self.assertIn("/reminder_process gg-mm-aaaa", update.message.reply_text.call_args.args[0])

    async def test_invalid_typed_date_and_missing_text(self):
        update = admin_update("/reminder_process 31-02-2026 Testo")
        await self.run_command(update)
        self.assertIn("Data non valida", update.message.reply_text.call_args.args[0])

        update = admin_update("/reminder_process")
        await self.run_command(update)
        self.assertIn("Uso:", update.message.reply_text.call_args.args[0])
        self.assertEqual(stored_events(), [])

    async def test_quota_error_alerts_admins_and_typed_dates_still_work(self):
        quota = patch("bot.handlers.reminder.parse_reminder_message", side_effect=GeminiQuotaError("429"))
        update = admin_update(f"/reminder_process {TEXT}")
        context, _parse, _preview = await self.run_command(update, gemini=quota)
        self.assertIn("Crediti esauriti", context.bot.send_message.call_args.kwargs["text"])
        self.assertEqual(stored_events(), [])
        update.message.reply_text.assert_not_called()

        quota = patch("bot.handlers.reminder.parse_reminder_message", side_effect=GeminiQuotaError("429"))
        update = admin_update(f"/reminder_process 25-12-2026 {TEXT}")
        await self.run_command(update, gemini=quota)
        [event] = stored_events()
        self.assertEqual(event["title"], "🎄 NATALE IN GILDA!")  # first line, since Gemini gave no title


if __name__ == "__main__":
    unittest.main()
