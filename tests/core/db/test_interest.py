import unittest

import core.db as db
from core.db.interest import ALREADY, CLOSED, JOINED, MAYBE
from tests.support.db import TempDBMixin, create_reminder


class TestReminderSignups(TempDBMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.rid = create_reminder(status="approved", reminder_signups=1)

    def counts(self):
        event = db.get_event(self.rid)
        return event["booked_seats"], event["maybe_count"]

    def test_join_once_and_leave(self):
        self.assertEqual(db.join_interest(self.rid, 1, "anna"), (True, JOINED))
        self.assertEqual(db.join_interest(self.rid, 1, "anna"), (False, ALREADY))  # one per person
        self.assertEqual(db.join_interest(self.rid, 2, None, "Bruno"), (True, JOINED))
        self.assertEqual(self.counts(), (2, 0))

        self.assertTrue(db.leave_interest(self.rid, 1, "anna"))
        self.assertFalse(db.leave_interest(self.rid, 1, "anna"))
        self.assertEqual(self.counts(), (1, 0))

    def test_forse_and_ci_saro_replace_each_other(self):
        db.join_interest(self.rid, 1, "anna")
        self.assertEqual(db.mark_maybe(self.rid, 1, "anna"), (True, MAYBE))
        self.assertEqual(db.mark_maybe(self.rid, 1, "anna"), (False, ALREADY))
        self.assertEqual(self.counts(), (0, 1))
        self.assertEqual([m["username"] for m in db.get_maybes(self.rid)], ["anna"])

        self.assertEqual(db.join_interest(self.rid, 1, "anna"), (True, JOINED))
        self.assertEqual(self.counts(), (1, 0))

        db.mark_maybe(self.rid, 1, "anna")
        self.assertTrue(db.leave_interest(self.rid, 1, "anna"))  # Non vengo più removes a "Forse" too
        self.assertEqual(self.counts(), (0, 0))

    def test_refused_while_closed_or_not_approved(self):
        closed = create_reminder(status="approved")
        pending = create_reminder(reminder_signups=1)
        for event_id in (closed, pending):
            self.assertEqual(db.join_interest(event_id, 1, "anna"), (False, CLOSED))
            self.assertEqual(db.mark_maybe(event_id, 1, "anna"), (False, CLOSED))

    def test_eventbrite_rsvps_count_and_delete_clears_the_maybes(self):
        db.join_interest(self.rid, 1, "anna")
        db.mark_maybe(self.rid, 2, "bruno")
        db.apply_eventbrite_order(self.rid, "o1", "Mario R.", 2)
        self.assertEqual(self.counts(), (3, 1))

        db.delete_event(self.rid)
        self.assertEqual(db.get_maybes(self.rid), [])


if __name__ == "__main__":
    unittest.main()
