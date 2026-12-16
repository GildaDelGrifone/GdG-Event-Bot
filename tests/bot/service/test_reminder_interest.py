import unittest
from unittest.mock import AsyncMock, patch

import core.db as db
from bot.service.reminder_interest import handle_interest_join, handle_interest_leave, handle_interest_maybe
from tests.support.db import TempDBMixin, create_reminder
from tests.support.telegram import callback_update, make_context, make_user


class TestReminderInterest(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.rid = create_reminder(status="approved", reminder_signups=1)
        self.context = make_context()
        self.user = make_user(user_id=1, username="anna")
        patcher = patch("bot.service.reminder_interest.update_event_messages", AsyncMock())
        self.update_messages = patcher.start()
        self.addCleanup(patcher.stop)

    def query(self):
        return callback_update(f"remjoin_{self.rid}", chat_id="-100888")[1]

    def popup(self, query):
        return query.answer.call_args.args[0]

    async def test_ci_saro_refreshes_the_post_silently(self):
        query = self.query()
        self.assertTrue(await handle_interest_join(self.rid, self.user, query, self.context))
        self.assertIn("ci sarà", self.popup(query))
        self.update_messages.assert_awaited_once_with(self.context, self.rid, current_query=query)
        self.context.bot.send_message.assert_not_called()  # no group notice
        self.assertEqual(db.get_event(self.rid)["booked_seats"], 1)

        query = self.query()
        self.assertFalse(await handle_interest_join(self.rid, self.user, query, self.context))
        self.assertIn("già", self.popup(query))

    async def test_forse_then_non_vengo_piu_from_a_dm(self):
        await handle_interest_maybe(self.rid, self.user, self.query(), self.context)
        self.assertEqual(db.get_event(self.rid)["maybe_count"], 1)

        self.update_messages.reset_mock()
        query = self.query()
        self.assertTrue(await handle_interest_leave(self.rid, self.user, query, self.context, in_private=True))
        self.assertIn("Non sei più", self.popup(query))
        self.update_messages.assert_awaited_once_with(self.context, self.rid, current_query=None)
        self.assertEqual(db.get_event(self.rid)["maybe_count"], 0)

        query = self.query()
        self.assertFalse(await handle_interest_leave(self.rid, self.user, query, self.context))
        self.assertTrue(query.answer.call_args.kwargs["show_alert"])

    async def test_closed_signups_get_an_alert(self):
        db.update_event_field(self.rid, "reminder_signups", 0)
        query = self.query()
        self.assertFalse(await handle_interest_join(self.rid, self.user, query, self.context))
        self.assertIn("chiuse", self.popup(query))
        self.assertTrue(query.answer.call_args.kwargs["show_alert"])
        self.update_messages.assert_not_called()


if __name__ == "__main__":
    unittest.main()
