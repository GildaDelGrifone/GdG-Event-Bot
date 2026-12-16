import importlib
import pkgutil
import re
import unittest
from datetime import date
from types import SimpleNamespace

import core.db as db
from tests.support.config import patched_config
from tests.support.db import TempDBMixin, create_deep_link_event, create_no_username_event
from utils.templates.event import (
    format_discussion_booking_message, format_event_seats, format_instagram_story, format_public_event_message,
)
from utils.templates.recap import format_contacts, recap_generate_text, recap_links_text
from utils.templates.reminder import format_reminder_dates
from tests.support.db import reminder_event
from utils.templates.public import (
    format_event_mine_entry, format_event_mine_prefix, format_open_seats_count, format_open_seats_day_header,
    format_open_seats_entry, format_open_seats_posted,
)
from utils.templates.wordpress import format_astro_draft_created
from utils.templates.subscribers import format_event_participants_message, format_reservation_subscriber_display
import utils.templates as templates_package


class TestRoleplayTypeFormatting(unittest.TestCase):
    def test_format_public_event_message_rpg(self):
        text = format_public_event_message({
            "title": "D&D Session", "date": "05-09-2026 21:00", "system": "D&D 5e", "host": "Matt Mercer",
            "max_seats": 5, "booked_seats": 2, "is_roleplay": 1,
        })
        self.assertIn("👑 Master: Matt Mercer", text)
        self.assertNotIn("👑 Host:", text)

    def test_format_public_event_message_non_rpg(self):
        text = format_public_event_message({
            "title": "Catan Night", "date": "05-09-2026 21:00", "system": "Settlers of Catan", "host": "Klaus",
            "max_seats": 4, "booked_seats": 1, "is_roleplay": 0,
        })
        self.assertIn("👑 Host: Klaus", text)
        self.assertNotIn("👑 Master:", text)

    def test_format_public_event_message_default_fallback(self):
        text = format_public_event_message({"title": "Boardgame", "host": "Admin"})
        self.assertIn("👑 Host: Admin", text)

    def test_format_public_event_message_bold_title_and_plain_details(self):
        text = format_public_event_message({
            "title": "D&D Session", "date": "05-09-2026 21:00", "system": "D&D 5e", "host": "Matt Mercer",
            "max_seats": 5, "booked_seats": 2, "extra_info": "Portare dadi e scheda", "description": "Avventura epica",
        })
        # Title must use <b> and not **
        self.assertIn("📣 <b>D&amp;D Session</b>", text)
        self.assertNotIn("**", text)
        # Details label must not have ** and must not be bolded
        self.assertIn("\n🏷️ Dettagli:\nPortare dadi e scheda\n", text)
        self.assertNotIn("<b>Dettagli:</b>", text)
        self.assertNotIn("**Dettagli:**", text)

    def test_format_public_event_message_cancelled_bold(self):
        text = format_public_event_message({"title": "Game Night", "status": "cancelled", "max_seats": 4,
                                            "extra_info": "Info extra"})
        self.assertIn("📣 <b>❌ [ANNULLATO] Game Night</b>", text)
        self.assertNotIn("**", text)
        self.assertIn("\n🏷️ Dettagli:\nInfo extra\n", text)

    def test_format_instagram_story_rpg(self):
        text = format_instagram_story({"title": "Call of Cthulhu", "date": "06-09-2026", "system": "CoC 7e",
                                       "host": "Lovecraft", "max_seats": 4, "is_roleplay": True})
        self.assertIn("Master: Lovecraft", text)
        self.assertNotIn("Host: Lovecraft", text)

    def test_format_instagram_story_non_rpg(self):
        text = format_instagram_story({"title": "Terraforming Mars", "date": "06-09-2026", "system": "Board Game",
                                       "host": "Elon", "max_seats": 5, "is_roleplay": False})
        self.assertIn("Host: Elon", text)
        self.assertNotIn("Master: Elon", text)


class TestFormatEventSeats(unittest.TestCase):
    def test_format_event_seats_shows_the_waitlist_only_when_full(self):
        full = {"booked_seats": 5, "max_seats": 5, "status": "approved", "waitlist_count": 2}
        self.assertEqual(format_event_seats(full), "0/5 Completo — ⏳ In attesa: 2")
        self.assertEqual(format_event_seats({**full, "waitlist_count": 0}), "0/5 Completo")

    def test_format_event_seats_limited(self):
        self.assertEqual(format_event_seats({"booked_seats": 2, "max_seats": 5, "status": "approved"}), "3/5")

    def test_format_event_seats_full(self):
        self.assertEqual(format_event_seats({"booked_seats": 5, "max_seats": 5, "status": "approved"}), "0/5 Completo")

    def test_format_event_seats_overbooked(self):
        self.assertEqual(format_event_seats({"booked_seats": 6, "max_seats": 5, "status": "approved"}), "0/5 Completo")

    def test_format_event_seats_unlimited(self):
        self.assertEqual(format_event_seats({"booked_seats": 0, "max_seats": None, "status": "approved"}),
                         "Nessun limite")
        self.assertEqual(format_event_seats({"booked_seats": 3, "max_seats": None, "status": "approved"}),
                         "Nessun limite (Prenotati: 3)")

    def test_format_event_seats_cancelled(self):
        self.assertEqual(format_event_seats({"booked_seats": 2, "max_seats": 4, "status": "cancelled"}),
                         "0/4 [ANNULLATO]")
        self.assertEqual(format_event_seats({"booked_seats": 2, "max_seats": None, "status": "cancelled"}),
                         "0 (Nessun limite) [ANNULLATO]")


class TestOpenSeatsTexts(unittest.TestCase):
    def test_seat_count(self):
        self.assertEqual(format_open_seats_count({"max_seats": 5, "booked_seats": 3}), "2/5")
        self.assertEqual(format_open_seats_count({"max_seats": 5, "booked_seats": None}), "5/5")
        self.assertEqual(format_open_seats_count({"max_seats": None, "booked_seats": 9}), "no limit")

    def test_entry_escapes_the_system_and_omits_it_when_empty(self):
        self.assertEqual(format_open_seats_entry("<b>T</b>", "D&D", "1/4"), "• <b>T</b> (D&amp;D) — 1/4")
        self.assertEqual(format_open_seats_entry("<b>T</b>", "  ", "no limit"), "• <b>T</b> — no limit")
        self.assertEqual(format_open_seats_day_header("Mercoledì 11-11"), "📅 <b>Mercoledì 11-11</b>")

    def test_posted_confirmation(self):
        self.assertIn("(1 evento)", format_open_seats_posted(1))
        self.assertIn("(3 eventi)", format_open_seats_posted(3))


class TestRecapTexts(unittest.TestCase):
    def test_recap_generate_text_event_titles_bold(self):
        events = [
            {"title": "Avventura D&D", "system": "D&D 5e", "booked_seats": 2, "max_seats": 5, "status": "approved"},
            {"title": "Cyberpunk Red", "system": "Cyberpunk", "booked_seats": 0, "max_seats": 4, "status": "cancelled"},
            {"title": "One Shot Giochi Liberi", "system": None, "booked_seats": 3, "max_seats": None,
             "status": "approved"},
        ]
        text = recap_generate_text("Venerdì", "05-09-2026", events)
        self.assertIn("- <b>Avventura D&amp;D</b> (D&amp;D 5e) : 3/5", text)
        self.assertIn("- ❌ <b>Cyberpunk Red</b> (Cyberpunk) : 0/4 [ANNULLATO]", text)
        self.assertIn("- <b>One Shot Giochi Liberi</b> : Nessun limite (Prenotati: 3)", text)

    def test_format_contacts(self):
        self.assertEqual(format_contacts([]), "")
        self.assertEqual(format_contacts(["@a"]), "@a")
        self.assertEqual(format_contacts(["@a", "@b"]), "@a o @b")
        self.assertEqual(format_contacts(["@a", "@b", "@c"]), "@a, @b o @c")

    def test_recap_footer_uses_configured_contacts_and_start_time(self):
        with patched_config(RECAP_CONTACTS=["@Host1"], EVENT_START_TIME="21:00"):
            text = recap_generate_text("Venerdì", "05-09-2026", [])
        self.assertIn("contatta @Host1.", text)
        self.assertIn("Ci vediamo alle 21:00!", text)

    def test_recap_links_text_event_titles_bold_and_linked(self):
        events = [
            {"title": "Avventura D&D", "system": "D&D 5e", "message_link": "https://t.me/c/123/456", "status": "approved"},
            {"title": "Call of Cthulhu", "system": "CoC", "message_link": None, "status": "approved"},
            {"title": "Cancelled Event", "system": "Test", "message_link": "https://t.me/c/123/789", "status": "cancelled"},
        ]
        links_text = recap_links_text(events)
        self.assertIn('- <a href="https://t.me/c/123/456"><b>Avventura D&amp;D</b></a> (D&amp;D 5e)', links_text)
        self.assertIn('- <b>Call of Cthulhu</b> (CoC)', links_text)
        self.assertNotIn("Cancelled Event", links_text)


class TestEventParticipantsMessage(TempDBMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.event = db.get_event(create_deep_link_event())

    def test_format_event_participants_message_empty(self):
        msg = format_event_participants_message(self.event, [])
        self.assertIn("One-Shot D&amp;D &lt;Special&gt;", msg)
        self.assertIn("Posti occupati: <b>0/4</b>", msg)
        self.assertIn("Nessun partecipante iscritto al momento.", msg)

    def test_format_event_participants_message_with_reservations(self):
        reservations = [
            {"username": "mario", "user_id": 101, "seats_booked": 1},
            {"username": "@luigi<boss>", "user_id": 102, "seats_booked": 2},
            {"username": "", "user_id": 103, "seats_booked": 1},
        ]
        msg = format_event_participants_message(self.event, reservations)
        self.assertIn("<b>@mario</b>", msg)
        self.assertIn("<b>@luigi&lt;boss&gt;</b> (2 posti)", msg)
        self.assertIn("<b>ID:103</b>", msg)

    def test_format_event_participants_message_cancelled(self):
        self.event["status"] = "cancelled"
        msg = format_event_participants_message(self.event, [])
        self.assertIn("❌ <i>[ANNULLATO]</i>", msg)


class TestSubscribersWithoutUsername(TempDBMixin, unittest.TestCase):
    def test_format_reservation_subscriber_display(self):
        res1 = {"username": "steucestari", "user_id": 1609031146, "full_name": None}
        self.assertEqual(format_reservation_subscriber_display(res1, as_html=True), "@steucestari")
        self.assertEqual(format_reservation_subscriber_display(res1, as_html=False), "@steucestari")

        res2 = {"username": None, "user_id": 8893283822, "full_name": "Lorenzo Duarte"}
        self.assertEqual(format_reservation_subscriber_display(res2, as_html=True),
                         '<a href="tg://user?id=8893283822">Lorenzo Duarte</a>')
        self.assertEqual(format_reservation_subscriber_display(res2, as_html=False), "Lorenzo Duarte")

        res3 = {"username": "Lorenzo Duarte", "user_id": 8893283822, "full_name": None}
        self.assertEqual(format_reservation_subscriber_display(res3, as_html=True),
                         '<a href="tg://user?id=8893283822">Lorenzo Duarte</a>')
        self.assertEqual(format_reservation_subscriber_display(res3, as_html=False), "Lorenzo Duarte")

        res4 = {"username": "", "user_id": 99999, "full_name": None}
        self.assertEqual(format_reservation_subscriber_display(res4, as_html=True), "ID:99999")
        self.assertEqual(format_reservation_subscriber_display(res4, as_html=False), "ID:99999")

    def test_format_event_participants_message_no_at_for_non_username(self):
        event = db.get_event(create_no_username_event())
        reservations = [
            {"username": "steucestari", "user_id": 1609031146, "full_name": None, "seats_booked": 1},
            {"username": None, "user_id": 8893283822, "full_name": "Lorenzo Duarte", "seats_booked": 1},
            {"username": "ChicoMalo96", "user_id": 297895076, "full_name": None, "seats_booked": 1},
        ]
        msg = format_event_participants_message(event, reservations)

        self.assertIn("<b>@steucestari</b>", msg)
        self.assertIn("<b>@ChicoMalo96</b>", msg)
        self.assertNotIn("@Lorenzo", msg)
        self.assertIn('<b><a href="tg://user?id=8893283822">Lorenzo Duarte</a></b>', msg)


class TestEventbriteTemplates(unittest.TestCase):
    def test_eventbrite_subscribers_are_prefixed_in_both_modes(self):
        res = {"source": "eventbrite", "username": None, "user_id": None, "full_name": "Mario <R.>"}
        self.assertEqual(format_reservation_subscriber_display(res, as_html=True), "🎟️ Mario &lt;R.&gt;")
        self.assertEqual(format_reservation_subscriber_display(res, as_html=False), "🎟️ Mario <R.>")
        self.assertEqual(format_reservation_subscriber_display({"source": "eventbrite"}), "🎟️ Partecipante Eventbrite")

    def test_telegram_subscribers_are_unchanged(self):
        res = {"source": "telegram", "username": "mario", "user_id": 1, "full_name": None}
        self.assertEqual(format_reservation_subscriber_display(res), "@mario")

    def test_participants_message_lists_eventbrite_bookings(self):
        event = {"id": 1, "title": "T", "booked_seats": 3, "max_seats": 4}
        reservations = [
            {"source": "eventbrite", "full_name": "Mario R.", "seats_booked": 2},
            {"source": "telegram", "username": "luigi", "user_id": 2, "seats_booked": 1},
        ]
        message = format_event_participants_message(event, reservations)
        self.assertIn("<b>🎟️ Mario R.</b> (2 posti)", message)
        self.assertIn("<b>@luigi</b>", message)

    def test_discussion_booking_message(self):
        plain = "👇 Gestisci qui la tua prenotazione!"
        self.assertEqual(format_discussion_booking_message({}), plain)
        self.assertEqual(format_discussion_booking_message(None), plain)
        live = {"eventbrite_url": "https://eb.example/e/1?a=1&b=2", "eventbrite_status": "live"}
        self.assertEqual(
            format_discussion_booking_message(live),
            plain + '\n🎟️ Prenota anche su Eventbrite: <a href="https://eb.example/e/1?a=1&amp;b=2">link</a>')
        for status in ("draft", "unpublished", "closed", "canceled", None):
            with self.subTest(status=status):
                self.assertEqual(format_discussion_booking_message({**live, "eventbrite_status": status}), plain)
        self.assertEqual(format_discussion_booking_message({"eventbrite_status": "live"}), plain)


def _load_templates():
    """Every public name of every utils.templates module, in one namespace (names are unique across modules)."""
    names = {}
    for info in pkgutil.iter_modules(templates_package.__path__):
        module = importlib.import_module(f"utils.templates.{info.name}")
        for name, value in vars(module).items():
            if not name.startswith("_") and getattr(value, "__module__", module.__name__) == module.__name__:
                names[name] = value
    return SimpleNamespace(**names)


templates = _load_templates()


class TestAstroDraftMessage(unittest.TestCase):
    def test_links_are_short_labels_and_urls_are_escaped(self):
        text = format_astro_draft_created('https://gh/blob/x?a=1&b="2"', "https://site/serate/y/")

        self.assertEqual(
            text,
            '✅ Bozza creata: <a href="https://gh/blob/x?a=1&amp;b=&quot;2&quot;">Vedi bozza</a>'
            ' · <a href="https://site/serate/y/">Pagina finale</a>',
        )

    def test_visible_text_is_one_short_line(self):
        long_url = "https://github.com/o/r/blob/" + "x" * 200
        text = format_astro_draft_created(long_url, long_url)

        self.assertEqual(re.sub(r"<[^>]+>", "", text), "✅ Bozza creata: Vedi bozza · Pagina finale")


class TestEventMineTemplates(unittest.TestCase):
    def test_entry_shows_the_users_seats_and_links(self):
        entry = format_event_mine_entry(7, "Catan", "05-09-2099", 2, ["<a href=\"x\">Canale Eventi</a>", "👥 Iscritti (1/4)"])

        self.assertEqual(entry, (
            "• <b>Catan</b> (ID 7)\n"
            "  🗓️ Data: 05-09-2099\n"
            "  🪑 Posti prenotati da te: 2\n"
            "  🔗 <a href=\"x\">Canale Eventi</a> | 👥 Iscritti (1/4)\n"
        ))

    def test_prefix_mentions_that_eventbrite_bookings_are_not_included(self):
        prefix = format_event_mine_prefix()

        self.assertIn("Le tue prenotazioni", prefix)
        self.assertIn("Eventbrite", prefix)


class TestMessageCatalogue(unittest.TestCase):
    def test_public_text_constants_are_non_empty_strings(self):
        for name in dir(templates):
            if name.isupper() and not name.startswith("_") and name not in ("CAPTION_LIMIT", "ADMIN_COMMAND_DESCRIPTIONS", "DEFAULT_COMMAND_DESCRIPTIONS", "EDIT_MENU_FIELDS", "REMINDER_EDIT_MENU_FIELDS", "NOTICE_CANCELLED", "NOTICE_REACTIVATED"):
                with self.subTest(name=name):
                    value = getattr(templates, name)
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip())

    def test_command_menu_entries_are_unique_name_description_pairs(self):
        names = [name for name, _ in templates.DEFAULT_COMMAND_DESCRIPTIONS + templates.ADMIN_COMMAND_DESCRIPTIONS]
        self.assertEqual(len(names), len(set(names)))
        for _, description in templates.DEFAULT_COMMAND_DESCRIPTIONS + templates.ADMIN_COMMAND_DESCRIPTIONS:
            self.assertTrue(description)

    def test_seat_helpers_pluralise(self):
        self.assertEqual(templates.format_seats_count(1), "1 posto")
        self.assertEqual(templates.format_seats_count(3), "3 posti")
        self.assertEqual(templates.format_seats_added_verb(1), "Aggiunto 1 posto")
        self.assertEqual(templates.format_seats_removed_verb(2), "Rimossi 2 posti")

    def test_helpers_escape_user_supplied_html(self):
        self.assertIn("&lt;b&gt;", templates.format_eb_poll_booked("<b>", "1 posto", "T"))
        self.assertIn("&lt;i&gt;", templates.format_conflict_item("T", "<i>"))
        self.assertIn("&lt;x&gt;", templates.format_reposts_digest_entry({"id": 1, "title": "<x>"}, date(2026, 10, 9)))
        self.assertIn("&lt;x&gt;", templates.format_schedule_list_entry({"id": 1, "title": "<x>"}))

    def test_overbooking_and_status_messages(self):
        self.assertEqual(templates.format_eb_overbooking(7, 5, 4),
                         "⚠️ Overbooking su #7: 5/4 (prenotazione Eventbrite arrivata in contemporanea).")
        self.assertIn("Ultima prenotazione Telegram: @mario.", templates.format_eb_overbooking(7, 5, 4, "@mario"))
        self.assertIn("annullato su Eventbrite ma attivo su Telegram", templates.format_eb_poll_event_cancelled(3, False))
        self.assertIn("iscritti avvisati da Eventbrite", templates.format_eb_poll_event_cancelled(3, True))

    def test_status_notice_adds_subscribers_only_when_present(self):
        plain = templates.format_status_notice("⚠️", "ANNULLATO", "T", "Iscritti avvisati", "")
        self.assertNotIn("Iscritti avvisati", plain)
        tagged = templates.format_status_notice("⚠️", "ANNULLATO", "T", "Iscritti avvisati", "@a, @b")
        self.assertTrue(tagged.endswith("Iscritti avvisati: @a, @b"))

    def test_keyboard_label_helpers(self):
        self.assertEqual(templates.format_venue_button("Sede", True, True), "✅ Sede (predefinito)")
        self.assertEqual(templates.format_venue_button("Sede", False, False), "Sede")
        self.assertEqual(templates.format_schedule_day_button("Lunedì", True), "✅ Lunedì")
        self.assertEqual(templates.format_schedule_day_button("Lunedì", False), "⬜ Lunedì")
        self.assertEqual(templates.format_eb_orders_to_cancel(1, 3).count("altri"), 0)
        self.assertIn("altri 2 ordini", templates.format_eb_orders_to_cancel(1, 42, hidden=2))


class TestHiddenLinksInEventTexts(unittest.TestCase):
    EVENT = {"title": "Corso", "date": "10-12-2026", "system": "Pittura", "host": "@m", "max_seats": 10,
             "booked_seats": 0, "extra_info": '• Iscrizioni: <a href="https://f.it/?a=1&amp;b=2">modulo</a>',
             "description": "Tom & Jerry <3"}

    def test_public_post_renders_the_link(self):
        text = format_public_event_message(self.EVENT)
        self.assertIn('🏷️ Dettagli:\n• Iscrizioni: <a href="https://f.it/?a=1&amp;b=2">modulo</a>\n', text)
        self.assertIn("📝 Tom &amp; Jerry &lt;3", text)  # an old plain row renders as before

    def test_story_text_is_plain(self):
        text = format_instagram_story(self.EVENT)
        self.assertIn("• Iscrizioni: modulo\n", text)
        self.assertIn("Tom & Jerry <3", text)
        self.assertNotIn("<a", text)


class TestReminderTemplates(unittest.TestCase):
    WEEKEND = dict(date="Sabato 12-12-2026", normalized_date="12-12-2026", end_date="Lunedì 14-12-2026",
                   normalized_end_date="14-12-2026")

    def test_post_has_the_header_the_dates_and_the_free_text_with_its_links(self):
        text = format_public_event_message({**reminder_event(), "status": "approved"})
        self.assertTrue(text.startswith("📌 <b>Promemoria: Natale in Gilda!</b>\n🗓️ Venerdì 25-12-2026 20:45\n"))
        self.assertIn('<a href="https://t.me/+abc">Natale in Gilda</a>', text)
        for field in ("Sistema", "Posti", "Host", "Master", "Dettagli"):
            self.assertNotIn(field, text)

    def test_counts_only_while_signups_are_open(self):
        closed = format_public_event_message({**reminder_event(), "status": "approved", "booked_seats": 3})
        self.assertNotIn("Interessati", closed)
        opened = format_public_event_message({**reminder_event(reminder_signups=1), "status": "approved",
                                              "booked_seats": 3, "maybe_count": 2})
        self.assertIn("🙋 Interessati: 3 · 🤔 Forse: 2", opened)

    def test_participants_list_of_a_reminder_has_the_forse_section(self):
        event = {**reminder_event(reminder_signups=1), "id": 1, "status": "approved", "booked_seats": 1, "maybe_count": 1}
        text = format_event_participants_message(event, [{"username": "anna", "seats_booked": 1}], [],
                                                 [{"username": "bruno", "user_id": 2}])
        self.assertIn("🙋 Interessati: 1 · 🤔 Forse: 1", text)
        self.assertNotIn("Posti occupati", text)
        self.assertIn("<b>🤔 Forse (1):</b>\n1. @bruno", text)

    def test_cancelled_and_multi_day_posts(self):
        text = format_public_event_message({**reminder_event(**self.WEEKEND), "status": "cancelled"})
        self.assertIn("❌ [ANNULLATO] Promemoria: Natale in Gilda!", text)
        self.assertIn("🗓️ Dal Sabato 12-12-2026 al Lunedì 14-12-2026", text)
        self.assertEqual(format_reminder_dates(reminder_event(**self.WEEKEND)),
                         "dal Sabato 12-12-2026 al Lunedì 14-12-2026")

    def test_discussion_reply_has_no_booking_text_and_the_eventbrite_link_when_live(self):
        reminder = reminder_event(eventbrite_url="https://eb/x", eventbrite_status="live")
        text = format_discussion_booking_message(reminder)
        self.assertIn("📌 Promemoria: <b>Natale in Gilda!</b>", text)
        self.assertIn('Iscriviti su Eventbrite: <a href="https://eb/x">link</a>', text)
        self.assertNotIn("prenotazione", text)
        self.assertNotIn("Eventbrite", format_discussion_booking_message(reminder_event()))

    def test_recap_lists_reminders_after_the_tables_in_italics(self):
        table = {"title": "Catan", "system": "Board Game", "max_seats": 4, "booked_seats": 1, "status": "approved",
                 "message_link": "https://t.me/c/1"}
        reminder = {**reminder_event(), "status": "approved", "message_link": "https://t.me/c/2"}
        text = recap_generate_text("Venerdì", "25-12-2026", [reminder, table])
        self.assertLess(text.index("Catan"), text.index("📌 <i>Promemoria: Natale in Gilda!</i>"))
        links = recap_links_text([reminder, table])
        self.assertLess(links.index("Catan"), links.index("📌 <i>"))
        self.assertIn('<i><a href="https://t.me/c/2"><b>Natale in Gilda!</b></a></i>', links)


if __name__ == "__main__":
    unittest.main()
