"""Sign-ups on reminders (utils.event_kinds) whose sign-ups an admin opened: 🙋 Ci sarò and 🤔 Forse.

"Ci sarò" is a Telegram reservation of one seat (one per person), so `booked_seats` is the number of people coming and
Eventbrite RSVPs add to it. "Forse" lives in `reminder_maybes`: it takes no seat. One answer replaces the other.
"""
from core.db.connection import db_safe, fetch_all, transaction
from core.db.reservations import NOT_EVENTBRITE_SQL, normalize_identity
from core.db.seats import _add_telegram_seat, _booked, _load_seat_state, _set_booked_seats, is_reminder_row

JOINED = "joined"
MAYBE = "maybe"
ALREADY = "already"
CLOSED = "closed"


def _accepts_signups(ev):
    return bool(is_reminder_row(ev) and ev['reminder_signups'] and ev['status'] == 'approved')


def _coming_row(cur, event_id, user_id, username):
    """The user's Telegram reservation on the event (also an admin-added one claimed by username), or None."""
    uname, _ = normalize_identity(username, None)
    cur.execute(
        f'SELECT id, seats_booked FROM reservations WHERE event_id = ? AND {NOT_EVENTBRITE_SQL} '
        'AND (user_id = ? OR (user_id IS NULL AND username IS NOT NULL AND LOWER(username) = LOWER(?)))',
        (event_id, user_id, uname or ''),
    )
    return cur.fetchone()


def _drop_coming(cur, event_id, ev, row):
    cur.execute('DELETE FROM reservations WHERE id = ?', (row['id'],))
    _set_booked_seats(cur, event_id, ev, _booked(ev) - int(row['seats_booked'] or 0))


def _drop_maybe(cur, event_id, user_id):
    cur.execute('DELETE FROM reminder_maybes WHERE event_id = ? AND user_id = ?', (event_id, user_id))
    return cur.rowcount > 0


@db_safe(default=(False, CLOSED))
def join_interest(event_id, user_id, username=None, full_name=None):
    """🙋 Ci sarò: (True, JOINED), or (False, ALREADY / CLOSED). Replaces the user's "Forse"."""
    with transaction() as cur:
        ev, error = _load_seat_state(cur, event_id)
        if error or not _accepts_signups(ev):
            return False, CLOSED
        if _coming_row(cur, event_id, user_id, username):
            return False, ALREADY
        _drop_maybe(cur, event_id, user_id)
        _add_telegram_seat(cur, event_id, ev, user_id, username, full_name)
    return True, JOINED


@db_safe(default=(False, CLOSED))
def mark_maybe(event_id, user_id, username=None, full_name=None):
    """🤔 Forse: (True, MAYBE), or (False, ALREADY / CLOSED). Replaces the user's "Ci sarò" (its seat is freed)."""
    uname, fname = normalize_identity(username, full_name)
    with transaction() as cur:
        ev, error = _load_seat_state(cur, event_id)
        if error or not _accepts_signups(ev):
            return False, CLOSED
        cur.execute('SELECT id FROM reminder_maybes WHERE event_id = ? AND user_id = ?', (event_id, user_id))
        if cur.fetchone():
            return False, ALREADY
        row = _coming_row(cur, event_id, user_id, username)
        if row:
            _drop_coming(cur, event_id, ev, row)
        cur.execute(
            'INSERT INTO reminder_maybes (event_id, user_id, username, full_name) VALUES (?, ?, ?, ?)',
            (event_id, user_id, uname, fname),
        )
    return True, MAYBE


@db_safe(default=False)
def leave_interest(event_id, user_id, username=None):
    """➖ Non vengo più: removes the user's "Ci sarò" and "Forse". True when there was something to remove.

    Works also after the sign-ups were closed or the reminder cancelled, so nobody stays listed against their will."""
    with transaction() as cur:
        ev, error = _load_seat_state(cur, event_id, cancelled_message=None)
        if error or not is_reminder_row(ev):
            return False
        removed = _drop_maybe(cur, event_id, user_id)
        row = _coming_row(cur, event_id, user_id, username)
        if row:
            _drop_coming(cur, event_id, ev, row)
            removed = True
    return removed


@db_safe(default=list)
def get_maybes(event_id):
    """The "Forse" answers of a reminder, first answered first."""
    return fetch_all('SELECT * FROM reminder_maybes WHERE event_id = ? ORDER BY id', (event_id,))
