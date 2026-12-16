import logging

from core import config
from core.db import get_event, book_seat, join_waitlist, leave_waitlist, unbook_seat, get_user_conflicting_events
from utils.templates.booking import (
    POPUP_TABLE_FULL, POPUP_WAITLIST_LEFT, format_booking_notice, format_unbooking_notice, format_waitlist_already_popup, format_waitlist_joined_popup,
)
from utils.event_kinds import is_reminder
from utils.templates.common import format_event_title_link
from utils.templates.eventbrite import EVENTBRITE_TAKEN
from bot.common.messages import send_with_reply_fallback
from bot.service.notices import format_conflict_warning_text
from bot.service.reminder_interest import handle_interest_join, handle_interest_leave
from bot.service.mentions import describe_telegram_user, format_user_mention, get_user_display_name_and_username
from bot.service.eventbrite import reserve_on_eventbrite
from bot.service.eventbrite_poll import poll_event_now
from bot.service.posts import update_event_messages

logger = logging.getLogger(__name__)


def format_conflict_warning_message(user, conflicting_events):
    return format_conflict_warning_text(format_user_mention(user), conflicting_events)


async def send_conflict_warning(context, event, user, conflicting_events, notify_chat, reply_to_message_id=None):
    if not conflicting_events:
        return
    await send_with_reply_fallback(
        context.bot, notify_chat, format_conflict_warning_message(user, conflicting_events),
        reply_to_message_id, log=logger, label="conflict warning",
    )


def _notification_target(query, event):
    """Where booking notices go: the discussion group, replying to the clicked message or the stored booking reply."""
    notify_chat = int(config.DISCUSSION_GROUP_ID) if config.DISCUSSION_GROUP_ID else query.message.chat_id
    if query.message and query.message.chat_id == notify_chat:
        return notify_chat, query.message.message_id
    disc_msg_id = event.get('discussion_message_id')
    return notify_chat, int(disc_msg_id) if disc_msg_id else None


async def _answer_and_log(query, user, action, event_id, success, msg):
    """action is "book" or "unbook"."""
    user_identifier = describe_telegram_user(user)
    if success:
        logger.info(f"{user_identifier} successfully {action}ed a seat for event #{event_id}.")
    else:
        logger.warning(f"{user_identifier} failed to {action} a seat for event #{event_id}: {msg}")
    try:
        await query.answer(msg, show_alert=not success)
    except Exception as e:
        logger.debug(f"Error answering callback query: {e}")


async def _warn_on_same_day_conflicts(context, event_id, event, user, notify_chat, reply_id):
    try:
        conflicting_events = get_user_conflicting_events(
            event_id=event_id,
            user_id=user.id,
            username=user.username or user.first_name,
        )
        await send_conflict_warning(
            context=context,
            event=event,
            user=user,
            conflicting_events=conflicting_events,
            notify_chat=notify_chat,
            reply_to_message_id=reply_id,
        )
    except Exception as e:
        logger.error(f"Error checking or sending conflict warning: {e}")


async def handle_seat_booking(event_id, user, query, context):
    if is_reminder(get_event(event_id)):  # a stale ➕ Prenota on a reminder: its sign-ups have their own flow
        return await handle_interest_join(event_id, user, query, context)
    clean_username, clean_fullname = get_user_display_name_and_username(user)
    success, msg = book_seat(event_id, user.id, username=clean_username, full_name=clean_fullname)
    if success and not await reserve_on_eventbrite(context, event_id):
        # Eventbrite sold the last seat between two polls: undo, then let the poll pull its orders in
        unbook_seat(event_id, user.id, username=clean_username)
        await poll_event_now(context, event_id)
        success, msg = False, EVENTBRITE_TAKEN
    await _answer_and_log(query, user, "book", event_id, success, msg)
    if not success:
        if msg == EVENTBRITE_TAKEN:
            await update_event_messages(context, event_id, current_query=query)
        return

    event = get_event(event_id)
    if not event:
        return
    await update_event_messages(context, event_id, event=event, current_query=query)

    notify_chat, reply_id = _notification_target(query, event)
    text = format_booking_notice(format_user_mention(user), format_event_title_link(event))
    await send_with_reply_fallback(context.bot, notify_chat, text, reply_id, log=logger, label="booking notification")
    await _warn_on_same_day_conflicts(context, event_id, event, user, notify_chat, reply_id)


async def handle_waitlist_join(event_id, user, query, context):
    """The full-event button: queues the user (popup with the position) and refreshes the post's queue count."""
    clean_username, clean_fullname = get_user_display_name_and_username(user)
    position, added = join_waitlist(event_id, user.id, username=clean_username, full_name=clean_fullname)
    if not position:
        popup = POPUP_TABLE_FULL
    elif added:
        popup = format_waitlist_joined_popup(position)
        logger.info(f"{describe_telegram_user(user)} joined the waitlist of event #{event_id} (position {position}).")
    else:
        popup = format_waitlist_already_popup(position)
    try:
        await query.answer(popup, show_alert=True)
    except Exception as e:
        logger.debug(f"Error answering callback query: {e}")
    if added:
        await update_event_messages(context, event_id, current_query=query)


async def handle_seat_unbooking(event_id, user, query, context, in_private=False):
    """➖ Annulla (or a release button in a private chat, in_private=True). Returns True when a seat was freed.

    From a private chat the clicked message is not the discussion reply, so it is never passed to
    update_event_messages as current_query, and the notice goes to the discussion group.
    """
    if is_reminder(get_event(event_id)):  # ➖ from a DM, /event_mine or a stale button: silent withdrawal
        return await handle_interest_leave(event_id, user, query, context, in_private=in_private)
    current_query = None if in_private else query
    success, msg = unbook_seat(event_id, user.id, username=getattr(user, 'username', None))
    if not success and leave_waitlist(event_id, user.id):
        # No seat to free, but queued: ➖ Annulla takes the user off the waitlist
        logger.info(f"{describe_telegram_user(user)} left the waitlist of event #{event_id}.")
        await _answer_and_log(query, user, "unbook", event_id, True, POPUP_WAITLIST_LEFT)
        await update_event_messages(context, event_id, current_query=current_query)
        return False
    await _answer_and_log(query, user, "unbook", event_id, success, msg)
    if not success:
        return False

    event = get_event(event_id)
    if not event:
        return True
    await update_event_messages(context, event_id, event=event, current_query=current_query)

    if in_private and config.DISCUSSION_GROUP_ID:
        reply_id = event.get('discussion_message_id')
        notify_chat, reply_id = int(config.DISCUSSION_GROUP_ID), int(reply_id) if reply_id else None
    else:
        notify_chat, reply_id = _notification_target(query, event)
    text = format_unbooking_notice(format_user_mention(user), format_event_title_link(event))
    await send_with_reply_fallback(context.bot, notify_chat, text, reply_id, log=logger, label="unbooking notification")
    return True
