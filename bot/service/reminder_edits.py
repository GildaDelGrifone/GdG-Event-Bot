"""Editing reminders (utils.event_kinds): their end date, for reminders that last several days.

The editors follow bot.service.edits.FIELD_EDITORS: (update, event_id, current_event, value) -> DB success flag.
"""
from core.db import update_event_field
from utils.date_utils import format_standard_event_date, parse_date_tuple_from_str, parse_user_date
from utils.event_kinds import end_date_tuple, is_reminder
from utils.templates.reminder import (
    EDIT_END_DATE_BEFORE_START, EDIT_END_DATE_INVALID, EDIT_END_DATE_NOT_REMINDER, EDIT_INTEREST_INVALID,
    EDIT_INTEREST_NOT_REMINDER,
)
from bot.service.edit_errors import EditInputError

CLEAR_END_TOKENS = {"null", "nessuno", "nessuna", "none", "0", "elimina", "cancella", ""}
SIGNUPS_OPEN_TOKENS = {"aperte", "apri", "aperto", "on", "si", "sì", "yes", "true", "1"}
SIGNUPS_CLOSED_TOKENS = {"chiuse", "chiudi", "chiuso", "off", "no", "false", "0"}


def _clear_end(event_id):
    ok = update_event_field(event_id, "end_date", None)
    return update_event_field(event_id, "normalized_end_date", None) and ok


async def edit_end_date(update, event_id, current_event, value):
    """/reminder_edit_end_date: the last day of a reminder (`null` makes it a one-day reminder again)."""
    if not is_reminder(current_event):
        raise EditInputError(EDIT_END_DATE_NOT_REMINDER)
    if value.strip().lower() in CLEAR_END_TOKENS:
        return _clear_end(event_id)
    parsed = parse_user_date(value)
    if not parsed:
        raise EditInputError(EDIT_END_DATE_INVALID)
    end_display, end_norm = format_standard_event_date(*parsed)
    start = parse_date_tuple_from_str(current_event.get('normalized_date'))
    if start and parse_date_tuple_from_str(end_norm) <= start:
        raise EditInputError(EDIT_END_DATE_BEFORE_START)
    ok = update_event_field(event_id, "end_date", end_display)
    return update_event_field(event_id, "normalized_end_date", end_norm) and ok


def drop_end_not_after(event_id, current_event, new_start_norm):
    """After a start date change: a reminder whose end is no longer after the start becomes a one-day reminder."""
    end = end_date_tuple(current_event)
    start = parse_date_tuple_from_str(new_start_norm)
    if end and start and end <= start:
        _clear_end(event_id)


async def edit_reminder_signups(update, event_id, current_event, value):
    """/reminder_edit_interest and ✏️ 🙋 Adesioni: opens (`aperte`) or closes (`chiuse`) the 🙋 Ci sarò / 🤔 Forse buttons
    of a reminder; empty = toggle. Closing keeps the answers already given and only hides the buttons."""
    if not is_reminder(current_event):
        raise EditInputError(EDIT_INTEREST_NOT_REMINDER)
    clean = value.strip().lower()
    if clean in SIGNUPS_OPEN_TOKENS:
        new_val = 1
    elif clean in SIGNUPS_CLOSED_TOKENS:
        new_val = 0
    elif clean == "":
        new_val = 0 if current_event.get("reminder_signups") else 1
    else:
        raise EditInputError(EDIT_INTEREST_INVALID, parse_mode="HTML")
    return update_event_field(event_id, "reminder_signups", new_val)
