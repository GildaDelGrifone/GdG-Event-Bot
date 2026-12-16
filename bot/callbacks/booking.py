import logging

from telegram.error import TelegramError

from core import config
from core.db import get_event, get_user_upcoming_reservations
from bot.keyboards import accepts_waitlist, is_admin_only_booking, is_event_full
from bot.service.booking import handle_seat_booking, handle_seat_unbooking, handle_waitlist_join
from bot.service.reminder_interest import handle_interest_join, handle_interest_leave, handle_interest_maybe
from utils.templates.booking import POPUP_ADMIN_ONLY_BOOKING, POPUP_TABLE_FULL, format_seat_released_from_dm
from utils.templates.common import POPUP_EVENT_NOT_FOUND, format_event_title_link
from utils.templates.public import EVENT_MINE_NONE
from utils.templates.reminder import format_interest_left_from_dm
from utils.event_kinds import is_reminder
from bot.service.listings import render_my_bookings

logger = logging.getLogger(__name__)


async def _alert(query, text):
    try:
        await query.answer(text, show_alert=True)
    except TelegramError as e:
        logger.debug(f"Could not answer callback query: {e}")


async def _refused_as_admin_only(query, event):
    """Admin-only events (paid bookings): explains who to contact instead of booking or releasing. True if refused."""
    if not is_admin_only_booking(event):
        return False
    await _alert(query, POPUP_ADMIN_ONLY_BOOKING)
    return True


async def handle_admin_only_info(query, context, payload):
    """[🔒 Iscrizioni tramite admin] on an admin-only event: a popup, nothing is booked."""
    event = get_event(int(payload))
    if not event:
        await _alert(query, POPUP_EVENT_NOT_FOUND)
        return
    await _alert(query, POPUP_ADMIN_ONLY_BOOKING)


async def handle_full(query, context, payload):
    """The "⏳ Lista d'attesa" button: book if a seat freed up since the keyboard was rendered, else join the queue."""
    event_id = int(payload)
    event = get_event(event_id)
    if not event:
        await _alert(query, POPUP_EVENT_NOT_FOUND)
        return
    if await _refused_as_admin_only(query, event):
        return

    if not is_event_full(event) and not event.get('waitlist_count'):
        await handle_seat_booking(event_id, query.from_user, query, context)
        return
    if not accepts_waitlist(event):
        await _alert(query, POPUP_TABLE_FULL)
        return
    await handle_waitlist_join(event_id, query.from_user, query, context)


async def handle_book(query, context, payload):
    event_id = int(payload)
    event = get_event(event_id)
    if await _refused_as_admin_only(query, event):  # a ➕ Prenota rendered before the event became admin-only
        return
    if event and event.get('waitlist_count'):
        # A seat was freed but people are queued for it: an old ➕ Prenota button must not jump the queue
        await handle_waitlist_join(event_id, query.from_user, query, context)
        return
    await handle_seat_booking(event_id, query.from_user, query, context)


async def handle_unbook(query, context, payload):
    event_id = int(payload)
    if await _refused_as_admin_only(query, get_event(event_id)):
        return
    await handle_seat_unbooking(event_id, query.from_user, query, context)


async def handle_reminder_join(query, context, payload):
    """[🙋 Ci sarò] on a reminder with open sign-ups."""
    await handle_interest_join(int(payload), query.from_user, query, context)


async def handle_reminder_maybe(query, context, payload):
    """[🤔 Forse] on a reminder with open sign-ups."""
    await handle_interest_maybe(int(payload), query.from_user, query, context)


async def handle_reminder_leave(query, context, payload):
    """[➖ Non vengo più] on a reminder: removes the user's "Ci sarò" or "Forse"."""
    await handle_interest_leave(int(payload), query.from_user, query, context)


async def handle_dm_unbook(query, context, payload):
    """[➖ Libera un posto] on the day-of reminder DM: frees one seat; the DM then says so, without the button."""
    event_id = int(payload)
    if await _refused_as_admin_only(query, get_event(event_id)):
        return
    if not await handle_seat_unbooking(event_id, query.from_user, query, context, in_private=True):
        return
    event = get_event(event_id)
    if not event:
        return
    event_link = format_event_title_link(event)
    done = format_interest_left_from_dm(event_link) if is_reminder(event) else format_seat_released_from_dm(event_link)
    try:
        await query.edit_message_text(
            f"{query.message.text_html}\n\n{done}",
            parse_mode="HTML", disable_web_page_preview=True,
        )
    except TelegramError as e:
        logger.debug(f"Could not update the reminder DM: {e}")


async def handle_mine_unbook(query, context, payload):
    """[➖ title] under /event_mine in a private chat: frees one seat and redraws the list in place."""
    user = query.from_user
    event_id = int(payload)
    if await _refused_as_admin_only(query, get_event(event_id)):
        return
    if not await handle_seat_unbooking(event_id, user, query, context, in_private=True):
        return
    events = get_user_upcoming_reservations(user.id, user.username)
    bot_username = getattr(context.bot, "username", None) or config.TELEGRAM_BOT_USERNAME
    view = render_my_bookings(events, bot_username) if events else (EVENT_MINE_NONE, None)
    if not view:
        return
    text, keyboard = view
    try:
        await query.edit_message_text(text, reply_markup=keyboard, parse_mode="HTML", disable_web_page_preview=True)
    except TelegramError as e:
        logger.debug(f"Could not redraw /event_mine: {e}")
