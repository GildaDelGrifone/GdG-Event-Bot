"""Gemini extraction for reminders (utils.event_kinds): only a title and the dates, the text stays as written."""
import json
import logging
from datetime import date

from core.ai_parser import GeminiQuotaError, generate_text, strip_json_fence
from utils.date_utils import format_standard_event_date, parse_date_tuple_from_str, parse_user_date
from utils.event_kinds import REMINDER_KIND
from utils.rich_text import sanitize_rich_text, to_plain
from utils.templates.public import OPEN_SEATS_UNLIMITED
from utils.templates.reminder import REMINDER_LABEL

logger = logging.getLogger(__name__)


def _reminder_prompt(message_text, today):
    return f"""
    You read announcements of a tabletop games association in Turin, Italy (Gilda del Grifone).
    The message below is a REMINDER for everyone (a party, an opening, a convention...), not a game table.
    Today is {today:%d-%m-%Y}: a date without a year is the next such date from today.

    Return ONLY this JSON, no other text:
    {{
      "title": "short plain title in Italian, without emoji, without the word 'Promemoria' and without the date",
      "start_date": "DD-MM-YYYY of the first day, or null if the message has no date",
      "start_time": "HH:MM if a start time is written, else null",
      "end_date": "DD-MM-YYYY of the last day ONLY if it lasts several days (e.g. 'dal 12 al 14 dicembre'), else null",
      "end_time": "HH:MM if an end time on the last day is written, else null"
    }}

    The message is HTML-escaped text whose only tags are <a href> links: never put tags in the JSON values.

    Message:
    {message_text}
    """


def parse_reminder_message(text, today=None):
    """{title, start_date, start_time, end_date, end_time} from Gemini, or None when the answer cannot be read.

    Raises GeminiQuotaError when the credits are depleted."""
    try:
        data = json.loads(strip_json_fence(generate_text(_reminder_prompt(text, today or date.today()))))
    except GeminiQuotaError:
        raise
    except Exception as e:
        logger.error(f"Reminder parser: could not read Gemini's answer: {e}")
        return None
    if not isinstance(data, dict):
        return None
    return {key: (to_plain(str(value)).strip() if value not in (None, "", "null") else None)
            for key, value in data.items()}


def _date_from(day, time_of_day):
    """(display, normalized) for Gemini's DD-MM-YYYY + HH:MM, or None."""
    if not day:
        return None
    parsed = parse_user_date(f"{day} {time_of_day}" if time_of_day else day)
    if not parsed and time_of_day:
        parsed = parse_user_date(day)
    return format_standard_event_date(*parsed) if parsed else None


def _date_from_argument(value):
    parsed = parse_user_date(value) if value else None
    return format_standard_event_date(*parsed) if parsed else None


def build_reminder_data(text, parsed=None, override_start=None, override_end=None):
    """The event row of a reminder, or None without a start date.

    `parsed` is parse_reminder_message's answer; `override_start` / `override_end` are dates typed in the command
    ("DD-MM-YYYY [HH:MM]", "oggi") and win over Gemini's. An end that is not after the start is dropped."""
    parsed = parsed or {}
    start = _date_from_argument(override_start) or _date_from(parsed.get('start_date'), parsed.get('start_time'))
    if not start:
        return None
    if override_end:
        end = _date_from_argument(override_end)
    elif override_start:
        end = None  # the admin typed the dates: Gemini's end could belong to another start
    else:
        end = _date_from(parsed.get('end_date'), parsed.get('end_time'))
    if end and parse_date_tuple_from_str(end[1]) <= parse_date_tuple_from_str(start[1]):
        end = None

    title = (parsed.get('title') or '').strip() or _first_line(text)
    return {
        'kind': REMINDER_KIND,
        'title': title,
        'date': start[0],
        'normalized_date': start[1],
        'end_date': end[0] if end else None,
        'normalized_end_date': end[1] if end else None,
        'system': '',
        'host': '',
        'seats': OPEN_SEATS_UNLIMITED,  # the unlimited-seats string of every event
        'booked_seats': 0,
        'max_seats': None,
        'is_roleplay': False,
        'extra_info': '',
        'description': sanitize_rich_text(text).strip(),
    }


def _first_line(text):
    for line in to_plain(text).splitlines():
        if line.strip():
            return line.strip()[:80]
    return REMINDER_LABEL
