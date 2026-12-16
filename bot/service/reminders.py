"""Day-of reminder DMs to the Telegram users booked to today's events (registered by main.post_init)."""
import logging
from datetime import datetime

from core.db import get_approved_events_for_date
from utils.templates.booking import format_event_reminder
from utils.templates.common import format_event_title_link
from utils.event_kinds import is_reminder
from utils.templates.reminder import format_reminder_day_dm, format_reminder_dates
from bot.keyboards import get_reminder_keyboard
from bot.service.notices import dm_event_subscribers

logger = logging.getLogger(__name__)

# Pause between two DMs, well under Telegram's ~30 messages/second
SEND_INTERVAL = 0.1


async def send_event_reminders(bot, today=None):
    """DMs each Telegram user booked to an approved event of today, once per event.

    Users who never opened a private chat with the bot cannot be reached (Forbidden): they are skipped.
    Returns the number of reminders delivered.
    """
    day = (today or datetime.now()).strftime("%d-%m-%Y")
    sent = skipped = 0
    for event in get_approved_events_for_date(day):
        event_link, date = format_event_title_link(event), event.get('date')
        if is_reminder(event):  # only who answered 🙋 Ci sarò, not the 🤔 Forse
            text_for = lambda res, link=event_link, ev=event: format_reminder_day_dm(link, format_reminder_dates(ev))
        else:
            text_for = lambda res, link=event_link, day=date: format_event_reminder(link, day, int(res['seats_booked']))
        event_sent, event_skipped = await dm_event_subscribers(
            bot, event, text_for, keyboard=get_reminder_keyboard(event), interval=SEND_INTERVAL, label="Reminder",
            include_maybes=False,
        )
        sent += event_sent
        skipped += event_skipped
    if sent or skipped:
        logger.info(f"Reminder: {sent} reminders sent for {day}, {skipped} users not reachable by DM.")
    return sent
