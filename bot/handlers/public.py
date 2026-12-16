import logging
import re
from datetime import date

from telegram import Update
from telegram.ext import ContextTypes

from core import config
from core.db import (
    get_event, get_maybes, get_reservations_for_event, get_upcoming_events, get_user_upcoming_reservations, get_waitlist,
)
from utils.templates.public import (
    EVENT_MINE_NONE, EVENT_NEXT_CANCELLED_SUFFIX, EVENT_NEXT_DATE_PAST, EVENT_NEXT_INVALID_DATE, EVENT_NEXT_NONE,
    EVENT_NEXT_PENDING_SUFFIX, EVENT_REMOVED, EVENT_SUBS_INVALID_ID, EVENT_SUBS_USAGE, START_INVALID_ID,
    START_WELCOME, format_event_mine_prefix, format_event_next_entry, format_event_next_none_for_day, format_event_next_prefix,
)
from utils.templates.subscribers import format_event_participants_message
from utils.date_utils import DAYS_IT, parse_day_filter
from utils.event_kinds import is_reminder, runs_on
from utils.templates.reminder import format_event_next_reminder_entry
from bot.common.auth import describe_user, is_command_chat
from bot.common.messages import reply_in_chunks, resolve_message
from bot.service.listings import event_links, event_title_and_date, format_event_mine_entry_for, render_my_bookings

logger = logging.getLogger(__name__)


def _format_event_next_entry(ev, bot_username):
    escaped_title, escaped_date = event_title_and_date(ev)

    status_suffix = ""
    if ev.get('status') == 'pending':
        status_suffix = EVENT_NEXT_PENDING_SUFFIX
    elif ev.get('status') == 'cancelled':
        status_suffix = EVENT_NEXT_CANCELLED_SUFFIX

    if is_reminder(ev):
        return format_event_next_reminder_entry(ev['id'], escaped_title, status_suffix, ev, event_links(ev, bot_username))
    return format_event_next_entry(ev['id'], escaped_title, status_suffix, escaped_date, event_links(ev, bot_username))


def _day_argument(message):
    """The date typed after /event_next (or /event_next@bot); "" otherwise, e.g. for the /start event_next deep link."""
    parts = (message.text or "").split(maxsplit=1)
    if not parts or parts[0].split("@")[0].lower() != "/event_next":
        return ""
    return parts[1].strip() if len(parts) > 1 else ""


async def event_next_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = resolve_message(update)
    if not message or not update.effective_chat or not is_command_chat(update):
        return

    chat = update.effective_chat
    chat_id_str = str(chat.id)
    chat_type = getattr(chat, "type", "")

    logger.info(f"{describe_user(update.effective_user, role='User')} requested upcoming events (/event_next) in chat {chat_id_str} ({chat_type}).")

    day = None
    day_text = _day_argument(message)
    if day_text:
        day = parse_day_filter(day_text)
        if day is None:
            await message.reply_text(EVENT_NEXT_INVALID_DATE)
            return
        if day < date.today():
            await message.reply_text(EVENT_NEXT_DATE_PAST)
            return

    events = get_upcoming_events(include_today=True)
    if day:
        # a multi-day reminder is listed on every day it runs
        events = [ev for ev in events if runs_on(ev, (day.year, day.month, day.day))]
    day_label = f"{DAYS_IT[day.weekday()]} {day.strftime('%d-%m-%Y')}" if day else ""
    if not events:
        await message.reply_text(format_event_next_none_for_day(day_label) if day else EVENT_NEXT_NONE)
        return

    bot_username = getattr(getattr(context, 'bot', None), 'username', None) or config.TELEGRAM_BOT_USERNAME
    await reply_in_chunks(
        message,
        [_format_event_next_entry(ev, bot_username) for ev in events],
        limit=3800,
        prefix=format_event_next_prefix(day_label),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


async def event_mine_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """The events the calling user is booked to, today and in the future."""
    message = resolve_message(update)
    user = update.effective_user
    if not message or not user or not update.effective_chat or not is_command_chat(update):
        return

    logger.info(f"{describe_user(user, role='User')} requested their bookings (/event_mine) in chat {update.effective_chat.id}.")
    events = get_user_upcoming_reservations(user.id, user.username)
    if not events:
        await message.reply_text(EVENT_MINE_NONE)
        return

    bot_username = getattr(getattr(context, 'bot', None), 'username', None) or config.TELEGRAM_BOT_USERNAME
    if getattr(update.effective_chat, "type", "") == "private":
        # In a private chat the list carries buttons: release a seat, add to Google Calendar
        view = render_my_bookings(events, bot_username)
        if view:
            text, keyboard = view
            await message.reply_text(text, reply_markup=keyboard, parse_mode="HTML", disable_web_page_preview=True)
            return
    await reply_in_chunks(
        message,
        [format_event_mine_entry_for(ev, bot_username) for ev in events],
        limit=3800,
        prefix=format_event_mine_prefix(),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


async def _reply_with_participants(message, event_id):
    event = get_event(event_id)
    if not event:
        await message.reply_text(EVENT_REMOVED)
        return
    text = format_event_participants_message(event, get_reservations_for_event(event_id), get_waitlist(event_id),
                                             get_maybes(event_id))
    await message.reply_text(text, parse_mode="HTML", disable_web_page_preview=True)


async def event_subs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = resolve_message(update)
    if not message:
        return

    event_id_str = None
    if context.args:
        event_id_str = context.args[0]
    else:
        text = (message.text or message.caption or "").strip()
        m = re.match(r"^/(?:event_subs|subs)(?:_|\s+)(\d+)", text, re.IGNORECASE)
        if m:
            event_id_str = m.group(1)

    if not event_id_str:
        await message.reply_text(EVENT_SUBS_USAGE)
        return

    try:
        event_id = int(event_id_str)
    except ValueError:
        await message.reply_text(EVENT_SUBS_INVALID_ID)
        return

    await _reply_with_participants(message, event_id)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = resolve_message(update)
    if not message:
        return

    arg = context.args[0] if context.args else None
    if arg == "event_next":
        await event_next_command(update, context)
        return
    if arg == "event_mine":
        await event_mine_command(update, context)
        return
    if arg and arg.startswith("subs_"):
        try:
            event_id = int(arg.split("_")[1])
        except (IndexError, ValueError):
            await message.reply_text(START_INVALID_ID)
            return
        await _reply_with_participants(message, event_id)
        return

    await message.reply_text(START_WELCOME)
