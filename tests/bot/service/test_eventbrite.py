import asyncio
import os
import unittest
from contextlib import ExitStack
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import core.db as db
from bot.service import eventbrite as service
from bot.service.eventbrite import cancel, common, publish, sync
from bot.state import runtime_state
from core.eventbrite import EventbriteError
from tests.support.config import as_admin_chat, eventbrite_credentials
from tests.support.db import TempDBMixin, create_event
from tests.support.images import image_file
from tests.support.telegram import ADMIN_CHAT_ID, make_context

PATCHED = (
    "create_event", "update_event", "publish_event", "unpublish_event", "cancel_event", "set_description",
    "create_free_ticket_class", "update_ticket_quantity", "update_ticket_capacity", "upload_logo", "fetch_active_orders",
    "add_event_to_collection", "remove_event_from_collection",
)
ADMIN = int(ADMIN_CHAT_ID)
SUBMODULES = (common, publish, sync, cancel)


class EventbriteServiceCase(TempDBMixin, unittest.IsolatedAsyncioTestCase):
    """Approved events dated in 2099, Eventbrite configured, every core.eventbrite call mocked where it is used."""

    def setUp(self):
        super().setUp()
        stack = ExitStack()
        stack.enter_context(eventbrite_credentials())
        stack.enter_context(as_admin_chat())
        self.addCleanup(stack.close)
        self.context = make_context()
        self.mocks = {}
        for name in PATCHED:
            # One mock per name, installed in every submodule that calls it
            self.mocks[name] = MagicMock()
            for module in SUBMODULES:
                if hasattr(module, name):
                    patcher = patch.object(module, name, self.mocks[name])
                    patcher.start()
                    self.addCleanup(patcher.stop)
        self.mocks["create_event"].return_value = {"id": "eb1", "url": "https://eventbrite.example/e/eb1"}
        self.mocks["create_free_ticket_class"].return_value = {"id": "tc1"}
        self.mocks["publish_event"].return_value = True
        self.mocks["unpublish_event"].return_value = True
        self.mocks["cancel_event"].return_value = True
        self.mocks["upload_logo"].return_value = "media1"
        self.mocks["set_description"].side_effect = lambda eb_id, modules, version: version
        self.mocks["fetch_active_orders"].return_value = {}
        update_patch = patch("bot.service.posts.update_event_messages", new_callable=AsyncMock)
        self.update_messages = update_patch.start()
        self.addCleanup(update_patch.stop)

    def make_event(self, status="approved", **overrides):
        fields = dict(title="Avventura", date="Venerdì 06-11-2099 21:00", normalized_date="06-11-2099", system="D&D 5e",
                      host="DM", seats="4/4", booked_seats=0, max_seats=4, description="Una storia", is_roleplay=1)
        event_id = create_event(status=status, **{**fields, **overrides})
        db.update_event_field(event_id, "admin_message_id", 500)
        return event_id

    def link(self, event_id, **info):
        db.set_eventbrite_info(event_id, **{
            "eventbrite_event_id": "eb1", "eventbrite_url": "https://eventbrite.example/e/eb1",
            "eventbrite_ticket_class_id": "tc1", "eventbrite_status": "live", "eventbrite_quantity_total": 4,
            "eventbrite_content_version": 1, **info,
        })

    def texts(self):
        return [call.kwargs["text"] for call in self.context.bot.send_message.call_args_list]

    def no_http(self):
        for name in PATCHED:
            self.mocks[name].assert_not_called()


class TestPublish(EventbriteServiceCase):
    async def test_happy_path_runs_the_steps_in_order_and_stores_the_ids(self):
        image = image_file(self.temp_dir.name, "poster.jpg", 400, 300)
        event_id = self.make_event(image_path=image)
        manager = MagicMock()
        steps = ("create_event", "create_free_ticket_class", "upload_logo", "update_event", "set_description",
                 "publish_event")
        for name in steps:
            manager.attach_mock(self.mocks[name], name)

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual([call[0] for call in manager.mock_calls], list(steps))
        event = db.get_event(event_id)
        self.assertEqual(
            (event["eventbrite_event_id"], event["eventbrite_url"], event["eventbrite_ticket_class_id"],
             event["eventbrite_status"], event["eventbrite_quantity_total"], event["eventbrite_content_version"]),
            ("eb1", "https://eventbrite.example/e/eb1", "tc1", "live", 4, 1))
        self.assertEqual(self.mocks["create_free_ticket_class"].call_args.args[:2], ("eb1", 4))
        self.assertEqual(self.mocks["update_event"].call_args.args, ("eb1", {"logo_id": "media1"}))
        self.assertEqual(self.mocks["set_description"].call_args.args[2], 1)
        self.assertIn("✅ Evento pubblicato su Eventbrite: https://eventbrite.example/e/eb1", self.texts())
        self.update_messages.assert_awaited_once_with(self.context, event_id)

    async def test_an_admin_only_event_is_not_published(self):
        event_id = self.make_event()
        db.update_event_field(event_id, "admin_only_booking", 1)
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.no_http()
        self.assertIn("solo tramite admin", self.texts()[0])
        self.assertIsNone(db.get_event(event_id)["eventbrite_event_id"])

    async def test_admin_card_gets_the_eventbrite_button_from_the_stored_message_id(self):
        event_id = self.make_event()
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        edit = self.context.bot.edit_message_reply_markup
        edit.assert_awaited_once()
        self.assertEqual((edit.call_args.kwargs["chat_id"], edit.call_args.kwargs["message_id"]), (ADMIN_CHAT_ID, 500))
        buttons = [b for row in edit.call_args.kwargs["reply_markup"].inline_keyboard for b in row]
        self.assertIn("https://www.eventbrite.com/events/eb1/dashboard/?eid=eb1", [b.url for b in buttons])

    async def test_logo_failure_is_only_a_warning(self):
        image = image_file(self.temp_dir.name, "poster.jpg", 400, 300)
        event_id = self.make_event(image_path=image)
        self.mocks["upload_logo"].side_effect = EventbriteError(400, "BAD_IMAGE", "nope")

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")
        self.assertTrue(any(t.startswith("⚠️ Logo non caricato") for t in self.texts()))
        self.mocks["publish_event"].assert_called_once()
        logo_call = next(c for c in self.context.bot.send_message.call_args_list
                         if c.kwargs["text"].startswith("⚠️ Logo non caricato"))
        self.assertEqual(logo_call.kwargs["text"], "⚠️ Logo non caricato su Eventbrite (nope)")
        button = logo_call.kwargs["reply_markup"].inline_keyboard[0][0]
        self.assertEqual((button.text, button.callback_data), ("🖼️ Riprova caricamento logo", f"eb_logo_{event_id}"))

    async def test_no_logo_call_without_an_image_file(self):
        event_id = self.make_event(image_path=os.path.join(self.temp_dir.name, "missing.jpg"))
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.mocks["upload_logo"].assert_not_called()

    async def test_failure_leaves_a_draft_and_the_retry_resumes_it(self):
        event_id = self.make_event()
        self.mocks["create_free_ticket_class"].side_effect = EventbriteError(500, "SERVER_ERROR", "boom")

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        event = db.get_event(event_id)
        self.assertEqual((event["eventbrite_event_id"], event["eventbrite_status"]), ("eb1", "draft"))
        self.assertTrue(any("pubblicazione fallita" in t for t in self.texts()))
        self.mocks["publish_event"].assert_not_called()

        self.mocks["create_free_ticket_class"].side_effect = None
        self.mocks["create_free_ticket_class"].return_value = {"id": "tc1"}
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.mocks["create_event"].assert_called_once()  # not created twice
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")

    async def test_a_draft_deleted_by_hand_is_created_again_once(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_status="draft", eventbrite_event_id="old1")
        # the first step on the old draft fails with NOT_FOUND, everything after the re-creation works
        self.mocks["set_description"].side_effect = [EventbriteError(404, "NOT_FOUND", ""), 1]

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.mocks["create_event"].assert_called_once()
        event = db.get_event(event_id)
        self.assertEqual((event["eventbrite_event_id"], event["eventbrite_status"]), ("eb1", "live"))
        self.assertIn("✅ Evento pubblicato", " ".join(self.texts()))

    async def test_a_second_not_found_is_reported(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_status="draft", eventbrite_event_id="old1")
        self.mocks["set_description"].side_effect = EventbriteError(404, "NOT_FOUND", "")

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual(self.mocks["create_event"].call_count, 1)  # re-created once, not in a loop
        self.assertTrue(any("pubblicazione fallita" in t for t in self.texts()))

    async def test_resume_skips_the_ticket_class_and_bumps_the_description_version(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_status="draft", eventbrite_content_version=1)

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.mocks["create_event"].assert_not_called()
        self.mocks["create_free_ticket_class"].assert_not_called()
        self.assertEqual(self.mocks["set_description"].call_args.args[2], 2)
        self.assertEqual(db.get_event(event_id)["eventbrite_content_version"], 2)
        self.mocks["publish_event"].assert_called_once_with("eb1")

    async def test_already_live_replies_with_the_existing_link(self):
        event_id = self.make_event()
        self.link(event_id)

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.no_http()
        self.assertEqual(self.texts(), ["ℹ️ Evento già pubblicato su Eventbrite: https://eventbrite.example/e/eb1"])

    async def test_a_zero_zero_completo_event_is_published_sold_out(self):
        event_id = self.make_event(seats="0/0 Completo", max_seats=0)

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual(self.mocks["create_free_ticket_class"].call_args.args[:2], ("eb1", 1))
        self.assertTrue(self.mocks["create_free_ticket_class"].call_args.kwargs["closed"])
        self.mocks["publish_event"].assert_called_once_with("eb1")
        event = db.get_event(event_id)
        self.assertEqual((event["eventbrite_status"], event["eventbrite_quantity_total"]), ("live", 0))
        self.assertIn("✅ Evento pubblicato su Eventbrite", self.texts()[0])
        self.assertIn("Evento esaurito", self.texts()[0])
        self.context.bot.edit_message_text.assert_not_called()  # the admin card keeps its buttons

    async def test_an_event_fully_booked_on_telegram_is_published_sold_out(self):
        event_id = self.make_event(max_seats=2, seats="2/2")
        db.book_seat(event_id, 1, username="a")
        db.book_seat(event_id, 2, username="b")

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.assertTrue(self.mocks["create_free_ticket_class"].call_args.kwargs["closed"])
        self.assertEqual(db.get_event(event_id)["eventbrite_quantity_total"], 0)

    async def test_a_sold_out_event_reopens_when_a_seat_frees_up(self):
        event_id = self.make_event(seats="0/0 Completo", max_seats=0)
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        db.update_event_field(event_id, "max_seats", 2)

        await service.sync_eventbrite(self.context, db.get_event(event_id))

        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 2, 0, ANY)

    async def test_allowed_for_an_unlimited_event_using_the_configured_capacity(self):
        event_id = self.make_event(max_seats=None, seats="no limit")

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual(self.mocks["create_free_ticket_class"].call_args.args[:2], ("eb1", 50))
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")

    async def test_partially_booked_event_publishes_the_remaining_seats(self):
        event_id = self.make_event(max_seats=4)
        db.book_seat(event_id, 1, username="a")

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual(self.mocks["create_free_ticket_class"].call_args.args[:2], ("eb1", 3))

    async def test_preconditions(self):
        past = self.make_event(date="Venerdì 06-11-2020 21:00", normalized_date="06-11-2020")
        pending = self.make_event(status="pending")
        for event_id in (past, pending, 999):
            await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.no_http()
        texts = self.texts()
        self.assertEqual(texts[0], "❌ Eventbrite: data nel passato")
        self.assertIn("deve essere pubblicato su Telegram", texts[1])
        self.assertEqual(texts[2], "❌ Evento #999 non trovato")

    async def test_not_configured(self):
        event_id = self.make_event()
        with eventbrite_credentials(EVENTBRITE_TOKEN=None):
            await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.no_http()
        self.assertEqual(self.texts(), ["❌ Eventbrite non configurato"])

    async def test_canceled_eventbrite_event_offers_the_recreate_button(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_status="canceled")

        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)

        self.no_http()
        markup = self.context.bot.send_message.call_args.kwargs["reply_markup"]
        self.assertEqual(markup.inline_keyboard[0][0].callback_data, f"eb_recreate_{event_id}")

    async def test_recreate_clears_the_old_event_and_publishes_a_new_one(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_status="canceled", eventbrite_event_id="old")

        await service.recreate_on_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual(self.mocks["create_event"].call_count, 1)
        event = db.get_event(event_id)
        self.assertEqual((event["eventbrite_event_id"], event["eventbrite_status"]), ("eb1", "live"))


class TestSync(EventbriteServiceCase):
    def event(self, event_id):
        return db.get_event(event_id)

    async def test_skips_unlinked_disabled_canceled_and_draft_events(self):
        unlinked = self.make_event()
        await service.sync_eventbrite(self.context, self.event(unlinked), content_changed=True)

        for status in ("canceled", "draft"):
            event_id = self.make_event()
            self.link(event_id, eventbrite_status=status, eventbrite_quantity_total=99)
            await service.sync_eventbrite(self.context, self.event(event_id), content_changed=True)

        disabled = self.make_event()
        self.link(disabled, eventbrite_quantity_total=99)
        with eventbrite_credentials(EVENTBRITE_TOKEN=None):
            await service.sync_eventbrite(self.context, self.event(disabled), content_changed=True)

        self.no_http()

    async def test_sync_of_an_event_deleted_by_hand_unlinks_it(self):
        event_id = self.make_event()
        self.link(event_id)
        db.book_seat(event_id, 1, username="a")
        self.mocks["update_ticket_capacity"].side_effect = EventbriteError(404, "NOT_FOUND", "")

        await service.sync_eventbrite(self.context, db.get_event(event_id))

        self.assertIsNone(db.get_event(event_id)["eventbrite_event_id"])
        self.assertEqual(len(self.texts()), 1)
        self.assertIn("eliminato su Eventbrite", self.texts()[0])
        self.assertIn("Pubblica su Eventbrite", self.texts()[0])
        self.assertFalse(any("Sync Eventbrite fallita" in t for t in self.texts()))

    async def test_unchanged_quantity_makes_no_call(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_quantity_total=4)
        await service.sync_eventbrite(self.context, self.event(event_id))
        self.no_http()

    async def test_telegram_booking_lowers_the_eventbrite_quantity(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_quantity_total=4)
        db.book_seat(event_id, 1, username="a")

        await service.sync_eventbrite(self.context, self.event(event_id))

        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 3, ANY, ANY)
        self.assertEqual(self.event(event_id)["eventbrite_quantity_total"], 3)
        await service.sync_eventbrite(self.context, self.event(event_id))
        self.mocks["update_ticket_capacity"].assert_called_once()  # cached: no repeat

    async def test_no_seat_left_closes_the_sales_instead_of_failing(self):
        event_id = self.make_event(seats="0/4", booked_seats=4)
        self.link(event_id, eventbrite_quantity_total=4)

        await service.sync_eventbrite(self.context, self.event(event_id))

        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 0, 0, ANY)
        self.assertEqual(self.event(event_id)["eventbrite_quantity_total"], 0)
        self.assertFalse(any("Sync Eventbrite fallita" in t for t in self.texts()))

    async def test_seats_freeing_up_reopen_the_sales(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_quantity_total=0)

        await service.sync_eventbrite(self.context, self.event(event_id))

        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 4, 0, ANY)

    async def test_eventbrite_bookings_do_not_change_the_quantity(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_quantity_total=4)
        db.apply_eventbrite_order(event_id, "o1", "Mario R.", 2)
        await service.sync_eventbrite(self.context, self.event(event_id))
        self.mocks["update_ticket_capacity"].assert_not_called()

    async def test_cancelled_events_do_not_push_capacity(self):
        event_id = self.make_event(status="cancelled")
        self.link(event_id, eventbrite_quantity_total=99)
        await service.sync_eventbrite(self.context, self.event(event_id))
        self.mocks["update_ticket_capacity"].assert_not_called()

    async def test_content_change_updates_the_event_and_the_next_description_version(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_content_version=3)

        await service.sync_eventbrite(self.context, self.event(event_id), content_changed=True)

        eb_id, payload = self.mocks["update_event"].call_args.args
        self.assertEqual(eb_id, "eb1")
        self.assertEqual(payload["name"], {"html": "Avventura"})
        self.assertEqual(payload["start"]["utc"], "2099-11-06T20:00:00Z")
        self.assertEqual(self.mocks["set_description"].call_args.args[2], 4)
        self.assertEqual(self.event(event_id)["eventbrite_content_version"], 4)

    async def test_date_moved_into_the_past_skips_the_dates_and_warns(self):
        event_id = self.make_event(date="Venerdì 06-11-2020 21:00", normalized_date="06-11-2020")
        self.link(event_id)

        await service.sync_eventbrite(self.context, self.event(event_id), content_changed=True)

        payload = self.mocks["update_event"].call_args.args[1]
        self.assertNotIn("start", payload)
        self.assertNotIn("end", payload)
        self.mocks["set_description"].assert_called_once()
        self.assertTrue(any("data non aggiornata su Eventbrite (data nel passato)" in t for t in self.texts()))

    async def test_image_change_uploads_a_new_logo(self):
        image = image_file(self.temp_dir.name, "new.jpg", 400, 300)
        event_id = self.make_event(image_path=image)
        self.link(event_id)

        await service.sync_eventbrite(self.context, self.event(event_id), image_changed=True)

        self.mocks["upload_logo"].assert_called_once_with(image)
        self.mocks["update_event"].assert_called_once_with("eb1", {"logo_id": "media1"})
        self.mocks["set_description"].assert_not_called()

    async def test_errors_are_reported_to_the_admins_and_never_raised(self):
        event_id = self.make_event()
        self.link(event_id)
        db.book_seat(event_id, 1, username="a")
        self.mocks["update_ticket_capacity"].side_effect = EventbriteError(500, "SERVER_ERROR", "boom")

        await service.sync_eventbrite(self.context, self.event(event_id))

        self.assertTrue(any(t.startswith(f"⚠️ Sync Eventbrite fallita per #{event_id}") for t in self.texts()))


class TestCancel(EventbriteServiceCase):
    def linked_event(self, **info):
        event_id = self.make_event(status="cancelled")
        self.link(event_id, **info)
        return event_id

    async def cancel(self, event_id):
        await service.cancel_on_eventbrite(self.context, db.get_event(event_id))

    async def test_without_orders_the_event_is_unpublished(self):
        event_id = self.linked_event()
        await self.cancel(event_id)

        self.mocks["unpublish_event"].assert_called_once_with("eb1")
        self.mocks["cancel_event"].assert_not_called()
        self.mocks["update_ticket_capacity"].assert_not_called()
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "unpublished")

    async def test_unpublish_refused_falls_through_to_the_cancel_branch(self):
        event_id = self.linked_event()
        self.mocks["unpublish_event"].side_effect = EventbriteError(400, "CANNOT_UNPUBLISH", "")

        await self.cancel(event_id)

        self.mocks["cancel_event"].assert_called_once_with("eb1")
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "canceled")

    def link_buttons(self):
        markup = self.context.bot.send_message.call_args.kwargs["reply_markup"]
        return [(b.text, b.url, b.callback_data) for row in markup.inline_keyboard for b in row]

    async def test_with_orders_sales_close_the_event_is_renamed_and_each_order_gets_a_cancel_link(self):
        event_id = self.linked_event()
        self.mocks["fetch_active_orders"].return_value = {"o1": ("Mario R.", 2), "o2": ("Anna B.", 1)}
        self.mocks["cancel_event"].side_effect = EventbriteError(400, "CANNOT_CANCEL", "has orders")
        manager = MagicMock()
        for name in ("update_ticket_quantity", "update_event", "cancel_event"):
            manager.attach_mock(self.mocks[name], name)

        await self.cancel(event_id)

        self.assertEqual([c[0] for c in manager.mock_calls], ["update_ticket_quantity", "update_event", "cancel_event"])
        self.mocks["update_ticket_quantity"].assert_called_once_with("eb1", "tc1", 3)
        self.assertEqual(self.mocks["update_event"].call_args.args[1]["name"], {"html": "[ANNULLATO] Avventura"})
        self.mocks["unpublish_event"].assert_not_called()
        event = db.get_event(event_id)
        self.assertEqual((event["eventbrite_status"], event["eventbrite_quantity_total"]), ("closed", 3))

        text = self.context.bot.send_message.call_args.kwargs["text"]
        self.assertIn(f"Evento #{event_id}: 2 prenotazioni Eventbrite da annullare dalla dashboard", text)
        self.assertEqual(self.link_buttons(), [
            ("❌ Mario R. (2)", "https://www.eventbrite.com/order-cancel?eid=eb1&oid=o1&aid=", None),
            ("❌ Anna B. (1)", "https://www.eventbrite.com/order-cancel?eid=eb1&oid=o2&aid=", None),
            ("🎟️ Apri dashboard Eventbrite", "https://www.eventbrite.com/events/eb1/dashboard/?eid=eb1", None),
            ("🔁 Ho annullato tutto, completa", None, f"eb_cancel_retry_{event_id}"),
        ])

    async def test_cancel_accepted_despite_orders(self):
        event_id = self.linked_event()
        self.mocks["fetch_active_orders"].return_value = {"o1": ("Mario R.", 2)}
        await self.cancel(event_id)
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "canceled")
        self.assertIn(f"✅ Evento #{event_id} annullato anche su Eventbrite", self.texts())

    async def test_order_links_are_capped(self):
        event_id = self.linked_event()
        self.mocks["fetch_active_orders"].return_value = {f"o{i}": (f"P{i}", 1) for i in range(45)}
        self.mocks["cancel_event"].side_effect = EventbriteError(400, "CANNOT_CANCEL", "")

        await self.cancel(event_id)

        order_buttons = [b for b in self.link_buttons() if b[0].startswith("❌")]
        self.assertEqual(len(order_buttons), 40)
        self.assertIn("(… altri 5 ordini nella dashboard)", self.texts()[-1])

    async def test_nothing_to_do_for_unlinked_or_already_handled_events(self):
        unlinked = self.make_event(status="cancelled")
        await self.cancel(unlinked)
        for status in ("canceled", "draft", "unpublished", "closed"):
            await self.cancel(self.linked_event(eventbrite_status=status))
        self.no_http()

    async def test_api_failure_is_reported_not_raised(self):
        event_id = self.linked_event()
        self.mocks["fetch_active_orders"].side_effect = EventbriteError(500, "SERVER_ERROR", "boom")
        await self.cancel(event_id)
        self.assertTrue(any("Annullamento su Eventbrite fallito" in t for t in self.texts()))


class TestReactivate(EventbriteServiceCase):
    def linked_event(self, **info):
        event_id = self.make_event()
        self.link(event_id, **info)
        return event_id

    async def reactivate(self, event_id):
        await service.reactivate_on_eventbrite(self.context, db.get_event(event_id))

    async def test_unpublished_event_is_republished_with_content_and_capacity(self):
        event_id = self.linked_event(eventbrite_status="unpublished", eventbrite_quantity_total=4)

        await self.reactivate(event_id)

        self.mocks["publish_event"].assert_called_once_with("eb1")
        self.assertEqual(self.mocks["update_event"].call_args.args[1]["name"], {"html": "Avventura"})
        self.mocks["set_description"].assert_called_once()
        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 4, ANY, ANY)  # forced even if cached
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")
        self.assertIn(f"✅ Evento #{event_id} riattivato anche su Eventbrite", self.texts())

    async def test_closed_event_gets_its_name_and_capacity_back(self):
        event_id = self.linked_event(eventbrite_status="closed", eventbrite_quantity_total=2)
        db.apply_eventbrite_order(event_id, "o1", "Mario R.", 2)

        await self.reactivate(event_id)

        self.mocks["publish_event"].assert_not_called()
        self.assertEqual(self.mocks["update_event"].call_args.args[1]["name"], {"html": "Avventura"})
        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 4, ANY, ANY)
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")

    async def test_canceled_event_cannot_be_revived_and_offers_to_recreate_it(self):
        event_id = self.linked_event(eventbrite_status="canceled")

        await self.reactivate(event_id)

        self.no_http()
        call = self.context.bot.send_message.call_args
        self.assertEqual(call.kwargs["text"], "ℹ️ L'evento era stato annullato su Eventbrite e non può essere riattivato.")
        self.assertEqual(call.kwargs["reply_markup"].inline_keyboard[0][0].callback_data, f"eb_recreate_{event_id}")

    async def test_live_unlinked_and_failing_cases(self):
        await self.reactivate(self.linked_event(eventbrite_status="live"))
        await self.reactivate(self.make_event())
        self.no_http()

        event_id = self.linked_event(eventbrite_status="unpublished")
        self.mocks["publish_event"].side_effect = EventbriteError(400, "CANNOT_PUBLISH", "")
        await self.reactivate(event_id)
        self.assertTrue(any("Riattivazione su Eventbrite fallita" in t for t in self.texts()))
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "unpublished")


class TestFinishCancellation(EventbriteServiceCase):
    def closed_event(self):
        event_id = self.make_event(status="cancelled")
        self.link(event_id, eventbrite_status="closed")
        return event_id

    async def finish(self, event_id, from_poller=False):
        await service.finish_eventbrite_cancellation(self.context, db.get_event(event_id), ADMIN, from_poller=from_poller)

    async def test_no_orders_left_cancels_the_event(self):
        event_id = self.closed_event()
        await self.finish(event_id)
        self.mocks["cancel_event"].assert_called_once_with("eb1")
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "canceled")
        self.assertEqual(self.texts(),
                         [f"✅ Tutte le prenotazioni annullate: evento #{event_id} annullato anche su Eventbrite"])

    async def test_the_temporary_links_message_is_deleted_once_cancelled(self):
        event_id = self.closed_event()
        temporary = MagicMock()
        temporary.delete = AsyncMock()
        await service.finish_eventbrite_cancellation(
            self.context, db.get_event(event_id), ADMIN, temporary_message=temporary)
        temporary.delete.assert_awaited_once()

    async def test_the_temporary_message_stays_while_orders_remain(self):
        event_id = self.closed_event()
        self.mocks["fetch_active_orders"].return_value = {"o2": ("Anna B.", 1)}
        temporary = MagicMock()
        temporary.delete = AsyncMock()
        await service.finish_eventbrite_cancellation(
            self.context, db.get_event(event_id), ADMIN, temporary_message=temporary)
        temporary.delete.assert_not_awaited()

    async def test_a_failed_delete_does_not_block_the_confirmation(self):
        event_id = self.closed_event()
        temporary = MagicMock()
        temporary.delete = AsyncMock(side_effect=Exception("too old"))
        await service.finish_eventbrite_cancellation(
            self.context, db.get_event(event_id), ADMIN, temporary_message=temporary)
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "canceled")
        self.assertEqual(len(self.texts()), 1)

    async def test_button_resends_only_the_remaining_orders(self):
        event_id = self.closed_event()
        self.mocks["fetch_active_orders"].return_value = {"o2": ("Anna B.", 1)}

        await self.finish(event_id)

        self.mocks["cancel_event"].assert_not_called()
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "closed")
        call = self.context.bot.send_message.call_args.kwargs
        self.assertTrue(call["text"].startswith("ℹ️ Restano ancora ordini attivi."))
        urls = [b.url for row in call["reply_markup"].inline_keyboard for b in row if b.text.startswith("❌")]
        self.assertEqual(urls, ["https://www.eventbrite.com/order-cancel?eid=eb1&oid=o2&aid="])

    async def test_poller_stays_quiet_while_orders_remain(self):
        event_id = self.closed_event()
        self.mocks["fetch_active_orders"].return_value = {"o2": ("Anna B.", 1)}
        await self.finish(event_id, from_poller=True)
        self.context.bot.send_message.assert_not_called()
        self.mocks["cancel_event"].assert_not_called()

    async def test_cancel_still_refused(self):
        event_id = self.closed_event()
        self.mocks["cancel_event"].side_effect = EventbriteError(400, "CANNOT_CANCEL", "")

        await self.finish(event_id, from_poller=True)
        self.context.bot.send_message.assert_not_called()

        await self.finish(event_id)
        self.assertIn("non permette ancora di annullare", self.texts()[-1])
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "closed")

    async def test_an_event_already_cancelled_by_hand_is_marked_cancelled_once(self):
        event_id = self.closed_event()
        self.mocks["cancel_event"].side_effect = EventbriteError(400, "ALREADY_CANCELED", "")

        with self.assertNoLogs("bot.service.eventbrite", level="WARNING"):
            await self.finish(event_id, from_poller=True)

        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "canceled")
        self.mocks["cancel_event"].assert_called_once()
        await self.finish(event_id, from_poller=True)  # no longer 'closed': no second attempt
        self.mocks["cancel_event"].assert_called_once()

    async def test_only_closed_events_are_finished(self):
        event_id = self.make_event(status="cancelled")
        self.link(event_id, eventbrite_status="canceled")
        await self.finish(event_id, from_poller=True)
        self.no_http()
        self.context.bot.send_message.assert_not_called()

        await self.finish(event_id)
        self.assertEqual(self.texts(), [f"✅ Evento #{event_id} già annullato su Eventbrite"])
        self.no_http()

    async def test_api_errors_are_reported_from_the_button_only(self):
        event_id = self.closed_event()
        self.mocks["fetch_active_orders"].side_effect = EventbriteError(500, "SERVER_ERROR", "boom")
        await self.finish(event_id, from_poller=True)
        self.context.bot.send_message.assert_not_called()
        await self.finish(event_id)
        self.assertIn("non completato", self.texts()[-1])


class TestCollections(EventbriteServiceCase):
    def collections(self, **extra):
        return eventbrite_credentials(EVENTBRITE_COLLECTION_ROLEPLAY="gdr", EVENTBRITE_COLLECTION_BOARDGAMES="tavolo", **extra)

    async def publish(self, **fields):
        event_id = self.make_event(**fields)
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        return event_id

    async def test_roleplay_events_join_the_roleplay_collection(self):
        with self.collections():
            await self.publish(is_roleplay=1)
        self.mocks["add_event_to_collection"].assert_called_once_with("gdr", "eb1")

    async def test_other_events_join_the_board_games_collection(self):
        with self.collections():
            await self.publish(is_roleplay=0)
        self.mocks["add_event_to_collection"].assert_called_once_with("tavolo", "eb1")

    async def test_reminders_join_no_collection(self):
        with self.collections():
            await self.publish(kind="reminder", max_seats=None, seats="no limit", system="", host="")
        self.mocks["add_event_to_collection"].assert_not_called()

    async def test_nothing_happens_without_configured_collections(self):
        await self.publish()
        self.mocks["add_event_to_collection"].assert_not_called()

    async def test_a_failure_is_a_warning_and_the_event_is_still_published(self):
        self.mocks["add_event_to_collection"].side_effect = EventbriteError(404, "NOT_FOUND", "no such collection")
        with self.collections():
            event_id = await self.publish()
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")
        self.assertTrue(any("non aggiunto alla collezione" in t for t in self.texts()))

    async def test_changing_the_type_moves_the_event(self):
        event_id = self.make_event(is_roleplay=0)
        self.link(event_id)
        db.update_event_field(event_id, "is_roleplay", 1)
        with self.collections():
            await service.sync_eventbrite(self.context, db.get_event(event_id), content_changed=True, type_changed=True)
        self.mocks["remove_event_from_collection"].assert_called_once_with("tavolo", "eb1")
        self.mocks["add_event_to_collection"].assert_called_once_with("gdr", "eb1")

    async def test_not_being_in_the_old_collection_is_fine(self):
        event_id = self.make_event(is_roleplay=1)
        self.link(event_id)
        self.mocks["remove_event_from_collection"].side_effect = EventbriteError(400, "NOT_IN", "")
        with self.collections():
            await service.sync_eventbrite(self.context, db.get_event(event_id), content_changed=True, type_changed=True)
        self.mocks["add_event_to_collection"].assert_called_once_with("gdr", "eb1")
        self.assertEqual(self.texts(), [])

    async def test_other_content_edits_leave_the_collection_alone(self):
        # Eventbrite refuses (INVALID) re-adding an event already in the collection: a seats/title edit must not try
        event_id = self.make_event(is_roleplay=1)
        self.link(event_id)
        self.mocks["add_event_to_collection"].side_effect = EventbriteError(400, "ARGUMENTS_ERROR", "event_ids.0 - INVALID")
        with self.collections():
            await service.sync_eventbrite(self.context, db.get_event(event_id), content_changed=True)
        self.mocks["add_event_to_collection"].assert_not_called()
        self.mocks["remove_event_from_collection"].assert_not_called()
        self.assertFalse(any("collezione" in t for t in self.texts()))


class TestNoticesReplyToTheAdminCard(EventbriteServiceCase):
    def replies(self):
        return [call.kwargs.get("reply_to_message_id") for call in self.context.bot.send_message.call_args_list]

    async def test_notices_reply_to_the_admin_card(self):
        event_id = self.make_event()
        self.link(event_id)
        await service.cancel_only_on_eventbrite(self.context, db.get_event(event_id), ADMIN)
        self.assertEqual(self.replies(), [500])

    async def test_a_missing_card_falls_back_to_a_plain_message(self):
        event_id = self.make_event()
        self.link(event_id)
        db.update_event_field(event_id, "admin_message_id", None)
        await service.cancel_only_on_eventbrite(self.context, db.get_event(event_id), ADMIN)
        self.assertEqual(self.replies(), [None])

    async def test_a_failing_reply_is_resent_plain(self):
        event_id = self.make_event()
        calls = []

        async def send(**kwargs):
            calls.append(kwargs)
            if "reply_to_message_id" in kwargs:
                raise Exception("message to reply not found")

        self.context.bot.send_message = AsyncMock(side_effect=send)
        await service.notify_admin(self.context, ADMIN, "ciao", event_id=event_id)
        self.assertEqual([c.get("reply_to_message_id") for c in calls], [500, None])
        self.assertEqual(calls[1]["text"], "ciao")

    async def test_parse_mode_is_passed_through(self):
        await service.notify_admin(self.context, ADMIN, "<b>ciao</b>", parse_mode="HTML")
        self.assertEqual(self.context.bot.send_message.call_args.kwargs["parse_mode"], "HTML")

    async def test_notices_without_an_event_are_plain(self):
        await service.notify_admin(self.context, ADMIN, "ciao")
        self.assertEqual(self.replies(), [None])


class TestCancelOnlyOnEventbrite(EventbriteServiceCase):
    async def cancel_only(self, event_id):
        await service.cancel_only_on_eventbrite(self.context, db.get_event(event_id), ADMIN)

    def discussion_or_channel_messages(self):
        return [c for c in self.context.bot.send_message.call_args_list if c.kwargs["chat_id"] != ADMIN]

    async def test_without_orders_the_event_is_cancelled_for_good_and_telegram_is_untouched(self):
        event_id = self.make_event()
        self.link(event_id)

        await self.cancel_only(event_id)

        self.mocks["unpublish_event"].assert_not_called()
        self.mocks["cancel_event"].assert_called_once_with("eb1")
        event = db.get_event(event_id)
        self.assertEqual((event["status"], event["eventbrite_status"]), ("approved", "canceled"))
        self.assertEqual(self.texts(), [f"✅ Evento #{event_id} annullato su Eventbrite (resta attivo su Telegram)"])
        self.assertEqual(self.discussion_or_channel_messages(), [])
        self.update_messages.assert_awaited_once_with(self.context, event_id)  # drops the link from the reply
        self.mocks["update_ticket_quantity"].assert_not_called()  # Eventbrite rejects quantity_total=0

        edit = self.context.bot.edit_message_reply_markup.call_args.kwargs
        self.assertEqual(edit["message_id"], 500)
        second_row = [(b.text, b.callback_data) for b in edit["reply_markup"].inline_keyboard[1]]
        self.assertEqual(second_row[1], ("🎟️ Ricrea su Eventbrite", f"eb_recreate_{event_id}"))

    async def test_with_orders_admins_get_the_per_order_links_and_the_event_is_closed(self):
        event_id = self.make_event()
        self.link(event_id)
        self.mocks["fetch_active_orders"].return_value = {"o1": ("Mario R.", 2)}
        self.mocks["cancel_event"].side_effect = EventbriteError(400, "CANNOT_CANCEL", "")

        await self.cancel_only(event_id)

        self.mocks["update_ticket_quantity"].assert_called_once_with("eb1", "tc1", 2)
        self.assertEqual(self.mocks["update_event"].call_args.args[1]["name"], {"html": "[ANNULLATO] Avventura"})
        event = db.get_event(event_id)
        self.assertEqual((event["status"], event["eventbrite_status"]), ("approved", "closed"))
        call = self.context.bot.send_message.call_args.kwargs
        self.assertTrue(call["text"].endswith("L'evento resta attivo su Telegram."))
        urls = [b.url for row in call["reply_markup"].inline_keyboard for b in row if b.text.startswith("❌")]
        self.assertEqual(urls, ["https://www.eventbrite.com/order-cancel?eid=eb1&oid=o1&aid="])
        self.assertEqual(self.discussion_or_channel_messages(), [])

    async def test_closed_events_are_not_synced_back_open(self):
        event_id = self.make_event()
        self.link(event_id, eventbrite_status="closed", eventbrite_quantity_total=2)
        db.book_seat(event_id, 1, username="a")
        await service.sync_eventbrite(self.context, db.get_event(event_id), content_changed=True)
        self.no_http()

    async def test_failure_is_reported_to_the_admins(self):
        event_id = self.make_event()
        self.link(event_id)
        self.mocks["fetch_active_orders"].side_effect = EventbriteError(500, "SERVER_ERROR", "boom")
        await self.cancel_only(event_id)
        self.assertTrue(self.texts()[0].startswith(f"⚠️ Annullamento su Eventbrite fallito per #{event_id}"))
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")

    async def test_completing_a_cancellation_refreshes_the_card_for_the_telegram_state(self):
        approved = self.make_event()
        self.link(approved, eventbrite_status="closed")
        await service.finish_eventbrite_cancellation(self.context, db.get_event(approved), ADMIN)
        keyboard = self.context.bot.edit_message_reply_markup.call_args.kwargs["reply_markup"]
        self.assertIn(f"eb_recreate_{approved}", [b.callback_data for row in keyboard.inline_keyboard for b in row])

        cancelled = self.make_event(status="cancelled")
        self.link(cancelled, eventbrite_status="closed")
        await service.finish_eventbrite_cancellation(self.context, db.get_event(cancelled), ADMIN)
        keyboard = self.context.bot.edit_message_reply_markup.call_args.kwargs["reply_markup"]
        self.assertEqual(keyboard.inline_keyboard[0][0].callback_data, f"reactivate_event_{cancelled}")


class TestLogoRetry(EventbriteServiceCase):
    def event_with_image(self, **info):
        image = image_file(self.temp_dir.name, "poster.jpg", 400, 300)
        event_id = self.make_event(image_path=image)
        self.link(event_id, **info)
        return event_id, image

    def logo_button(self):
        markup = self.context.bot.send_message.call_args.kwargs.get("reply_markup")
        return markup.inline_keyboard[0][0].callback_data if markup else None

    async def test_retry_uploads_the_logo_and_confirms(self):
        event_id, image = self.event_with_image()

        await service.retry_logo_on_eventbrite(self.context, event_id, ADMIN)

        self.mocks["upload_logo"].assert_called_once_with(image)
        self.mocks["update_event"].assert_called_once_with("eb1", {"logo_id": "media1"})
        self.assertEqual(self.texts(), [f"✅ Logo caricato su Eventbrite per l'evento #{event_id}"])

    async def test_a_failed_retry_reports_a_short_reason_and_offers_the_button_again(self):
        event_id, _ = self.event_with_image()
        self.mocks["upload_logo"].side_effect = EventbriteError(429, "UPLOAD_FAILED", "Whoops!")

        await service.retry_logo_on_eventbrite(self.context, event_id, ADMIN)

        self.assertEqual(self.texts(), ["⚠️ Logo non caricato su Eventbrite (Whoops!)"])
        self.assertEqual(self.logo_button(), f"eb_logo_{event_id}")
        self.mocks["update_event"].assert_not_called()

    async def test_unusable_events_get_a_message_and_no_api_calls(self):
        unlinked = self.make_event(image_path=image_file(self.temp_dir.name, "a.jpg", 400, 300))
        no_image, _ = self.event_with_image()
        db.update_event_field(no_image, "image_path", os.path.join(self.temp_dir.name, "gone.jpg"))
        canceled, _ = self.event_with_image(eventbrite_status="canceled")

        for event_id in (unlinked, no_image, canceled, 999):
            await service.retry_logo_on_eventbrite(self.context, event_id, ADMIN)

        self.no_http()
        texts = self.texts()
        self.assertEqual(texts[0], f"❌ Evento #{unlinked} non è attivo su Eventbrite")
        self.assertIn("nessuna immagine da caricare", texts[1])
        self.assertEqual(texts[2], f"❌ Evento #{canceled} non è attivo su Eventbrite")
        self.assertEqual(texts[3], "❌ Evento #999 non è attivo su Eventbrite")

    async def test_not_configured(self):
        event_id, _ = self.event_with_image()
        with eventbrite_credentials(EVENTBRITE_TOKEN=None):
            await service.retry_logo_on_eventbrite(self.context, event_id, ADMIN)
        self.assertEqual(self.texts(), ["❌ Eventbrite non configurato"])

    async def test_a_failed_logo_in_sync_offers_the_retry_button_and_does_not_block_other_updates(self):
        event_id, _ = self.event_with_image(eventbrite_quantity_total=4)
        db.book_seat(event_id, 1, username="a")  # capacity change, pushed before the logo
        self.mocks["upload_logo"].side_effect = EventbriteError(429, "UPLOAD_FAILED", "Whoops!")

        await service.sync_eventbrite(self.context, db.get_event(event_id), image_changed=True)

        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 3, ANY, ANY)
        self.assertEqual(self.texts(), [f"⚠️ Logo non aggiornato su Eventbrite per #{event_id} (Whoops!)"])
        self.assertEqual(self.logo_button(), f"eb_logo_{event_id}")




if __name__ == "__main__":
    unittest.main()


class TestBackgroundPublish(EventbriteServiceCase):
    def setUp(self):
        super().setUp()
        patcher = patch.object(runtime_state, "eventbrite_publishing", set())
        patcher.start()
        self.addCleanup(patcher.stop)
        tasks = patch.object(runtime_state, "eventbrite_tasks", set())
        tasks.start()
        self.addCleanup(tasks.stop)

    async def finish(self):
        await asyncio.gather(*list(runtime_state.eventbrite_tasks))

    async def test_returns_at_once_and_publishes_in_the_background(self):
        event_id = self.make_event()
        started, release = asyncio.Event(), asyncio.Event()

        async def slow_publish(context, eid, chat):
            started.set()
            await release.wait()

        with patch("bot.service.eventbrite.publish.publish_event_to_eventbrite", side_effect=slow_publish) as publish:
            await service.start_eventbrite_publish(self.context, event_id, ADMIN)  # returns although the publish waits
            await started.wait()
            self.assertIn(event_id, runtime_state.eventbrite_publishing)
            release.set()
            await self.finish()
        publish.assert_called_once_with(self.context, event_id, ADMIN)
        self.assertEqual(runtime_state.eventbrite_publishing, set())
        self.assertEqual(runtime_state.eventbrite_tasks, set())

    async def test_a_second_press_while_in_flight_is_refused(self):
        event_id = self.make_event()
        release = asyncio.Event()

        async def slow_publish(context, eid, chat):
            await release.wait()

        with patch("bot.service.eventbrite.publish.publish_event_to_eventbrite", side_effect=slow_publish) as publish:
            await service.start_eventbrite_publish(self.context, event_id, ADMIN)
            await service.start_eventbrite_publish(self.context, event_id, ADMIN)
            release.set()
            await self.finish()
        publish.assert_called_once()
        self.assertIn(f"⏳ Pubblicazione su Eventbrite già in corso per #{event_id}", self.texts())

    async def test_the_event_is_released_when_the_publish_crashes(self):
        event_id = self.make_event()
        with patch("bot.service.eventbrite.publish.publish_event_to_eventbrite", side_effect=RuntimeError("boom")):
            await service.start_eventbrite_publish(self.context, event_id, ADMIN)
            await self.finish()
        self.assertEqual(runtime_state.eventbrite_publishing, set())

    async def test_recreate_goes_through_the_recreate_flow(self):
        event_id = self.make_event()
        with patch("bot.service.eventbrite.publish.recreate_on_eventbrite") as recreate:
            await service.start_eventbrite_publish(self.context, event_id, ADMIN, recreate=True)
            await self.finish()
        recreate.assert_called_once_with(self.context, event_id, ADMIN)

    async def test_publishing_end_to_end_in_the_background_updates_the_messages(self):
        event_id = self.make_event()
        await service.start_eventbrite_publish(self.context, event_id, ADMIN)
        await self.finish()
        self.assertEqual(db.get_event(event_id)["eventbrite_status"], "live")
        self.update_messages.assert_awaited_once_with(self.context, event_id)


class TestPublishVenue(EventbriteServiceCase):
    def setUp(self):
        super().setUp()
        for patcher in (patch.object(runtime_state, "eventbrite_venue", None),
                        patch.object(runtime_state, "venue_names", {"venue1": "Gilda", "v2": "To Play"})):
            patcher.start()
            self.addCleanup(patcher.stop)
        config_patch = eventbrite_credentials(EVENTBRITE_VENUE_ID_ALTERNATIVES=["v2"])
        config_patch.__enter__()
        self.addCleanup(config_patch.__exit__, None, None, None)

    def created_venue(self):
        return self.mocks["create_event"].call_args.args[0]["venue_id"]

    async def test_default_venue_is_stored_and_used_when_nothing_was_picked(self):
        event_id = self.make_event()
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.assertEqual(self.created_venue(), "venue1")
        self.assertEqual(db.get_event(event_id)["eventbrite_venue_id"], "venue1")

    async def test_the_picked_venue_is_stored_and_used_and_named_in_the_notice(self):
        runtime_state.eventbrite_venue = "v2"
        event_id = self.make_event()
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.assertEqual(self.created_venue(), "v2")
        self.assertEqual(db.get_event(event_id)["eventbrite_venue_id"], "v2")
        self.assertTrue(any("📍 Sede: To Play" in text for text in self.texts()))

    async def test_a_stored_venue_survives_a_later_pick(self):
        event_id = self.make_event()
        db.set_eventbrite_info(event_id, eventbrite_venue_id="venue1")
        runtime_state.eventbrite_venue = "v2"
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.assertEqual(self.created_venue(), "venue1")

    async def test_syncing_a_legacy_event_never_sends_a_venue(self):
        event_id = self.make_event()
        self.link(event_id)  # published before venues were stored: eventbrite_venue_id stays NULL
        await service.sync_eventbrite(self.context, db.get_event(event_id), content_changed=True)
        self.assertNotIn("venue_id", self.mocks["update_event"].call_args.args[1])

    async def test_a_pick_that_is_no_longer_configured_falls_back_to_the_default(self):
        runtime_state.eventbrite_venue = "gone"
        event_id = self.make_event()
        await service.publish_event_to_eventbrite(self.context, event_id, ADMIN)
        self.assertEqual(self.created_venue(), "venue1")


class TestReserveOnEventbrite(EventbriteServiceCase):
    """Claiming the seat on Eventbrite right after a Telegram booking."""

    def booked_event(self, **link):
        event_id = self.make_event(max_seats=4, seats="1/4", booked_seats=3)
        self.link(event_id, **link)
        return event_id

    async def test_pushes_the_total_and_keeps_the_booking_when_the_seat_is_free(self):
        event_id = self.booked_event()
        self.mocks["update_ticket_capacity"].return_value = {"quantity_sold": 0}

        self.assertTrue(await service.reserve_on_eventbrite(self.context, event_id))

        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 1, ANY, ANY)
        self.assertEqual(db.get_event(event_id)["eventbrite_quantity_total"], 1)

    async def test_the_last_seat_is_kept_when_eventbrite_has_sold_nothing(self):
        event_id = self.make_event(max_seats=4, seats="0/4", booked_seats=4)
        self.link(event_id)
        self.mocks["update_ticket_capacity"].return_value = {"quantity_sold": 0}

        self.assertTrue(await service.reserve_on_eventbrite(self.context, event_id))

        self.mocks["update_ticket_capacity"].assert_called_once_with("eb1", "tc1", 0, 0, ANY)

    async def test_refuses_when_eventbrite_already_sold_more_than_we_know(self):
        event_id = self.booked_event()
        self.mocks["update_ticket_capacity"].return_value = {"quantity_sold": 2}  # we hold 0 Eventbrite seats

        self.assertFalse(await service.reserve_on_eventbrite(self.context, event_id))

    async def test_refuses_when_eventbrite_rejects_a_total_below_what_it_sold(self):
        event_id = self.booked_event()
        self.mocks["update_ticket_capacity"].side_effect = EventbriteError(
            400, "INVALID_QUANTITY_TOTAL", "quantity_total cannot be less than quantity_sold")

        self.assertFalse(await service.reserve_on_eventbrite(self.context, event_id))

    async def test_other_failures_keep_the_booking(self):
        event_id = self.booked_event()
        self.mocks["update_ticket_capacity"].side_effect = ConnectionError("down")

        self.assertTrue(await service.reserve_on_eventbrite(self.context, event_id))

    async def test_a_deleted_event_is_unlinked_and_the_booking_kept(self):
        event_id = self.booked_event()
        self.mocks["update_ticket_capacity"].side_effect = EventbriteError(404, "NOT_FOUND", "gone")

        self.assertTrue(await service.reserve_on_eventbrite(self.context, event_id))
        self.assertIsNone(db.get_event(event_id)["eventbrite_event_id"])

    async def test_events_that_are_not_live_on_eventbrite_never_call_it(self):
        unlinked = self.make_event()
        closed = self.make_event()
        self.link(closed, eventbrite_status="closed")
        unlimited = self.make_event(max_seats=None, seats="Illimitati")
        self.link(unlimited)

        for event_id in (unlinked, closed, unlimited):
            self.assertTrue(await service.reserve_on_eventbrite(self.context, event_id))
        self.no_http()
