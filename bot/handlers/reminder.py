"""/reminder_process: turns an announcement into a reminder (utils.event_kinds) waiting for approval.

A reminder is not a game table: its text is kept as written, it has no Telegram bookings and it may last several days.
Gemini only reads the title and the dates (core.reminder_parser); dates typed after the command win.
"""
import asyncio
import logging
import re

from telegram import Update
from telegram.ext import ContextTypes

from core import config
from core.ai_parser import GeminiQuotaError
from core.db import insert_event, update_event_field
from core.reminder_parser import build_reminder_data, parse_reminder_message
from utils.date_utils import parse_user_date
from utils.image_utils import save_image_locally
from utils.rich_text import command_argument_html, sanitize_rich_text, to_plain
from utils.templates.event import format_public_event_message
from utils.templates.reminder import (
    REMINDER_CREATED, REMINDER_INVALID_DATE, REMINDER_NO_DATE, REMINDER_PARSE_FAILED, REMINDER_PROCESS_USAGE,
    SIGNUPS_KEYWORD,
)
from bot.common.auth import admin_only, describe_user
from bot.common.messages import resolve_message
from bot.common.previews import build_admin_warning_block, notify_quota_depleted, send_admin_preview
from bot.handlers.ingestion import resolve_process_input
from bot.keyboards import get_approval_keyboard

logger = logging.getLogger(__name__)

# One date typed after the command: DD-MM-YYYY (or DD/MM/YYYY) or "oggi", with an optional HH:MM
_DATE_TOKEN = re.compile(r'^\s*((?:\d{1,2}[-/]\d{1,2}[-/]\d{4}|oggi|today)(?:\s+\d{1,2}:\d{2})?)(?=\s|$)', re.IGNORECASE)
# "adesioni" among the leading words opens 🙋 Ci sarò / 🤔 Forse right away
_SIGNUPS_TOKEN = re.compile(rf'^\s*{SIGNUPS_KEYWORD}(?=\s|$)', re.IGNORECASE)


def split_dates(argument):
    """(dates, signups, rest): up to two leading dates of the command argument (start, end), whether the word
    `adesioni` came with them (before or after the dates) and the text after them."""
    dates, signups, rest = [], False, argument or ""
    while True:
        if not signups and (match := _SIGNUPS_TOKEN.match(rest)):
            signups = True
        elif len(dates) < 2 and (match := _DATE_TOKEN.match(rest)):
            dates.append(match.group(1))
        else:
            break
        rest = rest[match.end():]
    return dates, signups, rest.strip()


async def create_reminder(text, image_bytes, context, dates=(), signups=False):
    """Parses `text`, stores the reminder as pending and sends its approval card. Returns (event_id, error_text).

    `signups` opens 🙋 Ci sarò / 🤔 Forse (`reminder_signups`) from the start."""
    text = sanitize_rich_text(text)
    override_start = dates[0] if dates else None
    override_end = dates[1] if len(dates) > 1 else None

    # Gemini gives the title (and the dates when none were typed); with typed dates a failure only costs the title,
    # which then falls back to the first line of the text
    try:
        parsed = await asyncio.to_thread(parse_reminder_message, text)
    except GeminiQuotaError as e:
        await notify_quota_depleted(context.bot, config.ADMIN_CHAT_ID, e, "reminder extraction")
        if not override_start:
            return None, None  # the quota alert already told the admins
        parsed = None
    if parsed is None and not override_start:
        return None, REMINDER_PARSE_FAILED

    reminder = build_reminder_data(text, parsed, override_start, override_end)
    if not reminder:
        return None, REMINDER_NO_DATE
    reminder['reminder_signups'] = 1 if signups else 0

    image_path = None
    if image_bytes:
        image_path = await asyncio.to_thread(save_image_locally, image_bytes, config.DATA_DIR, reminder['normalized_date'])

    event_id = insert_event(reminder, image_path, text)
    if not event_id:
        logger.error("Failed to insert reminder into DB.")
        return None, REMINDER_PARSE_FAILED

    card_text = format_public_event_message(reminder)
    warning_block = build_admin_warning_block(reminder, card_text, has_image=bool(image_path), raw_text=to_plain(text))
    admin_msg = await send_admin_preview(context.bot, warning_block + card_text, image_path, get_approval_keyboard(event_id))
    if admin_msg:
        update_event_field(event_id, "admin_message_id", admin_msg.message_id)
    return event_id, None


@admin_only()
async def reminder_process_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/reminder_process [start [end]] [text]: in reply to a message (text, photo or album) or with the text inline."""
    message = resolve_message(update)
    if not message:
        return

    dates, signups, inline_text = split_dates(command_argument_html(message))
    if not all(parse_user_date(date) for date in dates):
        await message.reply_text(REMINDER_INVALID_DATE)
        return

    text, image_bytes, _target, _is_reply = await resolve_process_input(message, inline_text)
    if not text:
        await message.reply_text(REMINDER_PROCESS_USAGE, parse_mode="HTML")
        return

    logger.info(f"{describe_user(update.effective_user)} requested a reminder (/reminder_process), dates {dates or 'from text'}.")
    event_id, error = await create_reminder(text, image_bytes, context, dates, signups=signups)
    if error:
        await message.reply_text(error, parse_mode="HTML")
    elif event_id:
        logger.info(f"Reminder #{event_id} created as pending.")
        await message.reply_text(REMINDER_CREATED)
