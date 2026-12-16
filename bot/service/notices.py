import asyncio
import html
import logging

from telegram.error import Forbidden, TelegramError

from core import config
from core.db import get_maybes, get_reservations_for_event, get_user_conflicting_events
from utils.templates.booking import (
    CONFLICT_WARNING_FOOTER, CONFLICT_WARNING_MOVED_FOOTER, SEATS_ADDED_ICON, SEATS_REMOVED_ICON, format_admin_action_notice,
    format_conflict_item, format_conflict_warning, format_date_change_dm, format_date_change_notice,
    format_seats_added_verb, format_seats_removed_verb,
)
from utils.templates.common import format_event_title_link
from bot.common.messages import send_with_reply_fallback
from bot.keyboards import get_reminder_keyboard, is_admin_only_booking
from utils.event_kinds import is_reminder
from utils.templates.reminder import format_reminder_moved_dm
from bot.service.mentions import format_subscriber_tag

logger = logging.getLogger(__name__)

# Pause between two DMs, well under Telegram's ~30 messages/second
SEND_INTERVAL = 0.1


def format_subscribers_tags(reservations):
    """Comma-separated mentions of the event's subscribers, one per person."""
    tags = []
    seen = set()
    for res in reservations:
        tag = format_subscriber_tag(res.get('username'), res.get('full_name'), res.get('user_id'))
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    return ", ".join(tags)


def format_conflict_warning_text(user_tag, conflicting_events, footer=CONFLICT_WARNING_FOOTER):
    """Same-day conflict warning for `user_tag` (HTML mention) listing the other events they hold seats on."""
    items = [format_conflict_item(format_event_title_link(ev), ev.get('system')) for ev in conflicting_events]
    return format_conflict_warning(user_tag, len(conflicting_events), items, footer)


def _maybe_recipients(event):
    """The 🤔 Forse answers of a reminder (core.db.interest) shaped like reservations, marked `maybe`."""
    return [
        {'user_id': m.get('user_id'), 'username': m.get('username'), 'full_name': m.get('full_name'),
         'seats_booked': 0, 'source': 'telegram', 'maybe': True}
        for m in get_maybes(event['id'])
    ]


def event_recipients(event, include_maybes=True):
    """Who to tag and DM about the event: its reservations, plus the 🤔 Forse answers of a reminder."""
    rows = list(get_reservations_for_event(event['id']))
    if include_maybes and is_reminder(event):
        rows += _maybe_recipients(event)
    return rows


def _dm_reachable(reservation):
    """Telegram reservation with seats (or a 🤔 Forse answer) and a user id (rows an admin added by username have none)."""
    if reservation.get('source') == 'eventbrite' or not reservation.get('user_id'):
        return False
    return reservation.get('maybe') or int(reservation.get('seats_booked') or 0) > 0


async def dm_event_subscribers(bot, event, text_for, keyboard=None, interval=None, label="DM", include_maybes=True):
    """DMs each Telegram subscriber of `event` the text `text_for(reservation)` (HTML), with `keyboard` if given.

    On a reminder the 🤔 Forse answers are included (rows with `maybe=True`) unless include_maybes is False.
    Users who never opened a private chat with the bot cannot be reached (Forbidden): they are skipped, like
    Eventbrite attendees and rows without a user id. Returns (sent, skipped).
    """
    interval = SEND_INTERVAL if interval is None else interval
    sent = skipped = 0
    for reservation in event_recipients(event, include_maybes):
        if not _dm_reachable(reservation):
            continue
        user_id = reservation['user_id']
        try:
            await bot.send_message(
                chat_id=user_id, text=text_for(reservation), reply_markup=keyboard,
                parse_mode="HTML", disable_web_page_preview=True,
            )
            sent += 1
        except Forbidden:
            skipped += 1
        except TelegramError as e:
            skipped += 1
            logger.warning(f"{label}: could not DM user {user_id} for event #{event['id']}: {e}")
        await asyncio.sleep(interval)
    return sent, skipped


def discussion_chat_id():
    """DISCUSSION_GROUP_ID as an int, or None when unset/invalid."""
    if not config.DISCUSSION_GROUP_ID:
        return None
    try:
        return int(config.DISCUSSION_GROUP_ID)
    except (ValueError, TypeError):
        return None


async def send_discussion_notice(context, event, text, label):
    """Posts to the discussion group, replying to the event's booking message when known."""
    chat_id = discussion_chat_id()
    if chat_id is None:
        return
    if not event.get('telegram_message_id'):
        return  # never posted on Telegram (Eventbrite-only event): the group has nothing to reply to
    await send_with_reply_fallback(
        context.bot, chat_id, text, event.get('discussion_message_id'), log=logger, label=label
    )


def _admin_suffix(admin_user):
    if not admin_user:
        return ""
    if getattr(admin_user, 'username', None):
        return f" (@{admin_user.username})"
    if getattr(admin_user, 'first_name', None):
        return f" ({html.escape(admin_user.first_name)})"
    return ""


async def send_admin_action_notice(
    context,
    event,
    target_username=None,
    target_user_id=None,
    action="add",
    seats=1,
    admin_user=None,
    target_full_name=None,
):
    """Tells the discussion group that an *event* admin (not a group admin) changed someone's seats."""
    if not event or event.get('status') not in ('approved', 'cancelled'):
        return

    user_tag = format_subscriber_tag(target_username, target_full_name, target_user_id) or "Utente"
    seats_count = max(1, int(seats or 1))
    if action == "add":
        icon, verb = SEATS_ADDED_ICON, format_seats_added_verb(seats_count)
    else:
        icon, verb = SEATS_REMOVED_ICON, format_seats_removed_verb(seats_count)

    text = format_admin_action_notice(_admin_suffix(admin_user), icon, verb, user_tag, format_event_title_link(event))
    await send_discussion_notice(context, event, text, label="admin action notice")


async def _warn_moved_conflicts(context, event):
    """After a day change: the usual same-day conflict warning for each subscriber booked elsewhere on the new day."""
    chat_id = discussion_chat_id()
    if chat_id is None or not event.get('telegram_message_id'):
        return
    for res in get_reservations_for_event(event['id']):
        if res.get('source') == 'eventbrite' or int(res.get('seats_booked') or 0) <= 0:
            continue
        if not (res.get('user_id') or res.get('username')):
            continue
        conflicts = get_user_conflicting_events(event['id'], user_id=res.get('user_id'), username=res.get('username'))
        if not conflicts:
            continue
        tag = format_subscriber_tag(res.get('username'), res.get('full_name'), res.get('user_id')) or "Utente"
        await send_with_reply_fallback(
            context.bot, chat_id, format_conflict_warning_text(tag, conflicts, CONFLICT_WARNING_MOVED_FOOTER),
            event.get('discussion_message_id'), log=logger, label="moved-event conflict warning",
        )


async def send_date_change_notice(context, old_event, event):
    """Tells the subscribers that an approved event moved to another date or time.

    Tags them in the discussion group (reply to the booking message), DMs each one, and, when the day changed,
    sends the same-day conflict warning to those already booked on another event that day. Never raises.
    """
    event_link = format_event_title_link(event)
    old_date, new_date = old_event.get('date'), event.get('date')
    try:
        tags = format_subscribers_tags(event_recipients(event))
        await send_discussion_notice(context, event, format_date_change_notice(event_link, old_date, new_date, tags),
                                     label="date change notice")
    except Exception as e:
        logger.error(f"Date change notice failed for event #{event['id']}: {e}")

    try:
        can_release = not is_admin_only_booking(event)

        def text_for(res):
            if is_reminder(event):  # "Ci sarò" and "Forse" answers of a reminder
                return format_reminder_moved_dm(event_link, old_date, new_date, maybe=bool(res.get('maybe')))
            return format_date_change_dm(event_link, old_date, new_date, int(res['seats_booked']), can_release)

        sent, skipped = await dm_event_subscribers(
            context.bot, event, text_for, keyboard=get_reminder_keyboard(event), label="Date change",
        )
        logger.info(f"Date change of event #{event['id']}: {sent} subscribers DMed, {skipped} not reachable.")
    except Exception as e:
        logger.error(f"Date change DMs failed for event #{event['id']}: {e}")

    if old_event.get('normalized_date') != event.get('normalized_date'):
        try:
            await _warn_moved_conflicts(context, event)
        except Exception as e:
            logger.error(f"Date change conflict check failed for event #{event['id']}: {e}")
