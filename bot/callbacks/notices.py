import logging

from utils.event_kinds import is_reminder
from utils.templates.booking import (
    NOTICE_CANCELLED, NOTICE_REACTIVATED, format_cancellation_dm, format_reactivation_dm, format_status_notice,
)
from utils.templates.common import format_event_title_link
from utils.templates.reminder import format_reminder_dates, format_reminder_reactivated_dm
from bot.keyboards import get_reminder_keyboard
from bot.service.notices import dm_event_subscribers, event_recipients, format_subscribers_tags, send_discussion_notice

logger = logging.getLogger(__name__)


async def _send_status_notice(context, event, icon, status_word, subscribers_label):
    # A reminder's 🤔 Forse answers are tagged too (bot.service.notices.event_recipients)
    tags_str = format_subscribers_tags(event_recipients(event))
    text = format_status_notice(icon, status_word, format_event_title_link(event), subscribers_label, tags_str)
    await send_discussion_notice(context, event, text, label=f"{status_word.lower()} notice")


async def _dm_subscribers(context, event, text_for, keyboard, label):
    """DMs the subscribers about the status change; a failure is only logged."""
    try:
        sent, skipped = await dm_event_subscribers(context.bot, event, text_for, keyboard=keyboard, label=label)
        logger.info(f"{label} of event #{event['id']}: {sent} subscribers DMed, {skipped} not reachable.")
    except Exception as e:
        logger.error(f"{label} DMs failed for event #{event['id']}: {e}")


async def send_cancellation_notice(context, event):
    await _send_status_notice(context, event, *NOTICE_CANCELLED)
    event_link = format_event_title_link(event)
    await _dm_subscribers(context, event, lambda res: format_cancellation_dm(event_link, event.get('date')),
                          keyboard=None, label="Cancellation")


async def send_reactivation_notice(context, event):
    await _send_status_notice(context, event, *NOTICE_REACTIVATED)
    event_link = format_event_title_link(event)

    def text_for(res):
        if is_reminder(event):
            return format_reminder_reactivated_dm(event_link, format_reminder_dates(event, capitalize=True),
                                                  maybe=bool(res.get('maybe')))
        return format_reactivation_dm(event_link, event.get('date'), int(res['seats_booked']))

    await _dm_subscribers(context, event, text_for, keyboard=get_reminder_keyboard(event), label="Reactivation")
