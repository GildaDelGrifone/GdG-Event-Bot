import unittest
from unittest.mock import patch

import core.db as db
from bot.keyboards import (
    get_approval_keyboard,
    get_approved_event_keyboard,
    get_cancel_confirmation_keyboard,
    get_cancelled_event_keyboard,
    get_delete_confirmation_keyboard,
    get_edit_menu_keyboard,
    get_event_mine_keyboard,
    get_reminder_keyboard,
    get_eventbrite_cancel_confirmation_keyboard,
    get_event_booking_keyboard,
    get_schedule_repost_keyboard,
    get_subscribers_management_keyboard,
)
from bot.state import runtime_state
from tests.support.config import eventbrite_credentials, patched_config
from tests.support.db import (
    TempDBMixin, create_deep_link_event, create_no_username_event, create_reminder, create_subscribed_event,
)


def callbacks(keyboard):
    return [btn.callback_data for row in keyboard.inline_keyboard for btn in row]


class TestScheduleKeyboard(unittest.TestCase):
    def test_active_days_checked_by_key_or_name(self):
        rows = get_schedule_repost_keyboard(3, ["Lunedì", "ven"]).inline_keyboard
        labels = [b.text for b in rows[0] + rows[1]]
        self.assertEqual(labels, ["✅ Lunedì", "⬜ Mercoledì", "✅ Venerdì", "⬜ Sabato", "⬜ Domenica"])
        self.assertEqual(rows[0][0].callback_data, "sched_toggle_3_lun")


class TestEventKeyboards(TempDBMixin, unittest.TestCase):
    def test_keyboards_structure(self):
        # The classic layout, i.e. what the bot shows while Eventbrite is not configured
        config_patch = patched_config(EVENTBRITE_TOKEN=None, EVENTBRITE_ORGANIZATION_ID=None, EVENTBRITE_VENUE_ID=None)
        config_patch.__enter__()
        self.addCleanup(config_patch.__exit__, None, None, None)
        event_id = create_subscribed_event()

        appr_kb = get_approval_keyboard(event_id)
        self.assertEqual(len(appr_kb.inline_keyboard), 2)
        self.assertEqual(appr_kb.inline_keyboard[1][0].callback_data, f"manage_subs_{event_id}")
        appr_callbacks = callbacks(appr_kb)
        self.assertIn(f"publish_event_{event_id}", appr_callbacks)
        self.assertIn(f"discard_event_{event_id}", appr_callbacks)
        self.assertNotIn(f"cancel_event_{event_id}", appr_callbacks)

        approved_kb = get_approved_event_keyboard(event_id)
        self.assertEqual(approved_kb.inline_keyboard[0][0].callback_data, f"cancel_event_{event_id}")
        self.assertEqual(approved_kb.inline_keyboard[0][1].callback_data, f"manage_subs_{event_id}")

        cancelled_kb = get_cancelled_event_keyboard(event_id)
        self.assertEqual(cancelled_kb.inline_keyboard[0][0].callback_data, f"reactivate_event_{event_id}")
        self.assertEqual(cancelled_kb.inline_keyboard[0][1].callback_data, f"manage_subs_{event_id}")
        self.assertEqual(cancelled_kb.inline_keyboard[1][0].callback_data, f"delete_event_{event_id}")

        subs_kb = get_subscribers_management_keyboard(event_id, db.get_reservations_for_event(event_id))
        self.assertTrue(any("sub_inc_" in data for data in callbacks(subs_kb)))
        self.assertTrue(any("sub_dec_" in data for data in callbacks(subs_kb)))

    def test_get_subscribers_management_keyboard_no_at_for_non_username(self):
        event_id = create_no_username_event()
        reservations = [
            {"id": 1, "username": None, "user_id": 8893283822, "full_name": "Lorenzo Duarte", "seats_booked": 1},
        ]
        kb = get_subscribers_management_keyboard(event_id, reservations)
        btn_texts = [btn.text for row in kb.inline_keyboard for btn in row]
        for t in btn_texts:
            self.assertNotIn("@Lorenzo", t)
        self.assertTrue(any("Lorenzo Dua…" in t for t in btn_texts))


class TestBookingKeyboard(TempDBMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.event_id = create_deep_link_event()

    def test_booking_keyboard_without_bot_username(self):
        with patched_config(TELEGRAM_BOT_USERNAME=None):
            kb = get_event_booking_keyboard(self.event_id)
            self.assertEqual(len(kb.inline_keyboard), 1)
            row = kb.inline_keyboard[0]
            self.assertEqual(len(row), 2)
            self.assertEqual(row[0].text, "➕ Prenota")
            self.assertEqual(row[0].callback_data, f"book_{self.event_id}")
            self.assertEqual(row[1].text, "➖ Annulla")
            self.assertEqual(row[1].callback_data, f"unbook_{self.event_id}")

    def test_booking_keyboard_with_bot_username(self):
        kb = get_event_booking_keyboard(self.event_id, bot_username="GdG_Event_bot")
        self.assertEqual(len(kb.inline_keyboard), 1)
        row = kb.inline_keyboard[0]
        self.assertEqual(len(row), 3)
        self.assertEqual(row[0].text, "➕ Prenota")
        self.assertEqual(row[0].callback_data, f"book_{self.event_id}")
        self.assertEqual(row[1].text, "👥 Lista")
        self.assertEqual(row[1].url, f"https://t.me/GdG_Event_bot?start=subs_{self.event_id}")
        self.assertEqual(row[2].text, "➖ Annulla")

    def test_a_private_table_shows_sold_out_not_the_waitlist(self):
        event = {**db.get_event(self.event_id), "booked_seats": 0, "max_seats": 0, "seats": "0/0 Completo"}
        row = get_event_booking_keyboard(self.event_id, event=event, bot_username="GdG_Event_bot").inline_keyboard[0]
        self.assertEqual((row[0].text, row[0].callback_data), ("🚫 Esauriti", f"full_{self.event_id}"))
        self.assertEqual(row[2].callback_data, f"unbook_{self.event_id}")

    def test_booking_keyboard_with_at_prefix_bot_username(self):
        row = get_event_booking_keyboard(self.event_id, bot_username="@GdG_Event_bot").inline_keyboard[0]
        self.assertEqual(row[1].url, f"https://t.me/GdG_Event_bot?start=subs_{self.event_id}")

    def test_booking_keyboard_when_full(self):
        event = db.get_event(self.event_id)
        event["booked_seats"] = 4
        event["max_seats"] = 4

        row = get_event_booking_keyboard(self.event_id, event=event, bot_username="GdG_Event_bot").inline_keyboard[0]
        self.assertEqual(len(row), 3)
        self.assertEqual(row[0].text, "⏳ Lista d'attesa")
        self.assertEqual(row[0].callback_data, f"full_{self.event_id}")
        self.assertEqual(row[1].text, "👥 Lista")
        self.assertEqual(row[2].text, "➖ Annulla")


EB_EVENT = {"eventbrite_event_id": "eb1"}


class TestEventbriteKeyboards(unittest.TestCase):
    def rows(self, keyboard):
        return [[(b.text, b.callback_data, b.url) for b in row] for row in keyboard.inline_keyboard]

    def test_unconfigured_keyboards_are_exactly_as_before(self):
        with patched_config(EVENTBRITE_TOKEN=None, EVENTBRITE_ORGANIZATION_ID=None, EVENTBRITE_VENUE_ID=None):
            self.assertEqual(len(get_approval_keyboard(5).inline_keyboard), 2)
            # [✏️ Modifica] is the only row added since
            self.assertEqual(len(get_approved_event_keyboard(5).inline_keyboard), 2)
            self.assertEqual(len(get_approved_event_keyboard(5, EB_EVENT).inline_keyboard), 2)
            self.assertEqual(get_approved_event_keyboard(5).inline_keyboard[-1][0].callback_data, "editmenu_5")

    def test_pending_card_offers_publish_plus_eventbrite_by_default(self):
        with eventbrite_credentials(), patch.object(runtime_state, "eventbrite_only", False):
            rows = self.rows(get_approval_keyboard(5))
        self.assertEqual([b[0] for b in rows[0]], ["Publish", "Discard"])
        self.assertEqual(rows[1], [("🚀 Publish + Eventbrite", "publish_eb_event_5", None)])
        self.assertEqual(rows[2][0][1], "manage_subs_5")

    def test_eventbrite_only_mode_hides_the_telegram_publish_buttons(self):
        with eventbrite_credentials(), patch.object(runtime_state, "eventbrite_only", True):
            rows = self.rows(get_approval_keyboard(5))
        self.assertEqual(rows[0], [("Discard", "discard_event_5", None)])
        self.assertEqual(rows[1], [("🚀 Telegram + EB", "publish_eb_event_5", None),
                                   ("🎟️ Solo Eventbrite", "publish_eb_only_5", None)])
        self.assertEqual(rows[2][0][1], "manage_subs_5")

    def test_eventbrite_only_mode_changes_nothing_without_eventbrite(self):
        with patched_config(EVENTBRITE_TOKEN=None, EVENTBRITE_ORGANIZATION_ID=None, EVENTBRITE_VENUE_ID=None), \
                patch.object(runtime_state, "eventbrite_only", True):
            rows = self.rows(get_approval_keyboard(5))
        self.assertEqual([b[0] for b in rows[0]], ["Publish", "Discard"])
        self.assertEqual(len(rows), 2)

    def test_approved_card_offers_to_publish_until_the_event_is_linked(self):
        with eventbrite_credentials():
            self.assertEqual(self.rows(get_approved_event_keyboard(5))[1],
                             [("🎟️ Pubblica su Eventbrite", "eb_publish_5", None)])
            self.assertEqual(self.rows(get_approved_event_keyboard(5, {"eventbrite_event_id": None}))[1],
                             [("🎟️ Pubblica su Eventbrite", "eb_publish_5", None)])
            self.assertEqual(self.rows(get_approved_event_keyboard(5, EB_EVENT))[1],
                             [("🎟️ Eventbrite", None, "https://www.eventbrite.com/events/eb1/dashboard/?eid=eb1")])

    def test_second_row_offers_the_eventbrite_only_action_for_the_current_state(self):
        dashboard = ("🎟️ Eventbrite", None, "https://www.eventbrite.com/events/eb1/dashboard/?eid=eb1")
        cases = {
            "live": ("🚫 Annulla su Eventbrite", "eb_cancel_ask_5", None),
            "unpublished": ("🚫 Annulla su Eventbrite", "eb_cancel_ask_5", None),
            "closed": ("🔁 Completa annullamento", "eb_cancel_retry_5", None),
            "canceled": ("🎟️ Ricrea su Eventbrite", "eb_recreate_5", None),
        }
        with eventbrite_credentials():
            for status, action in cases.items():
                with self.subTest(status=status):
                    event = {"eventbrite_event_id": "eb1", "eventbrite_status": status}
                    rows = self.rows(get_approved_event_keyboard(5, event))
                    self.assertEqual(rows[1], [dashboard, action])
                    self.assertEqual(rows[0][0][1], "cancel_event_5")  # the Telegram cancel stays on row one
            draft = {"eventbrite_event_id": "eb1", "eventbrite_status": "draft"}
            self.assertEqual(self.rows(get_approved_event_keyboard(5, draft))[1], [dashboard])

    def test_eventbrite_rows_become_a_single_button_opening_their_order(self):
        reservations = [
            {"id": 1, "username": "mario", "user_id": 7, "seats_booked": 1, "source": "telegram"},
            {"id": 2, "username": None, "user_id": None, "full_name": "Mario R.", "seats_booked": 2, "source": "eventbrite",
             "eventbrite_order_id": "111"},
            {"id": 3, "username": None, "user_id": None, "full_name": "Alessandro Montanari", "seats_booked": 1,
             "source": "eventbrite", "eventbrite_order_id": "222"},
        ]
        rows = self.rows(get_subscribers_management_keyboard(5, reservations, event=EB_EVENT))
        self.assertEqual([b[1] for b in rows[0]], ["sub_dec_5_1", "sub_inc_5_1"])
        self.assertEqual(rows[1], [("🎟️ Mario R. (2)", None, "https://www.eventbrite.com/organizations/orders/111")])
        self.assertEqual(rows[2], [("🎟️ Alessandro … (1)", None, "https://www.eventbrite.com/organizations/orders/222")])
        flat = [b for row in rows for b in row]
        self.assertFalse(any(b[1] and b[1].startswith(("sub_inc_5_2", "sub_dec_5_2", "sub_inc_5_3")) for b in flat))
        self.assertEqual(rows[-2][0][1], "sub_addnew_5")

    def test_eventbrite_rows_without_an_order_id_get_no_buttons(self):
        reservations = [{"id": 2, "full_name": "Mario R.", "seats_booked": 2, "source": "eventbrite"}]
        rows = self.rows(get_subscribers_management_keyboard(5, reservations))
        self.assertEqual(len(rows), 2)  # only "Aggiungi" and "Aggiorna/Chiudi"

class TestCancelConfirmationKeyboard(TempDBMixin, unittest.TestCase):
    def rows(self, event_id):
        return [[(b.text, b.callback_data) for b in row] for row in get_cancel_confirmation_keyboard(event_id).inline_keyboard]

    def test_plain_event(self):
        event_id = create_subscribed_event()
        self.assertEqual(self.rows(event_id), [[("✅ Sì, annulla", f"cancel_confirm_{event_id}"),
                                                ("↩️ Indietro", f"cancel_abort_{event_id}")]])

    def test_same_label_with_eventbrite_bookings(self):
        event_id = create_subscribed_event()
        db.apply_eventbrite_order(event_id, "o1", "Mario R.", 1)
        self.assertEqual(self.rows(event_id)[0][0], ("✅ Sì, annulla", f"cancel_confirm_{event_id}"))



class TestDeleteConfirmationKeyboard(unittest.TestCase):
    def test_confirm_and_back(self):
        rows = [[(b.text, b.callback_data) for b in row] for row in get_delete_confirmation_keyboard(5).inline_keyboard]
        self.assertEqual(rows, [[("✅ Sì, elimina per sempre", "delete_confirm_5"), ("↩️ Indietro", "delete_abort_5")]])


class TestCommandConfirmationKeyboards(unittest.TestCase):
    """The prompts of /event_cancel, /event_cancel_eventbrite and /event_delete mark their callbacks with _cmd."""

    def callbacks(self, markup):
        return [b.callback_data for row in markup.inline_keyboard for b in row]

    def test_command_marker(self):
        self.assertEqual(self.callbacks(get_cancel_confirmation_keyboard(5, from_command=True)),
                         ["cancel_confirm_5_cmd", "cancel_abort_5_cmd"])
        self.assertEqual(self.callbacks(get_eventbrite_cancel_confirmation_keyboard(5, from_command=True)),
                         ["eb_cancel_do_5_cmd", "cancel_abort_5_cmd"])
        self.assertEqual(self.callbacks(get_delete_confirmation_keyboard(5, from_command=True)),
                         ["delete_confirm_5_cmd", "delete_abort_5_cmd"])



class TestAdminOnlyBookingKeyboards(TempDBMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.event_id = create_deep_link_event()
        db.update_event_field(self.event_id, "admin_only_booking", 1)
        self.event = db.get_event(self.event_id)

    def test_public_post_has_no_booking_or_release_button(self):
        row = get_event_booking_keyboard(self.event_id, event=self.event, bot_username="GdG_Event_bot").inline_keyboard[0]
        self.assertEqual([(b.text, b.callback_data) for b in row],
                         [("🔒 Iscrizioni tramite admin", f"adminbook_{self.event_id}"), ("👥 Lista", None)])

    def test_a_full_admin_only_event_still_shows_the_info_button(self):
        event = {**self.event, "booked_seats": 4, "max_seats": 4}
        row = get_event_booking_keyboard(self.event_id, event=event, bot_username="GdG_Event_bot").inline_keyboard[0]
        self.assertEqual([b.callback_data for b in row], [f"adminbook_{self.event_id}", None])

    def test_private_chat_buttons_drop_the_release(self):
        event = {**self.event, "date": "10-12-2099 21:00", "normalized_date": "10-12-2099"}
        reminder = get_reminder_keyboard(event)
        self.assertNotIn(f"dmunbook_{self.event_id}", [b.callback_data for row in reminder.inline_keyboard for b in row])
        mine = get_event_mine_keyboard([event])
        self.assertNotIn(f"mineunbook_{self.event_id}", [b.callback_data for row in mine.inline_keyboard for b in row])

    def test_edit_menu_toggle_shows_the_current_mode(self):
        labels = {b.callback_data: b.text for row in get_edit_menu_keyboard(self.event).inline_keyboard for b in row}
        self.assertEqual(labels[f"editadminbook_{self.event_id}"], "🔒 Iscrizioni: solo admin → libere")

    def test_approved_card_does_not_offer_eventbrite(self):
        with eventbrite_credentials():
            kb = get_approved_event_keyboard(self.event_id, self.event)
        self.assertNotIn(f"eb_publish_{self.event_id}", [b.callback_data for row in kb.inline_keyboard for b in row])


class TestReminderKeyboards(TempDBMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.reminder = db.get_event(create_reminder(status="approved"))

    def test_no_booking_buttons(self):
        self.assertIsNone(get_event_booking_keyboard(self.reminder["id"], event=self.reminder, bot_username="bot"))

    def test_edit_menu_has_only_the_reminder_fields(self):
        rows = get_edit_menu_keyboard(self.reminder).inline_keyboard
        labels = [button.text for row in rows for button in row]
        self.assertEqual(labels[:4], ["Titolo", "Inizio", "Fine", "Testo"])
        self.assertEqual(len(labels), 6)  # plus 🙋 Adesioni and ↩️ Indietro: no type or admin-only toggle
        self.assertEqual(rows[-2][0].callback_data, f"editinterest_{self.reminder['id']}")
        self.assertIn("chiuse", rows[-2][0].text)
        self.assertEqual(rows[-1][0].callback_data, f"editback_{self.reminder['id']}")

    def test_open_signups_show_ci_saro_forse_lista_and_non_vengo_piu(self):
        reminder = {**self.reminder, "reminder_signups": 1}
        rows = get_event_booking_keyboard(reminder["id"], event=reminder, bot_username="bot").inline_keyboard
        rid = reminder["id"]
        self.assertEqual([b.callback_data for b in rows[0]], [f"remjoin_{rid}", f"remmaybe_{rid}"])
        self.assertEqual([b.text for b in rows[0]], ["🙋 Ci sarò", "🤔 Forse"])
        self.assertEqual(rows[1][0].url, f"https://t.me/bot?start=subs_{rid}")
        self.assertEqual(rows[1][1].callback_data, f"remleave_{rid}")
        self.assertIn("aperte", get_edit_menu_keyboard(reminder).inline_keyboard[-2][0].text)

    def test_dm_keyboard_offers_non_vengo_piu_only_while_signups_are_open(self):
        closed = get_reminder_keyboard(self.reminder).inline_keyboard[0]
        self.assertEqual([b.text for b in closed], ["📅 Calendario"])
        opened = get_reminder_keyboard({**self.reminder, "reminder_signups": 1}).inline_keyboard[0]
        self.assertEqual((opened[0].text, opened[0].callback_data), ("➖ Non vengo più", f"dmunbook_{self.reminder['id']}"))


if __name__ == "__main__":
    unittest.main()
