import unittest
from unittest.mock import patch

from telegram.error import Forbidden

import core.db as db
from bot.service.notices import send_admin_action_notice, send_date_change_notice
from tests.support.config import patched_config
from tests.support.db import TempDBMixin, create_event, create_no_username_event, create_reminder, create_subscribed_event, create_unpublished_event
from tests.support.telegram import make_context, make_user


class TestSendAdminActionNotice(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.context = make_context()
        self.send_message = self.context.bot.send_message
        config_patch = patched_config(DISCUSSION_GROUP_ID="-100123456")
        config_patch.__enter__()
        self.addCleanup(config_patch.__exit__, None, None, None)

    async def _notice(self, event, **kwargs):
        self.send_message.reset_mock()
        await send_admin_action_notice(self.context, event, **kwargs)
        return self.send_message

    async def test_send_admin_action_notice_direct(self):
        ev = db.get_event(create_subscribed_event())
        admin_user = make_user(username="head_admin", first_name="Super")

        # 1. Add single seat
        send_message = await self._notice(ev, target_username="luigi", action="add", seats=1, admin_user=admin_user)
        send_message.assert_called_once()
        call_kwargs = send_message.call_args[1]
        self.assertEqual(call_kwargs["chat_id"], -100123456)
        self.assertIn("admin degli eventi", call_kwargs["text"].lower())
        self.assertIn("@head_admin", call_kwargs["text"])
        self.assertIn("Aggiunto 1 posto", call_kwargs["text"])
        self.assertIn("@luigi", call_kwargs["text"])

        # 2. Add multiple seats
        send_message = await self._notice(ev, target_username="toad", action="add", seats=3, admin_user=None)
        send_message.assert_called_once()
        call_kwargs = send_message.call_args[1]
        self.assertIn("admin degli eventi", call_kwargs["text"].lower())
        self.assertIn("Aggiunti 3 posti", call_kwargs["text"])
        self.assertIn("@toad", call_kwargs["text"])

        # 3. Remove single seat
        send_message = await self._notice(ev, target_username="luigi", action="remove", seats=1, admin_user=admin_user)
        send_message.assert_called_once()
        call_kwargs = send_message.call_args[1]
        self.assertIn("admin degli eventi", call_kwargs["text"].lower())
        self.assertIn("Rimosso 1 posto", call_kwargs["text"])
        self.assertIn("@luigi", call_kwargs["text"])

        # 4. Remove multiple seats
        send_message = await self._notice(ev, target_user_id=777, action="remove", seats=2, admin_user=admin_user)
        send_message.assert_called_once()
        call_kwargs = send_message.call_args[1]
        self.assertIn("admin degli eventi", call_kwargs["text"].lower())
        self.assertIn("Rimossi 2 posti", call_kwargs["text"])
        self.assertIn('tg://user?id=777', call_kwargs["text"])
        self.assertIn('<b>Avventura D&amp;D</b>', call_kwargs["text"])

        # 5. Event WITH message_link -> the title is bold and linked, not appended on a new line
        ev_with_link = {**ev, "message_link": "https://t.me/c/123/456"}
        send_message = await self._notice(ev_with_link, target_username="luigi", action="add", seats=1,
                                          admin_user=admin_user)
        send_message.assert_called_once()
        call_kwargs = send_message.call_args[1]
        self.assertIn('<a href="https://t.me/c/123/456"><b>Avventura D&amp;D</b></a>', call_kwargs["text"])
        self.assertNotIn("\nhttps://t.me/c/123/456", call_kwargs["text"])

    async def test_send_admin_action_notice_for_user_without_username(self):
        event = db.get_event(create_no_username_event())

        send_message = await self._notice(
            event,
            target_username=None,
            target_full_name="Lorenzo Duarte",
            target_user_id=8893283822,
            action="add",
            seats=1,
            admin_user=make_user(username="admin_user", first_name="Admin"),
        )
        send_message.assert_called_once()
        text = send_message.call_args[1]["text"]
        self.assertNotIn("@Lorenzo", text)
        self.assertIn('<a href="tg://user?id=8893283822">Lorenzo Duarte</a>', text)

    async def test_events_never_posted_on_telegram_get_no_group_notice(self):
        event = {**db.get_event(create_no_username_event()), "telegram_message_id": None}
        send_message = await self._notice(event, target_username="luigi", action="add", seats=1,
                                          admin_user=make_user(username="admin_user", first_name="Admin"))
        send_message.assert_not_called()

    async def test_send_admin_action_notice_direct_unpublished_ignored(self):
        pending_event_id = create_unpublished_event()
        self.assertEqual(db.get_event(pending_event_id)["status"], "pending")
        ev = db.get_event(pending_event_id)
        admin_user = make_user(username="chief_admin", first_name="Chief")
        notice = dict(target_username="player1", action="add", seats=1, admin_user=admin_user)

        # 1. Pending event with no telegram_message_id
        await send_admin_action_notice(self.context, ev, **notice)
        self.send_message.assert_not_called()

        # 2. Pending event even if telegram_message_id is set
        await send_admin_action_notice(self.context, {**ev, "telegram_message_id": 998877}, **notice)
        self.send_message.assert_not_called()

        # 3. Discarded event
        await send_admin_action_notice(self.context, {**ev, "status": "discarded"}, **notice)
        self.send_message.assert_not_called()


GROUP = -100123456


@patch("bot.service.notices.SEND_INTERVAL", 0)
class TestSendDateChangeNotice(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.context = make_context()
        self.send_message = self.context.bot.send_message
        config_patch = patched_config(DISCUSSION_GROUP_ID=str(GROUP))
        config_patch.__enter__()
        self.addCleanup(config_patch.__exit__, None, None, None)
        self.event_id = create_event(
            status="approved", telegram_message_id=5001, title="Tavolo Mosso", date="Venerdì 04-09-2026 21:00",
            normalized_date="04-09-2026", system="D&D 5e", seats="5/5", max_seats=5, booked_seats=0,
        )
        db.update_event_field(self.event_id, "discussion_message_id", 777)
        db.book_seat(self.event_id, 1, username="anna")
        db.book_seat(self.event_id, 1, username="anna")
        db.book_seat(self.event_id, 2, username="bruno")
        db.admin_add_subscriber(self.event_id, "nouserid")  # added by an admin: tagged, no DM possible
        self.old_event = db.get_event(self.event_id)
        # Bruno already holds a seat on another event on 05-09-2026
        self.other_id = create_event(status="approved", title="Altro Tavolo", date="Sabato 05-09-2026 21:00",
                                     normalized_date="05-09-2026", system="Catan", seats="4/4", max_seats=4)
        db.book_seat(self.other_id, 2, username="bruno")

    def _move(self, date_str, norm_date):
        db.update_event_field(self.event_id, "date", date_str)
        db.update_event_field(self.event_id, "normalized_date", norm_date)
        return db.get_event(self.event_id)

    def _group(self):
        return [c.kwargs for c in self.send_message.call_args_list if c.kwargs["chat_id"] == GROUP]

    def _dms(self):
        return {c.kwargs["chat_id"]: c.kwargs for c in self.send_message.call_args_list if c.kwargs["chat_id"] != GROUP}

    async def test_day_change_notifies_group_dms_and_warns_conflicts(self):
        event = self._move("Sabato 05-09-2026 21:00", "05-09-2026")
        await send_date_change_notice(self.context, self.old_event, event)

        notice, conflict = self._group()
        self.assertIn("SPOSTATO", notice["text"])
        self.assertIn("Sabato 05-09-2026 21:00", notice["text"])
        self.assertIn("Venerdì 04-09-2026 21:00", notice["text"])
        for tag in ("@anna", "@bruno", "@nouserid"):
            self.assertIn(tag, notice["text"])
        self.assertEqual(notice["reply_to_message_id"], 777)

        self.assertIn("@bruno", conflict["text"])
        self.assertNotIn("@anna", conflict["text"])
        self.assertIn("Altro Tavolo", conflict["text"])
        self.assertIn("spostato in un giorno", conflict["text"])
        self.assertEqual(conflict["reply_to_message_id"], 777)

        dms = self._dms()
        self.assertEqual(set(dms), {1, 2})
        self.assertIn("2 posti", dms[1]["text"])
        self.assertIn("Sabato 05-09-2026 21:00", dms[1]["text"])
        buttons = dms[2]["reply_markup"].inline_keyboard[0]
        self.assertEqual(buttons[0].callback_data, f"dmunbook_{self.event_id}")
        self.assertIn("20260905T210000", buttons[1].url)

    async def test_time_only_change_skips_the_conflict_check(self):
        event = self._move("Venerdì 04-09-2026 20:00", "04-09-2026")
        with patch("bot.service.notices.get_user_conflicting_events") as conflicts:
            await send_date_change_notice(self.context, self.old_event, event)
        conflicts.assert_not_called()
        self.assertEqual(len(self._group()), 1)
        self.assertEqual(set(self._dms()), {1, 2})

    async def test_unreachable_users_do_not_stop_the_others(self):
        async def send(**kwargs):
            if kwargs["chat_id"] == 1:
                raise Forbidden("bot can't initiate conversation with a user")
        self.send_message.side_effect = send
        event = self._move("Sabato 05-09-2026 21:00", "05-09-2026")
        await send_date_change_notice(self.context, self.old_event, event)
        self.assertEqual(set(self._dms()), {1, 2})
        self.assertEqual(len(self._group()), 2)

    async def test_eventbrite_only_event_gets_dms_but_no_group_messages(self):
        event = {**self._move("Sabato 05-09-2026 21:00", "05-09-2026"), "telegram_message_id": None}
        await send_date_change_notice(self.context, self.old_event, event)
        self.assertEqual(self._group(), [])
        self.assertEqual(set(self._dms()), {1, 2})


@patch("bot.service.notices.SEND_INTERVAL", 0)
class TestReminderDateChange(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def test_ci_saro_and_forse_are_tagged_and_dmed_without_conflict_warnings(self):
        rid = create_reminder(status="approved", reminder_signups=1, telegram_message_id=5001)
        db.join_interest(rid, 1, "anna")
        db.mark_maybe(rid, 2, "bruno")
        other = create_event(status="approved", normalized_date="26-12-2026", max_seats=4, seats="4/4")
        db.book_seat(other, 1, "anna")  # anna has a table on the new day: still no conflict warning
        old = db.get_event(rid)
        db.update_event_field(rid, "date", "Sabato 26-12-2026 20:45")
        db.update_event_field(rid, "normalized_date", "26-12-2026")
        context = make_context()
        with patched_config(DISCUSSION_GROUP_ID=str(GROUP)):
            await send_date_change_notice(context, old, db.get_event(rid))
        calls = [c.kwargs for c in context.bot.send_message.call_args_list]
        group = [c for c in calls if c["chat_id"] == GROUP]
        dms = {c["chat_id"]: c["text"] for c in calls if c["chat_id"] != GROUP}
        self.assertEqual(len(group), 1)
        self.assertIn("@bruno", group[0]["text"])
        self.assertIn("hai detto che ci sarai", dms[1])
        self.assertIn("«forse»", dms[2])


if __name__ == "__main__":
    unittest.main()
