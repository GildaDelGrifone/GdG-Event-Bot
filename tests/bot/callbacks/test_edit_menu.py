import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import core.db as db
from bot.callbacks.router import handle_callback_query
from bot.handlers.subscribers import handle_admin_reply
from bot.state import runtime_state
from tests.support.config import as_admin_chat
from tests.support.db import TempDBMixin, create_event, create_reminder
from tests.support.telegram import admin_update, callback_update, make_context, make_message, text_link


def _buttons(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


class TestEditMenu(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.event_id = create_event(title="Vecchio", date="10-12-2026 21:00", normalized_date="10-12-2026")
        self.context = make_context()
        self.context.bot.send_message.return_value = MagicMock(message_id=900)
        runtime_state.edit_prompts.clear()
        self.addCleanup(runtime_state.edit_prompts.clear)

    async def press(self, data):
        update, query = callback_update(data, text="Card", message_id=500)
        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()):
            await handle_callback_query(update, self.context)
        return query

    async def answer_prompt(self, text, prompt_text=None):
        prompt = make_message(text=prompt_text or f"✏️ Modifica evento #{self.event_id} — Titolo", message_id=900)
        update = admin_update(text=text, reply_to=prompt)
        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()) as update_messages:
            await handle_admin_reply(update, self.context)
        return update, update_messages

    async def test_menu_and_back(self):
        query = await self.press(f"editmenu_{self.event_id}")
        menu = query.edit_message_reply_markup.call_args.kwargs["reply_markup"]
        self.assertIn(f"editfield_{self.event_id}_title", _buttons(menu))
        self.assertIn(f"edittype_{self.event_id}", _buttons(menu))
        query = await self.press(f"editback_{self.event_id}")
        card = query.edit_message_reply_markup.call_args.kwargs["reply_markup"]
        self.assertEqual(_buttons(card)[0], f"publish_event_{self.event_id}")

    async def test_field_prompt_then_answer_edits_the_event_and_the_card(self):
        query = await self.press(f"editfield_{self.event_id}_title")
        prompt = self.context.bot.send_message.call_args.kwargs
        self.assertIn("Vecchio", prompt["text"])
        self.assertEqual(prompt["reply_to_message_id"], 500)
        self.assertIn(900, runtime_state.edit_prompts)

        update, _ = await self.answer_prompt("Nuovo Titolo")
        self.assertEqual(db.get_event(self.event_id)["title"], "Nuovo Titolo")
        self.assertIn("aggiornato", update.message.reply_text.call_args.args[0])
        card_edit = query.message.edit_text.call_args.kwargs
        self.assertIn("Nuovo Titolo", card_edit["text"])
        self.assertEqual(_buttons(card_edit["reply_markup"])[0], f"publish_event_{self.event_id}")
        self.assertNotIn(900, runtime_state.edit_prompts)

    async def test_a_bad_value_gets_the_command_error_and_the_prompt_stays_open(self):
        await self.press(f"editfield_{self.event_id}_date")
        update, _ = await self.answer_prompt("domani forse")
        self.assertIn("Formato data non valido", update.message.reply_text.call_args.args[0])
        self.assertEqual(db.get_event(self.event_id)["normalized_date"], "10-12-2026")
        self.assertIn(900, runtime_state.edit_prompts)

    async def test_a_reminder_has_its_own_fields(self):
        reminder_id = create_reminder(date="Sabato 12-12-2026", normalized_date="12-12-2026")
        query = await self.press(f"editmenu_{reminder_id}")
        menu = _buttons(query.edit_message_reply_markup.call_args.kwargs["reply_markup"])
        self.assertIn(f"editfield_{reminder_id}_end", menu)
        self.assertNotIn(f"editfield_{reminder_id}_system", menu)
        self.assertNotIn(f"edittype_{reminder_id}", menu)

        await self.press(f"editfield_{reminder_id}_end")
        self.assertIn("Fine", self.context.bot.send_message.call_args.kwargs["text"])
        self.assertEqual(runtime_state.edit_prompts[900][1], "/reminder_edit_end_date")

    async def test_the_signups_toggle_opens_them_and_keeps_the_menu(self):
        reminder_id = create_reminder(date="Sabato 12-12-2026", normalized_date="12-12-2026")
        query = await self.press(f"editinterest_{reminder_id}")
        self.assertEqual(db.get_event(reminder_id)["reminder_signups"], 1)
        menu = query.message.edit_text.call_args.kwargs["reply_markup"]
        self.assertIn(f"editinterest_{reminder_id}", _buttons(menu))

    async def test_the_end_field_is_not_offered_on_a_play_event(self):
        await self.press(f"editfield_{self.event_id}_end")
        self.context.bot.send_message.assert_not_called()

    async def test_an_answer_after_a_restart_asks_to_reopen_the_menu(self):
        update, _ = await self.answer_prompt("Nuovo Titolo")
        self.assertIn("non è più valida", update.message.reply_text.call_args.args[0])
        self.assertEqual(db.get_event(self.event_id)["title"], "Vecchio")

    async def test_type_toggle_flips_and_keeps_the_menu(self):
        before = db.get_event(self.event_id)["is_roleplay"]
        query = await self.press(f"edittype_{self.event_id}")
        self.assertEqual(db.get_event(self.event_id)["is_roleplay"], 0 if before else 1)
        self.assertIn("aggiornato", query.answer.call_args.args[0])
        menu = query.message.edit_text.call_args.kwargs["reply_markup"]
        self.assertIn(f"edittype_{self.event_id}", _buttons(menu))



class TestAdminOnlyToggle(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.event_id = create_event(status="approved", title="Pittura", max_seats=2, seats="0/2", booked_seats=2)
        self.context = make_context()

    async def test_toggle_on_empties_the_waitlist_and_refreshes_the_posts(self):
        db.join_waitlist(self.event_id, 7, username="anna")
        update, query = callback_update(f"editadminbook_{self.event_id}", text="Card", message_id=500)
        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()) as update_messages:
            await handle_callback_query(update, self.context)
        event = db.get_event(self.event_id)
        self.assertEqual((event["admin_only_booking"], event["waitlist_count"]), (1, 0))
        update_messages.assert_awaited_once()
        self.assertIn("🔒 Iscrizioni: solo admin", query.message.edit_text.call_args.kwargs["text"])
        menu = query.message.edit_text.call_args.kwargs["reply_markup"]
        self.assertIn(f"editadminbook_{self.event_id}", _buttons(menu))

        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()):
            await handle_callback_query(update, self.context)
        self.assertEqual(db.get_event(self.event_id)["admin_only_booking"], 0)


class TestAdminOnlyRefusedWhileOnEventbrite(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    """Eventbrite would keep selling seats, so admin-only waits until the event is cancelled there."""

    def setUp(self):
        super().setUp()
        self.event_id = create_event(status="approved", title="Pittura", max_seats=10, seats="10/10")
        self.context = make_context()

    def link(self, status):
        db.set_eventbrite_info(self.event_id, eventbrite_event_id="eb1", eventbrite_url="https://eb.example/e/eb1",
                               eventbrite_status=status)

    async def toggle(self):
        update, query = callback_update(f"editadminbook_{self.event_id}", text="Card", message_id=500)
        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()) as update_messages:
            await handle_callback_query(update, self.context)
        return query, update_messages

    async def test_refused_while_bookable_on_eventbrite(self):
        for status in ("live", "unpublished", "closed", "draft"):
            with self.subTest(status=status):
                self.link(status)
                query, update_messages = await self.toggle()
                self.assertIn("Annulla su Eventbrite", query.answer.call_args.args[0])
                self.assertLessEqual(len(query.answer.call_args.args[0]), 200)
                self.assertEqual(db.get_event(self.event_id)["admin_only_booking"], 0)
                update_messages.assert_not_awaited()

    async def test_refused_while_an_eventbrite_publish_is_running(self):
        runtime_state.eventbrite_publishing.add(self.event_id)
        self.addCleanup(runtime_state.eventbrite_publishing.discard, self.event_id)
        await self.toggle()
        self.assertEqual(db.get_event(self.event_id)["admin_only_booking"], 0)

    async def test_allowed_once_cancelled_on_eventbrite_and_turning_off_is_always_allowed(self):
        self.link("canceled")
        await self.toggle()
        self.assertEqual(db.get_event(self.event_id)["admin_only_booking"], 1)
        self.link("live")
        await self.toggle()
        self.assertEqual(db.get_event(self.event_id)["admin_only_booking"], 0)

class TestEditMenuKeepsHiddenLinks(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.event_id = create_event(title="Corso", description='Leggi <a href="https://x.it">qui</a> & poi')
        self.context = make_context()
        self.context.bot.send_message.return_value = MagicMock(message_id=901)
        runtime_state.edit_prompts.clear()
        self.addCleanup(runtime_state.edit_prompts.clear)

    async def test_prompt_shows_the_link_and_the_answer_keeps_it(self):
        update, _query = callback_update(f"editfield_{self.event_id}_desc", text="Card", message_id=500)
        with as_admin_chat():
            await handle_callback_query(update, self.context)
        prompt = self.context.bot.send_message.call_args.kwargs
        self.assertEqual(prompt["parse_mode"], "HTML")
        self.assertIn('Leggi <a href="https://x.it">qui</a> &amp; poi', prompt["text"])

        answer = "Nuova descrizione con il modulo"
        prompt_msg = make_message(text=f"✏️ Modifica evento #{self.event_id} — Descrizione", message_id=901)
        reply = admin_update(text=answer, reply_to=prompt_msg, entities=[text_link(answer, "modulo", "https://f.it")])
        with as_admin_chat(), patch("bot.service.edits.update_event_messages", AsyncMock()):
            await handle_admin_reply(reply, self.context)
        self.assertEqual(db.get_event(self.event_id)["description"],
                         'Nuova descrizione con il <a href="https://f.it">modulo</a>')


if __name__ == "__main__":
    unittest.main()
