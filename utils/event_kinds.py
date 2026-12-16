"""Kinds of event rows: play events (the default) and reminders.

A reminder (`kind='reminder'`, created with /reminder_process) is an announcement for everyone, such as a party or an
opening: free text, no Telegram bookings, optionally lasting several days (`end_date` / `normalized_end_date`).
Pure helpers, usable from core, bot and utils.
"""
from datetime import datetime, timedelta

from utils.date_utils import event_date_tuple, first_time_in, parse_date_tuple_from_str

EVENT_KIND = 'event'
REMINDER_KIND = 'reminder'


def is_reminder(event):
    return bool(event) and event.get('kind') == REMINDER_KIND


def reminder_signups_open(event):
    """True when people can answer 🙋 Ci sarò / 🤔 Forse on the reminder (an admin opened its sign-ups)."""
    return is_reminder(event) and bool(event.get('reminder_signups'))


def end_date_tuple(event):
    """(year, month, day) of a multi-day reminder's last day, or None when it has no end date."""
    if not is_reminder(event):
        return None
    return parse_date_tuple_from_str(event.get('normalized_end_date')) or parse_date_tuple_from_str(event.get('end_date'))


def event_last_day(event):
    """The last day the event runs on: the end day of a multi-day reminder, else the event's day (None if undated)."""
    start = event_date_tuple(event)
    end = end_date_tuple(event)
    if start and end and end > start:
        return end
    return start


def is_multi_day(event):
    start, end = event_date_tuple(event), end_date_tuple(event)
    return bool(start and end and end > start)


def runs_on(event, day):
    """True when `day` ((year, month, day)) falls between the event's first and last day."""
    start = event_date_tuple(event)
    return bool(start) and start <= day <= event_last_day(event)


def event_end_datetime(event, start, default_hours):
    """Naive local end of an event that starts at `start`: for a multi-day reminder its last day, at the end time
    written in `end_date` or else the start's time + `default_hours`; otherwise `start` + `default_hours`."""
    if not is_multi_day(event):
        return start + timedelta(hours=default_hours)
    end_day = datetime(*event_last_day(event))
    end_time = first_time_in(event.get('end_date'))
    if end_time:
        return end_day.replace(hour=end_time[0], minute=end_time[1])
    return end_day.replace(hour=start.hour, minute=start.minute) + timedelta(hours=default_hours)
