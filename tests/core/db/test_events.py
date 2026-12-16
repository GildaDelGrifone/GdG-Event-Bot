import unittest
from datetime import datetime, timedelta

import core.db as db
from core.db.connection import execute
from tests.support.db import TempDBMixin, create_event, create_reminder


class TestDeleteEvent(TempDBMixin, unittest.TestCase):
    def test_delete_event_cleans_event_and_reservations(self):
        event_id = create_event(original_text="test text", title="Old Event", host="Old Host", description="Old Desc")
        db.book_seat(event_id, 12345, "testuser")
        self.assertIsNotNone(db.get_event(event_id))
        self.assertEqual(len(db.get_reservations_for_event(event_id)), 1)

        res = db.delete_event(event_id)
        self.assertTrue(res)
        self.assertIsNone(db.get_event(event_id))
        self.assertEqual(len(db.get_reservations_for_event(event_id)), 0)


class TestImagePathInUse(TempDBMixin, unittest.TestCase):
    def test_only_other_rows_count(self):
        event_id = create_event(image_path="data/2026/10/28/event_a.jpg")
        self.assertFalse(db.image_path_in_use("data/2026/10/28/event_a.jpg", event_id))
        self.assertFalse(db.image_path_in_use(None, event_id))

    def test_another_event_with_the_same_file(self):
        event_id = create_event(image_path="data/2026/10/28/event_a.jpg")
        create_event(image_path="data/2026/10/28/event_a.jpg")
        self.assertTrue(db.image_path_in_use("data/2026/10/28/event_a.jpg", event_id))

    def test_a_repost_template_with_the_same_file(self):
        event_id = create_event(image_path="data/2026/10/28/event_a.jpg")
        execute("INSERT INTO scheduled_events (title, text, image_path) VALUES ('T', 'x', ?)",
                   ("data/2026/10/28/event_a.jpg",))
        self.assertTrue(db.image_path_in_use("data/2026/10/28/event_a.jpg", event_id))


class TestDiscardedEvents(TempDBMixin, unittest.TestCase):
    def test_only_pending_events_can_be_discarded_and_only_discarded_ones_restored(self):
        pending, approved = create_event(), create_event(status="approved")
        self.assertTrue(db.discard_event(pending))
        self.assertFalse(db.discard_event(approved))
        self.assertFalse(db.restore_discarded_event(approved))
        self.assertTrue(db.restore_discarded_event(pending))
        self.assertEqual(db.get_event(pending)["status"], "pending")

    def test_purge_respects_the_retention(self):
        old, recent, kept = create_event(), create_event(), create_event()
        db.admin_add_subscriber(old, "mario")
        db.discard_event(old)
        db.discard_event(recent)
        with db.get_connection() as conn:
            conn.execute("UPDATE events SET discarded_at = datetime('now', '-8 days') WHERE id = ?", (old,))
        purged = db.purge_discarded_events(7)
        self.assertEqual([ev["id"] for ev in purged], [old])
        self.assertIsNone(db.get_event(old))
        self.assertEqual(db.get_reservations_for_event(old), [])
        self.assertEqual(db.get_event(recent)["status"], "discarded")
        self.assertEqual(db.get_event(kept)["status"], "pending")


class TestRoleplayTypeDatabase(TempDBMixin, unittest.TestCase):
    def test_insert_and_get_is_roleplay(self):
        ev_id = db.insert_event({"title": "Cyberpunk Red", "host": "Mike", "is_roleplay": True}, None, "Cyberpunk Red raw")
        self.assertEqual(db.get_event(ev_id)["is_roleplay"], 1)

        ev_bg_id = db.insert_event({"title": "Wingspan", "host": "Elizabeth", "is_roleplay": False}, None, "Wingspan raw")
        self.assertEqual(db.get_event(ev_bg_id)["is_roleplay"], 0)

    def test_duration_and_header_are_stored(self):
        ev_id = db.insert_event({"title": "Oneshot", "duration_minutes": 90, "eventbrite_header": "Fiera <i>x</i>"},
                                None, "raw")
        stored = db.get_event(ev_id)
        self.assertEqual(stored["duration_minutes"], 90)
        self.assertEqual(stored["eventbrite_header"], "Fiera &lt;i&gt;x&lt;/i&gt;")
        plain = db.get_event(db.insert_event({"title": "Serata"}, None, "raw"))
        self.assertIsNone(plain["duration_minutes"])
        self.assertIsNone(plain["eventbrite_header"])
        self.assertTrue(db.update_event_field(ev_id, "eventbrite_header", "Altro"))
        self.assertEqual(db.get_event(ev_id)["eventbrite_header"], "Altro")

    def test_update_event_field_is_roleplay(self):
        ev_id = db.insert_event({"title": "Game Night", "host": "Alex", "is_roleplay": 0}, None, "Game Night raw")
        self.assertEqual(db.get_event(ev_id)["is_roleplay"], 0)

        success = db.update_event_field(ev_id, "is_roleplay", 1)
        self.assertTrue(success)
        self.assertEqual(db.get_event(ev_id)["is_roleplay"], 1)

        success = db.update_event_field(ev_id, "is_roleplay", 0)
        self.assertTrue(success)
        self.assertEqual(db.get_event(ev_id)["is_roleplay"], 0)


class TestEventbriteInfo(TempDBMixin, unittest.TestCase):
    def test_set_and_clear_eventbrite_info(self):
        event_id = db.insert_event({"title": "T"}, None, "raw")
        self.assertTrue(db.set_eventbrite_info(event_id, eventbrite_event_id="123", eventbrite_status="draft",
                                               eventbrite_content_version=2))
        ev = db.get_event(event_id)
        self.assertEqual((ev["eventbrite_event_id"], ev["eventbrite_status"], ev["eventbrite_content_version"]),
                         ("123", "draft", 2))

        self.assertTrue(db.clear_eventbrite_info(event_id))
        ev = db.get_event(event_id)
        self.assertIsNone(ev["eventbrite_event_id"])
        self.assertIsNone(ev["eventbrite_status"])
        self.assertEqual(ev["eventbrite_content_version"], 0)

    def test_the_venue_is_stored_and_forgotten_with_the_rest(self):
        event_id = db.insert_event({"title": "T"}, None, "raw")
        db.set_eventbrite_info(event_id, eventbrite_venue_id="v2")
        self.assertEqual(db.get_event(event_id)["eventbrite_venue_id"], "v2")
        db.clear_eventbrite_info(event_id)
        self.assertIsNone(db.get_event(event_id)["eventbrite_venue_id"])

    def test_set_eventbrite_info_rejects_other_columns(self):
        event_id = db.insert_event({"title": "T"}, None, "raw")
        self.assertFalse(db.set_eventbrite_info(event_id, title="hack"))
        self.assertFalse(db.set_eventbrite_info(event_id))
        self.assertFalse(db.update_event_field(event_id, "eventbrite_event_id", "1"))
        self.assertEqual(db.get_event(event_id)["title"], "T")

    def test_tracked_events_filter_by_link_status_and_date(self):
        today = datetime.now()
        fmt = "%d-%m-%Y"

        def make(delta_days, status="approved", linked=True):
            event_id = db.insert_event(
                {"title": f"E{delta_days}", "normalized_date": (today + timedelta(days=delta_days)).strftime(fmt)},
                None, "raw")
            db.update_event_status(event_id, status)
            if linked:
                db.set_eventbrite_info(event_id, eventbrite_event_id=f"eb{event_id}")
            return event_id

        keep = {make(0), make(3), make(-1), make(0, status="cancelled")}
        make(-2)
        db.set_eventbrite_info(make(2), eventbrite_status="canceled")  # nothing can change on it any more
        db.set_eventbrite_info(make(2), eventbrite_status="draft")  # a failed publish: no orders possible
        keep.add(make(2))
        db.set_eventbrite_info(max(keep), eventbrite_status="live")
        make(1, linked=False)
        make(1, status="pending")
        make(1, status="discarded")
        self.assertEqual({e["id"] for e in db.get_eventbrite_tracked_events()}, keep)


class TestEventbriteCleanupCandidates(TempDBMixin, unittest.TestCase):
    def make(self, delta_days, eb_status, status="approved", linked=True, dated=True):
        today = datetime.now()
        fields = {"title": f"E{delta_days}{eb_status}"}
        if dated:
            fields["normalized_date"] = (today + timedelta(days=delta_days)).strftime("%d-%m-%Y")
        event_id = db.insert_event(fields, None, "raw")
        db.update_event_status(event_id, status)
        if linked:
            db.set_eventbrite_info(event_id, eventbrite_event_id=f"eb{event_id}", eventbrite_status=eb_status)
        return event_id

    def test_candidates_are_cancelled_unpublished_or_closed_events_dated_today_or_earlier(self):
        now = datetime.now()
        keep = {
            self.make(0, "canceled"), self.make(-1, "unpublished"), self.make(-30, "closed"),
            self.make(0, "canceled", status="cancelled"),  # whatever the Telegram status
            self.make(0, "unpublished", status="cancelled"),
        }
        self.make(1, "canceled")  # future: left alone until its day
        self.make(0, "live")
        self.make(0, "draft")
        self.make(0, "canceled", linked=False)
        self.make(0, "canceled", dated=False)
        day = (now.year, now.month, now.day)
        self.assertEqual({e["id"] for e in db.get_eventbrite_cleanup_candidates(day)}, keep)

    def test_the_day_is_inclusive_and_configurable(self):
        event_id = self.make(0, "canceled")
        today = datetime.now()
        day = (today.year, today.month, today.day)
        self.assertEqual([e["id"] for e in db.get_eventbrite_cleanup_candidates(day)], [event_id])
        yesterday = today - timedelta(days=1)
        self.assertEqual(db.get_eventbrite_cleanup_candidates((yesterday.year, yesterday.month, yesterday.day)), [])


class TestRichTextFields(TempDBMixin, unittest.TestCase):
    def test_insert_and_update_store_the_sanitized_form(self):
        event_id = db.insert_event({"title": "T", "extra_info": 'Tom & Jerry <a href="javascript:x">y</a>',
                                    "description": '<a href="https://x.it">link</a> <3'}, None, "raw")
        event = db.get_event(event_id)
        self.assertEqual(event["extra_info"], 'Tom &amp; Jerry &lt;a href="javascript:x"&gt;y&lt;/a&gt;')
        self.assertEqual(event["description"], '<a href="https://x.it">link</a> &lt;3')

        db.update_event_field(event_id, "description", "A & B")
        db.update_event_field(event_id, "title", "A & B")
        event = db.get_event(event_id)
        self.assertEqual((event["description"], event["title"]), ("A &amp; B", "A & B"))


class TestUpcomingMultiDayReminders(TempDBMixin, unittest.TestCase):
    NOW = datetime(2026, 12, 13, 12, 0)

    def test_a_running_multi_day_reminder_stays_listed_until_its_last_day(self):
        running = create_reminder(status="approved", title="Weekend", date="Sabato 12-12-2026",
                                  normalized_date="12-12-2026", end_date="Lunedì 14-12-2026",
                                  normalized_end_date="14-12-2026")
        create_reminder(status="approved", title="Ieri", date="Sabato 12-12-2026", normalized_date="12-12-2026")
        create_event(status="approved", title="Tavolo di ieri", normalized_date="12-12-2026")

        self.assertEqual([ev["id"] for ev in db.get_upcoming_events(now=self.NOW)], [running])
        self.assertEqual([ev["id"] for ev in db.get_upcoming_events(include_today=False, now=self.NOW)], [running])
        last_day = datetime(2026, 12, 14, 12, 0)
        self.assertEqual(db.get_upcoming_events(include_today=False, now=last_day), [])


if __name__ == "__main__":
    unittest.main()
