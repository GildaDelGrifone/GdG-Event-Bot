import unittest
from unittest.mock import patch

from telegram.error import Forbidden

import core.db as db
from bot.callbacks.notices import send_cancellation_notice, send_reactivation_notice
from bot.service.notices import format_subscribers_tags
from tests.support.config import patched_config
from tests.support.db import TempDBMixin, create_reminder, create_subscribed_event
from tests.support.telegram import make_context


class TestSubscribersTags(unittest.TestCase):
    def test_subscribers_tags_deduplicate(self):
        res = [{"username": "Mario"}, {"username": "@mario"}, {"full_name": "Anna"}, {}]
        self.assertEqual(format_subscribers_tags(res), "@Mario, Anna")

    def test_subscriber_tags_formatting(self):
        reservations = [
            {"username": "alice", "user_id": 11},
            {"username": "@bob", "user_id": 22},
            {"username": "alice", "user_id": 11},
            {"username": "", "user_id": 33},
        ]
        tags = format_subscribers_tags(reservations)
        self.assertIn("@alice", tags)
        self.assertIn("@bob", tags)
        self.assertIn("tg://user?id=33", tags)
        self.assertEqual(tags.count("@alice"), 1)

    def test_format_subscribers_tags_no_at_for_non_username(self):
        reservations = [
            {"username": "steucestari", "user_id": 1609031146, "full_name": None},
            {"username": None, "user_id": 8893283822, "full_name": "Lorenzo Duarte"},
            {"username": "ChicoMalo96", "user_id": 297895076, "full_name": None},
        ]
        tags = format_subscribers_tags(reservations)
        self.assertIn("@steucestari", tags)
        self.assertIn("@ChicoMalo96", tags)
        self.assertNotIn("@Lorenzo", tags)
        self.assertIn('<a href="tg://user?id=8893283822">Lorenzo Duarte</a>', tags)


GROUP = -100123456


def _group_calls(send_message):
    return [c.kwargs for c in send_message.call_args_list if c.kwargs["chat_id"] == GROUP]


def _dm_calls(send_message):
    return [c.kwargs for c in send_message.call_args_list if c.kwargs["chat_id"] != GROUP]


@patch("bot.service.notices.SEND_INTERVAL", 0)
class TestCancellationNotices(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def test_cancellation_and_reactivation_notifications(self):
        event_id = create_subscribed_event()
        context = make_context()
        send_message = context.bot.send_message
        ev = db.get_event(event_id)
        ev_linked = {**ev, "message_link": "https://t.me/c/123/456"}

        with patched_config(DISCUSSION_GROUP_ID=str(GROUP)):
            await send_cancellation_notice(context, ev)
            (call_kwargs,) = _group_calls(send_message)
            self.assertIn("ANNULLATO", call_kwargs["text"])
            self.assertIn("@mario", call_kwargs["text"])
            self.assertIn("<b>Avventura D&amp;D</b>", call_kwargs["text"])
            self.assertEqual(call_kwargs.get("parse_mode"), "HTML")
            self.assertTrue(call_kwargs.get("disable_web_page_preview"))

            # Cancellation with message_link
            send_message.reset_mock()
            await send_cancellation_notice(context, ev_linked)
            self.assertIn('<a href="https://t.me/c/123/456"><b>Avventura D&amp;D</b></a>',
                          _group_calls(send_message)[0]["text"])

            send_message.reset_mock()
            await send_reactivation_notice(context, ev)
            (call_kwargs,) = _group_calls(send_message)
            self.assertIn("RIATTIVATO", call_kwargs["text"])
            self.assertIn("@mario", call_kwargs["text"])
            self.assertIn("<b>Avventura D&amp;D</b>", call_kwargs["text"])
            self.assertEqual(call_kwargs.get("parse_mode"), "HTML")
            self.assertTrue(call_kwargs.get("disable_web_page_preview"))

            # Reactivation with message_link
            send_message.reset_mock()
            await send_reactivation_notice(context, ev_linked)
            self.assertIn('<a href="https://t.me/c/123/456"><b>Avventura D&amp;D</b></a>',
                          _group_calls(send_message)[0]["text"])

            # Without subscribers there is nobody to notify
            db.admin_remove_subscriber(event_id, "mario")
            send_message.reset_mock()
            await send_cancellation_notice(context, ev)
            (call_kwargs,) = _group_calls(send_message)
            self.assertIn("ANNULLATO", call_kwargs["text"])
            self.assertNotIn("Iscritti avvisati", call_kwargs["text"])
            self.assertEqual(_dm_calls(send_message), [])

            send_message.reset_mock()
            await send_reactivation_notice(context, ev)
            (call_kwargs,) = _group_calls(send_message)
            self.assertIn("RIATTIVATO", call_kwargs["text"])
            self.assertNotIn("Iscritti prenotati", call_kwargs["text"])
            self.assertEqual(_dm_calls(send_message), [])

    async def test_cancellation_and_reactivation_dm_the_subscribers(self):
        event_id = create_subscribed_event()
        db.book_seat(event_id, 1002, "luigi")
        db.book_seat(event_id, 1002, "luigi")
        db.admin_add_subscriber(event_id, "nouserid")  # added by an admin: no user_id, no DM possible
        context = make_context()
        send_message = context.bot.send_message
        ev = db.get_event(event_id)

        async def send(**kwargs):
            if kwargs["chat_id"] == 1001:
                raise Forbidden("bot can't initiate conversation with a user")
        send_message.side_effect = send

        with patched_config(DISCUSSION_GROUP_ID=str(GROUP)):
            await send_cancellation_notice(context, ev)
            dms = {c["chat_id"]: c for c in _dm_calls(send_message)}
            self.assertEqual(set(dms), {1001, 1002})  # 1001 refused the DM, no error
            self.assertIn("ANNULLATO", dms[1002]["text"])
            self.assertIn("Venerdì 21:00", dms[1002]["text"])
            self.assertIsNone(dms[1002]["reply_markup"])

            send_message.reset_mock()
            await send_reactivation_notice(context, ev)
            dms = {c["chat_id"]: c for c in _dm_calls(send_message)}
            self.assertEqual(set(dms), {1001, 1002})
            self.assertIn("RIATTIVATO", dms[1002]["text"])
            self.assertIn("2 posti", dms[1002]["text"])
            buttons = dms[1002]["reply_markup"].inline_keyboard[0]
            self.assertEqual(buttons[0].callback_data, f"dmunbook_{event_id}")


@patch("bot.service.notices.SEND_INTERVAL", 0)
class TestReminderStatusNotices(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def test_forse_answers_are_tagged_and_dmed(self):
        rid = create_reminder(status="approved", reminder_signups=1, telegram_message_id=5001)
        db.join_interest(rid, 1, "anna")
        db.mark_maybe(rid, 2, "bruno")
        context = make_context()
        event = db.get_event(rid)
        with patched_config(DISCUSSION_GROUP_ID=str(GROUP)):
            await send_cancellation_notice(context, event)
            (notice,) = _group_calls(context.bot.send_message)
            self.assertIn("@anna", notice["text"])
            self.assertIn("@bruno", notice["text"])
            self.assertEqual({c["chat_id"] for c in _dm_calls(context.bot.send_message)}, {1, 2})

            context.bot.send_message.reset_mock()
            await send_reactivation_notice(context, event)
            dms = {c["chat_id"]: c["text"] for c in _dm_calls(context.bot.send_message)}
            self.assertIn("ancora tra chi ci sarà", dms[1])
            self.assertIn("«forse»", dms[2])


if __name__ == "__main__":
    unittest.main()
