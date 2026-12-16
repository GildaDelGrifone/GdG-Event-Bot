from datetime import datetime, timedelta

from core.db.connection import db_safe, execute, execute_many, fetch_all, fetch_one, transaction
from utils.date_utils import event_date_tuple, parse_date_tuple_from_str
from utils.event_kinds import EVENT_KIND, event_last_day
from utils.rich_text import sanitize_rich_text

EDITABLE_EVENT_FIELDS = frozenset({
    'title', 'date', 'normalized_date', 'system', 'host',
    'seats', 'booked_seats', 'max_seats', 'description', 'extra_info',
    'discussion_message_id', 'discussion_chat_id', 'image_path', 'is_roleplay',
    'admin_message_id', 'admin_only_booking', 'duration_minutes', 'eventbrite_header',
    'end_date', 'normalized_end_date', 'reminder_signups',  # reminders only (utils.event_kinds)
})
_MESSAGE_ID_COLUMNS = frozenset({'telegram_message_id', 'discussion_message_id', 'admin_message_id'})
# Written only by the Eventbrite service, never through /event_edit_*
EVENTBRITE_FIELDS = frozenset({
    'eventbrite_event_id', 'eventbrite_url', 'eventbrite_ticket_class_id', 'eventbrite_status',
    'eventbrite_quantity_total', 'eventbrite_content_version', 'eventbrite_synced_at', 'eventbrite_venue_id',
})
_TRUTHY_ROLEPLAY = (True, 1, '1', 'true', 'True')
# Stored as escaped text with http(s)/tg links only (utils.rich_text), whoever writes them
RICH_TEXT_FIELDS = frozenset({'description', 'extra_info', 'eventbrite_header'})


@db_safe()
def insert_event(event_data, image_path, original_text, message_link=None, telegram_message_id=None):
    if message_link is None:
        message_link = event_data.get('message_link')
    if telegram_message_id is None:
        telegram_message_id = event_data.get('telegram_message_id')

    return execute(
        '''
        INSERT INTO events (title, date, normalized_date, system, host, seats, booked_seats, max_seats, description,
                            extra_info, original_text, image_path, status, is_recap, message_link, telegram_message_id, is_roleplay,
                            duration_minutes, eventbrite_header, kind, end_date, normalized_end_date, reminder_signups)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''',
        (
            event_data.get('title', ''),
            event_data.get('date', ''),
            event_data.get('normalized_date', ''),
            event_data.get('system', ''),
            event_data.get('host', ''),
            event_data.get('seats', ''),
            event_data.get('booked_seats', 0),
            event_data.get('max_seats', None),
            sanitize_rich_text(event_data.get('description')),
            sanitize_rich_text(event_data.get('extra_info')),
            original_text,
            image_path,
            message_link,
            telegram_message_id,
            1 if event_data.get('is_roleplay') in _TRUTHY_ROLEPLAY else 0,
            event_data.get('duration_minutes'),
            sanitize_rich_text(event_data.get('eventbrite_header')) or None,
            event_data.get('kind') or EVENT_KIND,
            event_data.get('end_date') or None,
            event_data.get('normalized_end_date') or None,
            1 if event_data.get('reminder_signups') else 0,
        ),
    )


@db_safe()
def update_event_status(event_id, status):
    execute('UPDATE events SET status = ? WHERE id = ?', (status, event_id))


@db_safe(default=False)
def update_event_field(event_id, field, value):
    if field not in EDITABLE_EVENT_FIELDS:
        return False
    if field in RICH_TEXT_FIELDS:
        value = sanitize_rich_text(value)
    execute(f'UPDATE events SET {field} = ? WHERE id = ?', (value, event_id))
    return True


@db_safe(default=False)
def delete_event(event_id):
    with transaction() as cur:
        cur.execute('DELETE FROM reservations WHERE event_id = ?', (event_id,))
        cur.execute('DELETE FROM waitlist WHERE event_id = ?', (event_id,))
        cur.execute('DELETE FROM reminder_maybes WHERE event_id = ?', (event_id,))
        cur.execute('DELETE FROM eventbrite_mutes WHERE event_id = ?', (event_id,))
        cur.execute('DELETE FROM events WHERE id = ?', (event_id,))
    return True


@db_safe(default=True)
def image_path_in_use(image_path, exclude_event_id):
    """True when another event or a repost template still points to image_path (so the file must stay)."""
    if not image_path:
        return False
    return bool(
        fetch_one('SELECT 1 FROM events WHERE image_path = ? AND id != ? LIMIT 1', (image_path, exclude_event_id))
        or fetch_one('SELECT 1 FROM scheduled_events WHERE image_path = ? LIMIT 1', (image_path,))
    )


@db_safe(default=False)
def discard_event(event_id):
    """Hides a pending event (status 'discarded', reservations and image kept) until purge_discarded_events."""
    with transaction() as cur:
        cur.execute(
            "UPDATE events SET status = 'discarded', discarded_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending'",
            (event_id,),
        )
        return cur.rowcount > 0


@db_safe(default=False)
def restore_discarded_event(event_id):
    """Puts a discarded event back to pending; False when the event is not discarded (or already purged)."""
    with transaction() as cur:
        cur.execute(
            "UPDATE events SET status = 'pending', discarded_at = NULL WHERE id = ? AND status = 'discarded'", (event_id,)
        )
        return cur.rowcount > 0


@db_safe(default=list)
def purge_discarded_events(days):
    """Deletes the events discarded more than `days` days ago (with their reservations); returns the deleted rows."""
    rows = fetch_all(
        "SELECT * FROM events WHERE status = 'discarded' "
        "AND (discarded_at IS NULL OR discarded_at <= datetime('now', ?))",
        (f"-{int(days)} days",),
    )
    for row in rows:
        delete_event(row['id'])
    return rows


@db_safe(default=False)
def set_eventbrite_info(event_id, **fields):
    """Updates only the eventbrite_* columns; returns False when nothing valid was given."""
    if not fields or not set(fields) <= EVENTBRITE_FIELDS:
        return False
    assignments = ', '.join(f'{column} = ?' for column in fields)
    execute(f'UPDATE events SET {assignments} WHERE id = ?', (*fields.values(), event_id))
    return True


@db_safe(default=False)
def clear_eventbrite_info(event_id):
    """Forgets the Eventbrite event, e.g. before re-creating one that Eventbrite cancelled."""
    assignments = ', '.join(
        f'{column} = {0 if column == "eventbrite_content_version" else "NULL"}' for column in sorted(EVENTBRITE_FIELDS)
    )
    execute(f'UPDATE events SET {assignments} WHERE id = ?', (event_id,))
    return True


@db_safe()
def get_event(event_id):
    """The event row plus `waitlist_count` (people queued for a seat) and `maybe_count` ("Forse" on a reminder)."""
    return fetch_one(
        'SELECT events.*, (SELECT COUNT(*) FROM waitlist WHERE waitlist.event_id = events.id) AS waitlist_count, '
        '(SELECT COUNT(*) FROM reminder_maybes WHERE reminder_maybes.event_id = events.id) AS maybe_count '
        'FROM events WHERE id = ?', (event_id,)
    )


def _get_event_by_message(column, message_id):
    if column not in _MESSAGE_ID_COLUMNS:
        raise ValueError(f"Unsupported lookup column: {column}")
    return fetch_one(f'SELECT * FROM events WHERE {column} = ?', (message_id,))


@db_safe()
def get_event_by_telegram_message_id(message_id):
    return _get_event_by_message('telegram_message_id', message_id)


@db_safe()
def get_event_by_discussion_message_id(message_id):
    return _get_event_by_message('discussion_message_id', message_id)


@db_safe()
def get_event_by_admin_message_id(message_id):
    return _get_event_by_message('admin_message_id', message_id)


@db_safe(default=list)
def get_pending_events_for_recap(date_str):
    """All approved and cancelled events whose normalized_date (DD-MM-YYYY) equals date_str."""
    return fetch_all(
        "SELECT * FROM events WHERE status IN ('approved', 'cancelled') AND normalized_date = ?", (date_str,)
    )


@db_safe()
def mark_events_as_recap(event_ids):
    execute_many('UPDATE events SET is_recap = 1 WHERE id = ?', [(eid,) for eid in event_ids])


@db_safe()
def update_events_wp_info(event_ids, post_id, post_url):
    execute_many(
        'UPDATE events SET wp_post_id = ?, wp_post_url = ? WHERE id = ?',
        [(post_id, post_url, eid) for eid in event_ids],
    )


@db_safe()
def update_events_article_info(event_ids, backend, ref, url):
    """Stores the draft of a non-WordPress article: the backend, its draft reference (e.g. a branch) and the draft link."""
    execute_many(
        'UPDATE events SET article_backend = ?, article_ref = ?, wp_post_url = ? WHERE id = ?',
        [(backend, ref, url, eid) for eid in event_ids],
    )


@db_safe()
def clear_article_info_for_date(date_str):
    execute(
        'UPDATE events SET article_backend = NULL, article_ref = NULL, wp_post_url = NULL WHERE normalized_date = ?',
        (date_str,),
    )


@db_safe()
def clear_wp_post_info(post_id):
    execute('UPDATE events SET wp_post_id = NULL, wp_post_url = NULL WHERE wp_post_id = ?', (post_id,))


@db_safe()
def get_article_ref_for_date(date_str, backend):
    """The draft reference stored by update_events_article_info for the events of date_str (DD-MM-YYYY), or None."""
    row = fetch_one(
        "SELECT article_ref FROM events WHERE normalized_date = ? AND article_backend = ? AND article_ref IS NOT NULL "
        "ORDER BY id DESC LIMIT 1",
        (date_str, backend),
    )
    return row['article_ref'] if row else None


@db_safe()
def update_telegram_message_info(event_id, message_id, message_link):
    execute('UPDATE events SET telegram_message_id = ?, message_link = ? WHERE id = ?', (message_id, message_link, event_id))


@db_safe()
def update_discussion_message_info(event_id, message_id, chat_id=None):
    if chat_id is None:
        execute('UPDATE events SET discussion_message_id = ? WHERE id = ?', (message_id, event_id))
    else:
        execute(
            'UPDATE events SET discussion_message_id = ?, discussion_chat_id = ? WHERE id = ?',
            (message_id, str(chat_id), event_id),
        )


@db_safe(default=list)
def get_approved_events_for_date(date_str):
    target = parse_date_tuple_from_str(date_str)
    if not target:
        return []
    rows = fetch_all("SELECT * FROM events WHERE status = 'approved'")
    return [
        row for row in rows
        if parse_date_tuple_from_str(row.get('normalized_date')) == target
        or parse_date_tuple_from_str(row.get('date')) == target
    ]


@db_safe(default=list)
def get_upcoming_events(include_today=True, now=None):
    """Approved and pending events from today (or tomorrow) on, chronologically; undated events last.

    A multi-day reminder that started earlier is kept until its last day (utils.event_kinds.event_last_day).

    `now` (a datetime) replaces the current time, for jobs and tests that run for a given day."""
    now = now or datetime.now()
    today = (now.year, now.month, now.day)

    dated, undated = [], []
    for ev in fetch_all("SELECT * FROM events WHERE status IN ('approved', 'pending')"):
        day = event_date_tuple(ev)
        last_day = event_last_day(ev)  # a multi-day reminder stays listed until its last day
        if not day:
            undated.append(ev)
        elif last_day > today or (include_today and last_day == today):
            dated.append((day, ev))

    dated.sort(key=lambda item: (item[0], item[1].get('id', 0)))
    return [ev for _, ev in dated] + undated


@db_safe(default=list)
def get_eventbrite_cleanup_candidates(day):
    """Events linked to Eventbrite whose Eventbrite event is cancelled, unpublished or closed (cancellation pending) and
    dated `day` ((year, month, day)) or earlier. Undated events are never returned."""
    rows = fetch_all(
        "SELECT * FROM events WHERE eventbrite_event_id IS NOT NULL "
        "AND eventbrite_status IN ('canceled', 'unpublished', 'closed')"
    )
    return [row for row in rows if (event_date_tuple(row) or (9999, 12, 31)) <= tuple(day)]


@db_safe(default=list)
def get_eventbrite_tracked_events():
    """Approved/cancelled events linked to Eventbrite and dated today or later (or yesterday, to catch late cancellations).
    Events already `canceled` on Eventbrite, and `draft` ones (a publish that failed midway, no orders possible), are left
    out: nothing can change on them."""
    yesterday = datetime.now() - timedelta(days=1)
    cutoff = (yesterday.year, yesterday.month, yesterday.day)
    rows = fetch_all(
        "SELECT * FROM events WHERE eventbrite_event_id IS NOT NULL AND status IN ('approved', 'cancelled') "
        "AND COALESCE(eventbrite_status, '') NOT IN ('canceled', 'draft')"
    )
    return [row for row in rows if (event_date_tuple(row) or (0, 0, 0)) >= cutoff]
