import unittest
from unittest.mock import AsyncMock, patch

import core.db as db
from bot.handlers.edit import event_edit_command
from bot.service.edit_errors import EditInputError
from bot.service.reminder_edits import edit_end_date, edit_reminder_signups
from tests.support.config import as_admin_chat
from tests.support.db import TempDBMixin, create_event, create_reminder
from tests.support.telegram import admin_card, admin_update, make_context


class TestEditEndDate(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.reminder_id = create_reminder(date="Sabato 12-12-2026", normalized_date="12-12-2026")

    async def edit(self, value, event_id=None):
        event_id = event_id or self.reminder_id
        return await edit_end_date(None, event_id, db.get_event(event_id), value)

    async def test_sets_and_clears_the_end(self):
        self.assertTrue(await self.edit("14-12-2026 18:00"))
        event = db.get_event(self.reminder_id)
        self.assertEqual((event["end_date"], event["normalized_end_date"]), ("Lunedì 14-12-2026 18:00", "14-12-2026"))

        self.assertTrue(await self.edit("null"))
        event = db.get_event(self.reminder_id)
        self.assertEqual((event["end_date"], event["normalized_end_date"]), (None, None))

    async def test_refusals(self):
        for value in ("12-12-2026", "10-12-2026", "domani"):
            with self.subTest(value=value), self.assertRaises(EditInputError):
                await self.edit(value)
        with self.assertRaises(EditInputError):
            await self.edit("14-12-2026", event_id=create_event())
        self.assertIsNone(db.get_event(self.reminder_id)["end_date"])

    async def test_command_and_start_moved_past_the_end(self):
        db.update_event_status(self.reminder_id, "approved")
        update = admin_update("/reminder_edit_end_date 14-12-2026", reply_to=admin_card(self.reminder_id))
        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()) as update_messages, \
                patch("bot.service.edits.send_date_change_notice", AsyncMock()):
            await event_edit_command(update, make_context())
            self.assertEqual(db.get_event(self.reminder_id)["normalized_end_date"], "14-12-2026")
            self.assertTrue(update_messages.call_args.kwargs["eventbrite_content"])

            # moving the start onto (or past) the last day makes it a one-day reminder again
            update = admin_update("/event_edit_date 15-12-2026", reply_to=admin_card(self.reminder_id))
            await event_edit_command(update, make_context())
        event = db.get_event(self.reminder_id)
        self.assertEqual(event["normalized_date"], "15-12-2026")
        self.assertIsNone(event["normalized_end_date"])


class TestEditReminderSignups(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def edit(self, event_id, value):
        return await edit_reminder_signups(None, event_id, db.get_event(event_id), value)

    async def test_open_close_and_toggle(self):
        rid = create_reminder()
        for value, expected in (("aperte", 1), ("chiuse", 0), ("", 1), ("", 0)):
            with self.subTest(value=value):
                self.assertTrue(await self.edit(rid, value))
                self.assertEqual(db.get_event(rid)["reminder_signups"], expected)

    async def test_the_command_by_id_opens_the_signups(self):
        rid = create_reminder(status="approved")
        update = admin_update(f"/reminder_edit_interest {rid} aperte")
        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()) as update_messages, \
                patch("bot.service.edits.redraw_stored_admin_card", AsyncMock()):
            await event_edit_command(update, make_context())
        self.assertEqual(db.get_event(rid)["reminder_signups"], 1)
        update_messages.assert_awaited_once()

    async def test_refusals(self):
        with self.assertRaises(EditInputError):
            await self.edit(create_reminder(), "forse")
        with self.assertRaises(EditInputError):
            await self.edit(create_event(), "aperte")


if __name__ == "__main__":
    unittest.main()
