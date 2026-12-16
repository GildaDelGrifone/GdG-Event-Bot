from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core import config
from core.db import get_event
from core.eventbrite import dashboard_url, eventbrite_enabled, order_cancel_url, order_url
from bot.state import runtime_state
from utils.templates.keyboards import (
    BUTTON_ADD_SUBSCRIBER, BUTTON_BACK, BUTTON_BOOK, BUTTON_CANCEL_EVENT, BUTTON_CLOSE, BUTTON_CONFIRM_CANCEL,
    BUTTON_CONFIRM_DELETE, BUTTON_DELETE, BUTTON_DELETE_EVENT, BUTTON_DISCARD, BUTTON_DISCARD_ARTICLE, BUTTON_DISCARD_RECAP, BUTTON_EB_CANCEL, BUTTON_EB_COMPLETE_CANCEL,
    BUTTON_EB_CONFIRM_CANCEL, BUTTON_EB_DASHBOARD_LINK, BUTTON_EB_PUBLISH, BUTTON_EB_RECREATE, BUTTON_FULL, BUTTON_SOLD_OUT,
    BUTTON_LIST, BUTTON_MANAGE_SUBS, BUTTON_PUBLISH, BUTTON_PUBLISH_EB_ONLY, BUTTON_PUBLISH_PLUS_EB,
    BUTTON_PUBLISH_ASTRO, BUTTON_PUBLISH_RECAP, BUTTON_PUBLISH_TELEGRAM_AND_EB, BUTTON_PUBLISH_WORDPRESS,
    BUTTON_EB_UNMUTE, format_eb_order_button, format_eb_unmute_panel_button,
    BUTTON_REACTIVATE, BUTTON_REFRESH, BUTTON_RESTORE, BUTTON_EDIT_MENU, format_edit_type_button,
    BUTTON_ADMIN_ONLY_BOOKING, format_admin_only_toggle_button,
    BUTTON_INTEREST_JOIN, BUTTON_INTEREST_LEAVE, BUTTON_INTEREST_MAYBE, format_signups_toggle_button,
    BUTTON_UNBOOK, BUTTON_CALENDAR, BUTTON_RELEASE_SEAT, SUBSCRIBER_FALLBACK_NAME, format_release_seat_button, format_decrement_seat_button, format_eventbrite_order_row_button,
    format_increment_seat_button, format_schedule_advance_button, format_schedule_day_button, format_venue_button,
)
from utils.templates.common import ASSOCIATION_ADDRESS
from utils.templates.edit import EDIT_MENU_FIELDS, REMINDER_EDIT_MENU_FIELDS
from utils.event_kinds import is_reminder, reminder_signups_open
from utils.templates.subscribers import format_reservation_subscriber_display
from utils.date_utils import google_calendar_url

# (callback key, Italian day name) for the repost schedule toggles, in display order
SCHEDULE_DAYS = (
    ("lun", "Lunedì"),
    ("mer", "Mercoledì"),
    ("ven", "Venerdì"),
    ("sab", "Sabato"),
    ("dom", "Domenica"),
)
SCHEDULE_DAY_NAMES = dict(SCHEDULE_DAYS)


def _manage_subs_button(event_id):
    return InlineKeyboardButton(BUTTON_MANAGE_SUBS, callback_data=f"manage_subs_{event_id}")


def get_venue_keyboard(venues, current_id, default_id):
    """One button per venue; `venues` is [(id, name)], the venue in use is marked ✅ and the default tagged."""
    rows = []
    for venue_id, name in venues:
        label = format_venue_button(name, venue_id == current_id, venue_id == default_id)
        rows.append([InlineKeyboardButton(label, callback_data=f"ebvenue_{venue_id}")])
    rows.append([InlineKeyboardButton(BUTTON_CLOSE, callback_data="ebvenue_close")])
    return InlineKeyboardMarkup(rows)


def get_approval_keyboard(event_id):
    publish = InlineKeyboardButton(BUTTON_PUBLISH, callback_data=f"publish_event_{event_id}")
    discard = InlineKeyboardButton(BUTTON_DISCARD, callback_data=f"discard_event_{event_id}")
    eventbrite_only = eventbrite_enabled() and runtime_state.eventbrite_only  # /bot_eventbrite_only_toggle
    rows = [[discard] if eventbrite_only else [publish, discard]]
    if eventbrite_only:
        rows.append([
            InlineKeyboardButton(BUTTON_PUBLISH_TELEGRAM_AND_EB, callback_data=f"publish_eb_event_{event_id}"),
            InlineKeyboardButton(BUTTON_PUBLISH_EB_ONLY, callback_data=f"publish_eb_only_{event_id}"),
        ])
    elif eventbrite_enabled():
        rows.append([InlineKeyboardButton(BUTTON_PUBLISH_PLUS_EB, callback_data=f"publish_eb_event_{event_id}")])
    rows.append([_manage_subs_button(event_id), _edit_menu_button(event_id)])
    return InlineKeyboardMarkup(rows)


def _edit_menu_button(event_id):
    return InlineKeyboardButton(BUTTON_EDIT_MENU, callback_data=f"editmenu_{event_id}")


def get_edit_menu_keyboard(event):
    """✏️ Modifica: one button per editable field (two per row), the type toggle and ↩️ Indietro.

    A reminder gets only its own fields (title, start, end, text) and ↩️ Indietro."""
    event_id = event['id']
    fields = REMINDER_EDIT_MENU_FIELDS if is_reminder(event) else EDIT_MENU_FIELDS
    buttons = [InlineKeyboardButton(label, callback_data=f"editfield_{event_id}_{key}")
               for key, label, _cmd, _hint in fields]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if is_reminder(event):
        rows.append([InlineKeyboardButton(format_signups_toggle_button(reminder_signups_open(event)),
                                          callback_data=f"editinterest_{event_id}")])
        rows.append([InlineKeyboardButton(BUTTON_BACK, callback_data=f"editback_{event_id}")])
        return InlineKeyboardMarkup(rows)
    rows.append([InlineKeyboardButton(format_edit_type_button(event.get('is_roleplay')), callback_data=f"edittype_{event_id}")])
    rows.append([InlineKeyboardButton(format_admin_only_toggle_button(is_admin_only_booking(event)),
                                      callback_data=f"editadminbook_{event_id}")])
    rows.append([InlineKeyboardButton(BUTTON_BACK, callback_data=f"editback_{event_id}")])
    return InlineKeyboardMarkup(rows)


def admin_card_keyboard(event):
    """The buttons the admin card shows for the event's current status."""
    status, event_id = event.get('status'), event['id']
    if status == 'approved':
        return get_approved_event_keyboard(event_id, event)
    if status == 'cancelled':
        return get_cancelled_event_keyboard(event_id)
    if status == 'discarded':
        return get_discarded_event_keyboard(event_id)
    return get_approval_keyboard(event_id)


def get_approved_event_keyboard(event_id, event=None):
    rows = [[
        InlineKeyboardButton(BUTTON_CANCEL_EVENT, callback_data=f"cancel_event_{event_id}"),
        _manage_subs_button(event_id),
    ]]
    if eventbrite_enabled():
        if event and event.get('eventbrite_event_id'):
            rows.append(_eventbrite_row(event_id, event))
        elif not is_admin_only_booking(event):  # anyone could book it on Eventbrite
            rows.append([InlineKeyboardButton(BUTTON_EB_PUBLISH, callback_data=f"eb_publish_{event_id}")])
    rows.append([_edit_menu_button(event_id)])
    return InlineKeyboardMarkup(rows)


def _eventbrite_row(event_id, event):
    """Dashboard link plus the Eventbrite-only action that fits the current Eventbrite state."""
    row = [InlineKeyboardButton(BUTTON_EB_DASHBOARD_LINK, url=dashboard_url(event['eventbrite_event_id']))]
    status = event.get('eventbrite_status')
    if status in ('live', 'unpublished'):
        row.append(InlineKeyboardButton(BUTTON_EB_CANCEL, callback_data=f"eb_cancel_ask_{event_id}"))
    elif status == 'closed':
        row.append(InlineKeyboardButton(BUTTON_EB_COMPLETE_CANCEL, callback_data=f"eb_cancel_retry_{event_id}"))
    elif status == 'canceled':
        row.append(InlineKeyboardButton(BUTTON_EB_RECREATE, callback_data=f"eb_recreate_{event_id}"))
    return row


# Callback marker of the confirmation prompts sent by /event_cancel, /event_cancel_eventbrite and /event_delete:
# there the clicked message is the prompt, not the admin card (bot.callbacks.events._parse_payload)
COMMAND_MARKER = "_cmd"


def _confirmation_keyboard(confirm_label, confirm_prefix, abort_prefix, event_id, from_command):
    marker = COMMAND_MARKER if from_command else ""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(confirm_label, callback_data=f"{confirm_prefix}{event_id}{marker}"),
        InlineKeyboardButton(BUTTON_BACK, callback_data=f"{abort_prefix}{event_id}{marker}"),
    ]])


def get_eventbrite_cancel_confirmation_keyboard(event_id, from_command=False):
    """Confirmation for [🚫 Annulla su Eventbrite]: cancels only the Eventbrite event, Telegram stays active."""
    return _confirmation_keyboard(BUTTON_EB_CONFIRM_CANCEL, "eb_cancel_do_", "cancel_abort_", event_id, from_command)


def get_cancel_confirmation_keyboard(event_id, from_command=False):
    """Shown in place of the approved-card buttons after [❌ Annulla Evento], so a misclick cannot cancel an event."""
    return _confirmation_keyboard(BUTTON_CONFIRM_CANCEL, "cancel_confirm_", "cancel_abort_", event_id, from_command)


def get_cancelled_event_keyboard(event_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(BUTTON_REACTIVATE, callback_data=f"reactivate_event_{event_id}"),
            _manage_subs_button(event_id),
        ],
        [InlineKeyboardButton(BUTTON_DELETE_EVENT, callback_data=f"delete_event_{event_id}")],
    ])


def get_delete_confirmation_keyboard(event_id, from_command=False):
    """Shown in place of the cancelled-card buttons after [🗑️ Elimina evento]: the deletion cannot be undone."""
    return _confirmation_keyboard(BUTTON_CONFIRM_DELETE, "delete_confirm_", "delete_abort_", event_id, from_command)


def get_discarded_event_keyboard(event_id):
    """A discarded event is kept for DISCARDED_RETENTION_DAYS; until then it can be put back to pending."""
    return InlineKeyboardMarkup([[InlineKeyboardButton(BUTTON_RESTORE, callback_data=f"restore_event_{event_id}")]])


def _short(name, limit=12):
    return name if len(name) <= limit else name[:limit - 1] + "…"


def get_eventbrite_churn_keyboard(eb_event_id, orders, mute_id):
    """Churn alert: one "Cancel order" link per order the silenced name still holds, then [🔔 Riattiva annunci]."""
    rows = []
    if eb_event_id:
        rows = [
            [InlineKeyboardButton(format_eb_order_button(name, seats), url=order_cancel_url(eb_event_id, order_id))]
            for order_id, name, seats in orders
        ]
    rows.append([InlineKeyboardButton(BUTTON_EB_UNMUTE, callback_data=f"ebmute_clear_{mute_id}")])
    return InlineKeyboardMarkup(rows)


def get_subscribers_management_keyboard(event_id, reservations, event=None, mutes=None):
    keyboard = []
    for res in reservations:
        if res.get('source') == 'eventbrite':
            # Managed on Eventbrite: a single button that opens the order's page instead of ± seats
            name = (res.get('full_name') or '').strip() or SUBSCRIBER_FALLBACK_NAME
            name = name if len(name) <= 12 else name[:11] + "…"
            if res.get('eventbrite_order_id'):
                keyboard.append([InlineKeyboardButton(
                    format_eventbrite_order_row_button(name, res.get('seats_booked', 1)), url=order_url(res['eventbrite_order_id'])
                )])
            continue
        label = format_reservation_subscriber_display(res, as_html=False)
        label = label if len(label) <= 12 else label[:11] + "…"
        seats = res.get('seats_booked', 1)
        res_id = res['id']
        keyboard.append([
            InlineKeyboardButton(format_decrement_seat_button(label, seats), callback_data=f"sub_dec_{event_id}_{res_id}"),
            InlineKeyboardButton(format_increment_seat_button(label, seats), callback_data=f"sub_inc_{event_id}_{res_id}"),
        ])
    for mute in mutes or []:  # names silenced by the Eventbrite churn detection
        keyboard.append([InlineKeyboardButton(
            format_eb_unmute_panel_button(_short(mute['name'], 20)), callback_data=f"ebmute_panel_{mute['id']}"
        )])
    keyboard.append([InlineKeyboardButton(BUTTON_ADD_SUBSCRIBER, callback_data=f"sub_addnew_{event_id}")])
    keyboard.append([
        InlineKeyboardButton(BUTTON_REFRESH, callback_data=f"manage_subs_{event_id}"),
        InlineKeyboardButton(BUTTON_CLOSE, callback_data=f"close_subs_{event_id}"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_recap_approval_keyboard(date_str):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(BUTTON_PUBLISH_RECAP, callback_data=f"publish_recap_{date_str}"),
        InlineKeyboardButton(BUTTON_DISCARD_RECAP, callback_data=f"discard_recap_{date_str}"),
    ]])


def get_wp_publish_keyboard(post_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(BUTTON_PUBLISH_WORDPRESS, callback_data=f"publish_wp_{post_id}"),
        InlineKeyboardButton(BUTTON_DISCARD_ARTICLE, callback_data=f"discard_wp_{post_id}"),
    ]])


def get_astro_publish_keyboard(date_str):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(BUTTON_PUBLISH_ASTRO, callback_data=f"publish_astro_{date_str}"),
        InlineKeyboardButton(BUTTON_DISCARD_ARTICLE, callback_data=f"discard_astro_{date_str}"),
    ]])


def is_admin_only_booking(event):
    """True when only admins add and remove people (e.g. a paid lesson): no public booking or release buttons."""
    return bool(event and event.get('admin_only_booking'))


def is_event_full(event):
    if not event:
        return False
    max_seats = event.get('max_seats')
    booked_seats = int(event.get('booked_seats', 0) or 0)
    return max_seats is not None and booked_seats >= int(max_seats)


def accepts_waitlist(event):
    """Only events with a positive seat limit take a queue: 0/0 Completo is a private table, nobody gets in."""
    max_seats = event.get('max_seats') if event else None
    return max_seats is not None and int(max_seats) > 0


def get_event_booking_keyboard(event_id, event=None, bot_username=None):
    """Booking buttons of the channel post and discussion reply. A reminder has none, or the sign-up buttons when an
    admin opened its sign-ups (get_reminder_interest_keyboard)."""
    if event is None:
        event = get_event(event_id)
    if is_reminder(event):
        return get_reminder_interest_keyboard(event_id, event, bot_username) if reminder_signups_open(event) else None

    admin_only = is_admin_only_booking(event)
    if admin_only:
        row = [InlineKeyboardButton(BUTTON_ADMIN_ONLY_BOOKING, callback_data=f"adminbook_{event_id}")]
    elif is_event_full(event):
        label = BUTTON_FULL if accepts_waitlist(event) else BUTTON_SOLD_OUT
        row = [InlineKeyboardButton(label, callback_data=f"full_{event_id}")]
    else:
        row = [InlineKeyboardButton(BUTTON_BOOK, callback_data=f"book_{event_id}")]

    if bot_username is None:
        bot_username = config.TELEGRAM_BOT_USERNAME
    if bot_username:
        clean_username = bot_username.lstrip('@')
        row.append(InlineKeyboardButton(BUTTON_LIST, url=f"https://t.me/{clean_username}?start=subs_{event_id}"))

    if not admin_only:
        row.append(InlineKeyboardButton(BUTTON_UNBOOK, callback_data=f"unbook_{event_id}"))
    return InlineKeyboardMarkup([row])


def get_schedule_repost_keyboard(scheduled_id, active_days=None, advance_days=0):
    active_lower = {str(d).strip().lower() for d in (active_days or [])}

    def day_button(key, name):
        active = key in active_lower or name.lower() in active_lower
        return InlineKeyboardButton(format_schedule_day_button(name, active), callback_data=f"sched_toggle_{scheduled_id}_{key}")

    day_buttons = [day_button(key, name) for key, name in SCHEDULE_DAYS]
    return InlineKeyboardMarkup([
        day_buttons[:3],
        day_buttons[3:],
        [
            InlineKeyboardButton("➖", callback_data=f"sched_adv_{scheduled_id}_dec"),
            InlineKeyboardButton(format_schedule_advance_button(advance_days or 0), callback_data=f"sched_adv_{scheduled_id}_noop"),
            InlineKeyboardButton("➕", callback_data=f"sched_adv_{scheduled_id}_inc"),
        ],
        [
            InlineKeyboardButton(BUTTON_DELETE, callback_data=f"sched_del_{scheduled_id}"),
            InlineKeyboardButton(BUTTON_CLOSE, callback_data=f"sched_close_{scheduled_id}"),
        ],
    ])


def _calendar_button(event, label=BUTTON_CALENDAR):
    url = google_calendar_url(event, location=ASSOCIATION_ADDRESS)
    return InlineKeyboardButton(label, url=url) if url else None


def _list_url(event_id, bot_username):
    if bot_username is None:
        bot_username = config.TELEGRAM_BOT_USERNAME
    return f"https://t.me/{bot_username.lstrip('@')}?start=subs_{event_id}" if bot_username else None


def get_reminder_interest_keyboard(event_id, event, bot_username=None):
    """A reminder with open sign-ups: [🙋 Ci sarò] [🤔 Forse] / [👥 Lista] [➖ Non vengo più]."""
    second_row = []
    list_url = _list_url(event_id, bot_username)
    if list_url:
        second_row.append(InlineKeyboardButton(BUTTON_LIST, url=list_url))
    second_row.append(InlineKeyboardButton(BUTTON_INTEREST_LEAVE, callback_data=f"remleave_{event_id}"))
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(BUTTON_INTEREST_JOIN, callback_data=f"remjoin_{event_id}"),
         InlineKeyboardButton(BUTTON_INTEREST_MAYBE, callback_data=f"remmaybe_{event_id}")],
        second_row,
    ])


def get_reminder_keyboard(event):
    """Day-of reminder DM: release a seat (dmunbook_<id>, not on admin-only events) and add the event to Google Calendar.

    On a reminder the release button reads ➖ Non vengo più and appears only while its sign-ups are open."""
    row = []
    if is_reminder(event):
        if reminder_signups_open(event):
            row.append(InlineKeyboardButton(BUTTON_INTEREST_LEAVE, callback_data=f"dmunbook_{event['id']}"))
    elif not is_admin_only_booking(event):
        row.append(InlineKeyboardButton(BUTTON_RELEASE_SEAT, callback_data=f"dmunbook_{event['id']}"))
    calendar = _calendar_button(event)
    if calendar:
        row.append(calendar)
    return InlineKeyboardMarkup([row]) if row else None


def get_event_mine_keyboard(events):
    """/event_mine in a private chat: one row per booked event, [➖ title] (mineunbook_<id>) and [📅].

    Admin-only events (only an admin can free the seat) get just [📅]."""
    rows = []
    for event in events:
        row = []
        if not is_admin_only_booking(event):
            row.append(InlineKeyboardButton(format_release_seat_button(event.get('title') or "Evento"),
                                            callback_data=f"mineunbook_{event['id']}"))
        calendar = _calendar_button(event, label="📅")
        if calendar:
            row.append(calendar)
        if row:
            rows.append(row)
    return InlineKeyboardMarkup(rows) if rows else None
