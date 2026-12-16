import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import core.db as db
from bot.handlers.public import event_mine_command, event_next_command, event_subs_command, start_command
from tests.support.config import patched_config
from utils.date_utils import DAYS_IT
from tests.support.db import TempDBMixin, create_deep_link_event, create_event, create_reminder
from tests.support.telegram import make_context, make_update, make_user

ADMIN_CHAT = "-100999999"
DISCUSSION_GROUP = "-100888888"


class TestEventNextCommand(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def _event_next(self, chat_id, chat_type="group", text=None, **config_values):
        update = make_update(chat_id=chat_id, chat_type=chat_type, text=text)
        with patched_config(ADMIN_CHAT_ID=ADMIN_CHAT, **config_values):
            await event_next_command(update, make_context(bot_username="GdG_Event_bot"))
        return update.message.reply_text

    async def test_event_next_command_non_admin_ignored(self):
        reply_text = await self._event_next(12345)

        reply_text.assert_not_called()

    async def test_event_next_command_no_events(self):
        reply_text = await self._event_next(ADMIN_CHAT)

        reply_text.assert_called_once()
        self.assertIn("Nessun evento in programma", reply_text.call_args[0][0])

    async def test_event_next_command_lists_today_and_future_events(self):
        today_str = datetime.now().strftime("%d-%m-%Y")
        bare = dict(system=None, host=None, seats=None, booked_seats=None, max_seats=None, description=None)

        # 1. Past event (should NOT be included)
        create_event(status="approved", original_text="raw past", title="Evento Passato", date="01-01-2020",
                     normalized_date="01-01-2020", **bare)

        # 2. Today's event (SHOULD be included)
        ev_today_id = create_event(status="approved", original_text="raw today", title="Evento Di Oggi",
                                   date=f"Oggi {today_str} ore 21:00", normalized_date=today_str, **bare)
        db.update_event_field(ev_today_id, "admin_message_id", 301)
        db.update_discussion_message_info(ev_today_id, 401, DISCUSSION_GROUP)

        # 3. Future pending event (SHOULD be included)
        ev_future_id = create_event(original_text="raw future", title="Evento Futuro", date="Venerdì 25-12-2099",
                                    normalized_date="25-12-2099", **bare)
        db.update_event_field(ev_future_id, "admin_message_id", 302)

        reply_text = await self._event_next(ADMIN_CHAT, DISCUSSION_GROUP_ID=DISCUSSION_GROUP)

        reply_text.assert_called_once()
        text = reply_text.call_args[0][0]
        self.assertNotIn("Evento Passato", text)
        self.assertIn("Evento Di Oggi", text)
        self.assertIn("Evento Futuro", text)
        self.assertIn("[In attesa di approvazione]", text)
        self.assertIn('https://t.me/c/999999/301', text)
        self.assertIn('https://t.me/c/999999/302', text)
        self.assertIn('https://t.me/c/888888/401', text)
        self.assertIn('/event_subs &lt;id&gt;', text)
        self.assertNotIn(f'(/event_subs {ev_today_id})', text)
        self.assertIn('👥 Iscritti</a> (Nessun limite)', text)
        self.assertIn(f'start=subs_{ev_today_id}', text)

    def _two_days(self):
        today = datetime.now()
        later = today + timedelta(days=3)
        for title, day, status in (("Serata Oggi", today, "approved"), ("Serata In Attesa", today, "pending"),
                                   ("Serata Dopo", later, "approved")):
            create_event(status=status, title=title, date=day.strftime("%d-%m-%Y"), normalized_date=day.strftime("%d-%m-%Y"))
        return today, later

    async def test_event_next_with_a_date_lists_only_that_day(self):
        today, later = self._two_days()

        reply_text = await self._event_next(ADMIN_CHAT, text=f"/event_next {later.strftime('%d-%m-%Y')}")

        text = reply_text.call_args[0][0]
        self.assertIn("Serata Dopo", text)
        self.assertNotIn("Serata Oggi", text)
        self.assertIn(f"Eventi di {DAYS_IT[later.weekday()]} {later.strftime('%d-%m-%Y')}", text)

    async def test_event_next_oggi_lists_approved_and_pending_events_of_today(self):
        self._two_days()

        reply_text = await self._event_next(ADMIN_CHAT, text="/event_next@GdG_Event_bot oggi")

        text = reply_text.call_args[0][0]
        self.assertIn("Serata Oggi", text)
        self.assertIn("Serata In Attesa", text)
        self.assertNotIn("Serata Dopo", text)

    async def test_event_next_with_a_weekday_name(self):
        today, _ = self._two_days()

        reply_text = await self._event_next(ADMIN_CHAT, text=f"/event_next {DAYS_IT[today.weekday()].lower()}")

        self.assertIn("Serata Oggi", reply_text.call_args[0][0])

    async def test_event_next_without_a_date_still_lists_everything(self):
        self._two_days()

        for text in ("/event_next", "/start event_next", None):
            reply_text = await self._event_next(ADMIN_CHAT, text=text)
            body = reply_text.call_args[0][0]
            self.assertIn("Serata Oggi", body)
            self.assertIn("Serata Dopo", body)
            self.assertIn("Eventi di oggi e prossimi in programma", body)

    async def test_event_next_empty_day_invalid_and_past_dates(self):
        self._two_days()
        far = (datetime.now() + timedelta(days=40)).strftime("%d-%m-%Y")

        empty = await self._event_next(ADMIN_CHAT, text=f"/event_next {far}")
        self.assertIn("Nessun evento in programma per", empty.call_args[0][0])
        self.assertIn(far, empty.call_args[0][0])
        invalid = await self._event_next(ADMIN_CHAT, text="/event_next boh")
        self.assertIn("Data non valida", invalid.call_args[0][0])
        past = await self._event_next(ADMIN_CHAT, text="/event_next 01-01-2020")
        self.assertIn("già passata", past.call_args[0][0])

    async def test_event_next_command_public_private_chat_allowed(self):
        reply_text = await self._event_next(55555, "private", DISCUSSION_GROUP_ID=DISCUSSION_GROUP)

        reply_text.assert_called_once()
        self.assertIn("Nessun evento in programma", reply_text.call_args[0][0])

    async def test_event_next_command_silent_in_discussion_group(self):
        reply_text = await self._event_next(DISCUSSION_GROUP, "supergroup", DISCUSSION_GROUP_ID=DISCUSSION_GROUP)

        reply_text.assert_not_called()


class TestEventMineCommand(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def _event(self, title, days=1, **overrides):
        day = (datetime.now() + timedelta(days=days)).strftime("%d-%m-%Y")
        return create_event(status="approved", original_text="raw", title=title, date=day, normalized_date=day, **overrides)

    async def _event_mine(self, chat_id, chat_type="private", user=None, **config_values):
        update = make_update(chat_id=chat_id, chat_type=chat_type, user=user or make_user(1001, "mario"))
        with patched_config(ADMIN_CHAT_ID=ADMIN_CHAT, DISCUSSION_GROUP_ID=DISCUSSION_GROUP, **config_values):
            await event_mine_command(update, make_context(bot_username="GdG_Event_bot"))
        return update.message.reply_text

    async def test_lists_only_the_callers_events_with_their_seats(self):
        mine, someone_elses = self._event("Mio Evento"), self._event("Evento Di Luigi")
        db.book_seat(mine, 1001, "mario")
        db.book_seat(mine, 1001, "mario")
        db.book_seat(someone_elses, 2002, "luigi")

        reply_text = await self._event_mine(12345)

        reply_text.assert_called_once()
        text, kwargs = reply_text.call_args[0][0], reply_text.call_args[1]
        self.assertIn("Le tue prenotazioni", text)
        self.assertIn("Mio Evento", text)
        self.assertIn(f"(ID {mine})", text)
        self.assertIn("Posti prenotati da te: 2", text)
        self.assertNotIn("Evento Di Luigi", text)
        self.assertIn(f"start=subs_{mine}", text)
        self.assertEqual(kwargs.get("parse_mode"), "HTML")

    async def test_private_chat_gets_release_and_calendar_buttons(self):
        mine = self._event("Mio Evento")
        db.book_seat(mine, 1001, "mario")

        private = await self._event_mine(12345)
        rows = private.call_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(rows[0][0].callback_data, f"mineunbook_{mine}")
        self.assertIn("calendar.google.com", rows[0][1].url)

        admin = await self._event_mine(ADMIN_CHAT, "group")
        self.assertNotIn("reply_markup", admin.call_args.kwargs)

    async def test_no_bookings_gets_the_empty_message(self):
        self._event("Evento Libero")

        reply_text = await self._event_mine(12345)

        self.assertIn("Non risulti prenotato", reply_text.call_args[0][0])

    async def test_past_events_are_not_listed(self):
        past = self._event("Evento Passato", days=-2)
        db.book_seat(past, 1001, "mario")

        reply_text = await self._event_mine(12345)

        self.assertIn("Non risulti prenotato", reply_text.call_args[0][0])

    async def test_answers_in_admin_chat_and_private_chat(self):
        db.book_seat(self._event("Mio Evento"), 1001, "mario")

        for chat_id, chat_type in ((ADMIN_CHAT, "group"), (12345, "private")):
            with self.subTest(chat_id=chat_id):
                reply_text = await self._event_mine(chat_id, chat_type)
                self.assertIn("Mio Evento", reply_text.call_args[0][0])

    async def test_silent_in_the_discussion_group_and_other_groups(self):
        db.book_seat(self._event("Mio Evento"), 1001, "mario")

        (await self._event_mine(DISCUSSION_GROUP, "supergroup")).assert_not_called()
        (await self._event_mine(55555, "supergroup")).assert_not_called()

    async def test_start_deep_link_opens_the_personal_list(self):
        update = make_update(chat_type="private")
        with patch("bot.handlers.public.event_mine_command", new_callable=AsyncMock) as mine:
            await start_command(update, make_context(args=("event_mine",)))

        mine.assert_awaited_once()


class TestStartCommand(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def _start(self, *args, update=None):
        update = update or make_update(chat_type="private")
        context = make_context(args=args)
        await start_command(update, context)
        return update.message.reply_text

    async def test_start_command_deep_link(self):
        event_id = create_deep_link_event()
        db.book_seat(event_id, 1001, "player_one")

        reply_text = await self._start(f"subs_{event_id}")

        reply_text.assert_called_once()
        text = reply_text.call_args[0][0]
        kwargs = reply_text.call_args[1]
        self.assertIn("Partecipanti all'evento", text)
        self.assertIn("One-Shot D&amp;D &lt;Special&gt;", text)
        self.assertIn("@player_one", text)
        self.assertEqual(kwargs.get("parse_mode"), "HTML")
        self.assertTrue(kwargs.get("disable_web_page_preview"))

    async def test_start_command_invalid_id(self):
        reply_text = await self._start("subs_notanumber")

        reply_text.assert_called_once_with("❌ ID evento non valido.")

    async def test_start_command_nonexistent_event(self):
        reply_text = await self._start("subs_999999")

        reply_text.assert_called_once_with("❌ Evento non trovato o già rimosso.")

    async def test_start_command_without_args(self):
        reply_text = await self._start()

        reply_text.assert_called_once()
        self.assertIn("Gilda del Grifone", reply_text.call_args[0][0])

    async def test_start_command_event_next_arg(self):
        update = make_update(chat_id=12345, chat_type="private")
        context = make_context(args=["event_next"])

        with patch("bot.handlers.public.event_next_command", new_callable=AsyncMock) as mock_event_next:
            await start_command(update, context)
            mock_event_next.assert_called_once_with(update, context)


class TestEventSubsCommand(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.event_id = db.insert_event({"title": "Trono di Spade", "date": "Venerdì 21:00", "max_seats": 6,
                                         "booked_seats": 2}, None, "raw text")
        db.book_seat(self.event_id, 100, "player1", "Giocatore Uno")
        db.book_seat(self.event_id, 200, "player2", "Giocatore Due")

    async def _subs(self, args=(), text=None):
        update = make_update(text=text)
        await event_subs_command(update, make_context(args=args))
        return update.message.reply_text

    async def test_event_subs_command_with_arg(self):
        reply_text = await self._subs([str(self.event_id)])

        reply_text.assert_called_once()
        text = reply_text.call_args[0][0]
        self.assertIn("Trono di Spade", text)
        self.assertIn("@player1", text)
        self.assertIn("@player2", text)

    async def test_event_subs_command_with_regex_text(self):
        reply_text = await self._subs(text=f"/event_subs_{self.event_id}")

        reply_text.assert_called_once()
        self.assertIn("Trono di Spade", reply_text.call_args[0][0])

    async def test_event_subs_command_with_subs_alias_text(self):
        reply_text = await self._subs(text=f"/subs_{self.event_id}")

        reply_text.assert_called_once()
        self.assertIn("Trono di Spade", reply_text.call_args[0][0])

    async def test_event_subs_command_missing_arg(self):
        reply_text = await self._subs(text="/event_subs")

        reply_text.assert_called_once()
        self.assertIn("Specifica l'ID", reply_text.call_args[0][0])

    async def test_event_subs_command_invalid_arg(self):
        reply_text = await self._subs(["invalid_number"])

        reply_text.assert_called_once()
        self.assertIn("ID evento non valido", reply_text.call_args[0][0])

    async def test_event_subs_command_event_not_found(self):
        reply_text = await self._subs(["999999"])

        reply_text.assert_called_once()
        self.assertIn("non trovato", reply_text.call_args[0][0])


class TestEventNextReminders(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    async def _event_next(self, text):
        update = make_update(chat_id=ADMIN_CHAT, chat_type="group", text=text)
        with patched_config(ADMIN_CHAT_ID=ADMIN_CHAT):
            await event_next_command(update, make_context(bot_username="GdG_Event_bot"))
        return update.message.reply_text.call_args[0][0]

    async def test_a_reminder_is_in_italics_without_subscribers_link_and_listed_on_every_day_it_runs(self):
        start, end = datetime.now() + timedelta(days=1), datetime.now() + timedelta(days=3)
        reminder_id = create_reminder(
            status="approved", title="Fiera", date=start.strftime("%d-%m-%Y"),
            normalized_date=start.strftime("%d-%m-%Y"), end_date=end.strftime("%d-%m-%Y"),
            normalized_end_date=end.strftime("%d-%m-%Y"), message_link="https://t.me/c/9",
        )
        text = await self._event_next("/event_next")
        self.assertIn(f"📌 <i><b>Fiera</b></i> (ID {reminder_id})", text)
        self.assertIn("🗓️ <i>Dal ", text)
        self.assertNotIn(f"subs_{reminder_id}", text)

        db.update_event_field(reminder_id, "reminder_signups", 1)
        db.join_interest(reminder_id, 1, "anna")
        self.assertIn(f'start=subs_{reminder_id}">🙋 Interessati (1)</a>', await self._event_next("/event_next"))

        middle = (datetime.now() + timedelta(days=2)).strftime("%d-%m-%Y")
        self.assertIn("Fiera", await self._event_next(f"/event_next {middle}"))


if __name__ == "__main__":
    unittest.main()
