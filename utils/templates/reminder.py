"""Texts of reminders (utils.event_kinds): free-text announcements with no Telegram bookings, possibly multi-day."""
import html

from utils.event_kinds import is_multi_day, reminder_signups_open
from utils.rich_text import sanitize_rich_text


REMINDER_ICON = "📌"
REMINDER_LABEL = "Promemoria"


def format_reminder_dates(event, capitalize=False):
    """Raw (unescaped) dates of a reminder: its date, or "dal <start> al <end>" when it lasts several days."""
    start = event.get('date') or event.get('normalized_date') or 'N/A'
    if not is_multi_day(event):
        return start
    end = event.get('end_date') or event.get('normalized_end_date')
    return f"{'Dal' if capitalize else 'dal'} {start} al {end}"


def format_interest_counts(event):
    """'🙋 Interessati: N · 🤔 Forse: M' (N = Telegram "Ci sarò" + Eventbrite RSVPs)."""
    coming = int(event.get('booked_seats') or 0)
    maybe = int(event.get('maybe_count') or 0)
    return f"🙋 Interessati: {coming} · 🤔 Forse: {maybe}"


def format_reminder_post(event):
    """Channel post and admin card of a reminder: 📌 header, dates, the sign-up counts when open, then the free text as
    written (with its links)."""
    title = html.escape(event.get('title') or REMINDER_LABEL)
    header = f"{REMINDER_LABEL}: {title}"
    if event.get('status') == 'cancelled':
        header = f"❌ [ANNULLATO] {header}"
    text = f"{REMINDER_ICON} <b>{header}</b>\n🗓️ {html.escape(format_reminder_dates(event, capitalize=True))}\n"
    if reminder_signups_open(event):
        text += f"{format_interest_counts(event)}\n"
    body = sanitize_rich_text(event.get('description')).strip()
    return f"{text}\n{body}" if body else text


def format_reminder_discussion_message(event):
    """Reply under the channel post in the discussion group (no booking buttons; the Eventbrite link when live)."""
    text = f"{REMINDER_ICON} {REMINDER_LABEL}: <b>{html.escape(event.get('title') or '')}</b>"
    if event.get('eventbrite_url') and event.get('eventbrite_status') == 'live':
        text += f'\n🎟️ Iscriviti su Eventbrite: <a href="{html.escape(event["eventbrite_url"], quote=True)}">link</a>'
    return text


def reminder_story_title(event):
    return f"{REMINDER_ICON} {REMINDER_LABEL}: {event.get('title') or ''}".strip()


REMINDER_STORY_DATE_LABEL = "🗓️ Quando:"


# Open-seats list (discussion group): reminders get their own section after the events
OPEN_SEATS_REMINDERS_HEADER = f"{REMINDER_ICON} <b>{REMINDER_LABEL}</b>"


def format_open_seats_reminder_entry(title_link, event):
    """`title_link` is already HTML (format_event_title_link); the number coming when the sign-ups are open."""
    entry = f"• <i>{title_link}</i> — <i>{html.escape(format_reminder_dates(event))}</i>"
    if reminder_signups_open(event):
        entry += f" — 🙋 {int(event.get('booked_seats') or 0)} interessati"
    return entry


def format_interest_subscribers_link(event, bot_username=None):
    """/event_next: the participants link of a reminder with open sign-ups, '🙋 Interessati (N)'."""
    label = f"🙋 Interessati ({int(event.get('booked_seats') or 0)})"
    if bot_username:
        return f'<a href="https://t.me/{bot_username.lstrip("@")}?start=subs_{event["id"]}">{label}</a>'
    return label


def format_event_next_reminder_entry(event_id, escaped_title, status_suffix, event, links):
    """/event_next entry of a reminder: italic, with its dates and links, no subscribers link."""
    links_line = f"  🔗 {' | '.join(links)}\n" if links else ""
    return (
        f"• {REMINDER_ICON} <i><b>{escaped_title}</b></i> (ID {event_id}){status_suffix}\n"
        f"  🗓️ <i>{html.escape(format_reminder_dates(event, capitalize=True))}</i>\n"
        f"{links_line}"
    )


def format_recap_reminder_line(event):
    """Recap caption line of a reminder (on its first day): italic title, no system or seats (the number coming when
    its sign-ups are open)."""
    title = html.escape(event.get('title') or REMINDER_LABEL)
    if event.get('status') == 'cancelled':
        return f"- ❌ <i>{REMINDER_LABEL}: {title}</i> [ANNULLATO]\n\n"
    coming = f" (🙋 {int(event.get('booked_seats') or 0)} interessati)" if reminder_signups_open(event) else ""
    return f"- {REMINDER_ICON} <i>{REMINDER_LABEL}: {title}</i>{coming}\n\n"


def format_recap_story_reminder_line(event):
    """Plain line of a reminder in the recap Instagram story (no seats)."""
    title = event.get('title') or REMINDER_LABEL
    if event.get('status') == 'cancelled':
        return f"❌ {REMINDER_LABEL}: {title} [ANNULLATO]"
    return f"{REMINDER_ICON} {REMINDER_LABEL}: {title}"


def format_recap_reminder_link(title_link):
    return f"- {REMINDER_ICON} <i>{title_link}</i>\n"


REMINDER_PROCESS_USAGE = (
    "📌 <b>Uso:</b> rispondi a un messaggio (testo, foto o album) con\n"
    "<code>/reminder_process [adesioni] [gg-mm-aaaa [hh:mm]] [gg-mm-aaaa [hh:mm]]</code>\n"
    "oppure scrivi il testo dopo il comando.\n"
    "Le date sono facoltative: la prima è l'inizio, la seconda la fine per i promemoria di più giorni. "
    "Senza date le cerca Gemini nel testo. Con <code>adesioni</code> il post ha subito i pulsanti 🙋 Ci sarò / 🤔 Forse."
)


REMINDER_NO_DATE = (
    "❌ Non ho trovato la data del promemoria nel testo. Indicala nel comando: "
    "<code>/reminder_process gg-mm-aaaa [hh:mm]</code>"
)


REMINDER_INVALID_DATE = "❌ Data non valida. Usa gg-mm-aaaa [hh:mm] (es. 25-12-2026 20:45)."


REMINDER_PARSE_FAILED = "❌ Non sono riuscito a leggere il promemoria. Riprova o indica titolo e data nel testo."


REMINDER_CREATED = "📌 Promemoria creato: trovi la scheda qui sotto per pubblicarlo."


# /reminder_edit_end_date
EDIT_END_DATE_NOT_REMINDER = "❌ La data di fine si imposta solo sui promemoria (/reminder_process)."


EDIT_END_DATE_INVALID = (
    "❌ Data di fine non valida. Usa gg-mm-aaaa [hh:mm], oppure null per togliere la fine (promemoria di un giorno)."
)


EDIT_END_DATE_BEFORE_START = "❌ La data di fine deve essere dopo il giorno di inizio."


# Sign-ups (🙋 Ci sarò / 🤔 Forse) on a reminder whose sign-ups are open
SIGNUPS_KEYWORD = "adesioni"


POPUP_INTEREST_JOINED = "🙋 Ti ho segnato tra chi ci sarà! Se cambi idea premi ➖ Non vengo più."


POPUP_INTEREST_MAYBE = "🤔 Ti ho segnato come «forse». Se decidi, premi 🙋 Ci sarò o ➖ Non vengo più."


POPUP_INTEREST_ALREADY_JOINED = "Sei già tra chi ci sarà."


POPUP_INTEREST_ALREADY_MAYBE = "Sei già tra i «forse»."


POPUP_INTEREST_CLOSED = "Le adesioni a questo promemoria sono chiuse."


POPUP_INTEREST_LEFT = "Non sei più tra gli interessati."


POPUP_INTEREST_NOTHING = "Non risultavi tra gli interessati."


def format_interest_left_from_dm(event_link):
    """Appended to a DM after ➖ Non vengo più."""
    return f"✅ Non sei più tra gli interessati a: {event_link}"


def format_maybe_lines(maybes, display):
    """'🤔 Forse (n):' block of a participants list, or '' when nobody answered "forse". `display(entry)` is HTML."""
    if not maybes:
        return ""
    lines = [f"\n<b>🤔 Forse ({len(maybes)}):</b>"]
    lines += [f"{i}. {display(entry)}" for i, entry in enumerate(maybes, 1)]
    return "\n".join(lines) + "\n"


def format_reminder_day_dm(event_link, dates):
    """Day-of DM to someone who answered 🙋 Ci sarò."""
    return (f"⏰ Promemoria: oggi c'è {event_link} e hai detto che ci sarai!\n🗓️ {html.escape(dates or '')}\n\n"
            "Se non puoi più venire, premi qui sotto.")


def format_reminder_moved_dm(event_link, old_date, new_date, maybe=False):
    """DM when a reminder someone answered moves to another date."""
    answer = "hai risposto «forse»" if maybe else "hai detto che ci sarai"
    return (f"📅 {event_link} è stato <b>spostato</b> ({answer}).\n"
            f"🗓️ Nuova data: <b>{html.escape(new_date or '')}</b> (era: {html.escape(old_date or '')})")


def format_reminder_reactivated_dm(event_link, dates, maybe=False):
    answer = "la tua risposta «forse» è ancora valida" if maybe else "risulti ancora tra chi ci sarà"
    return f"✅ {event_link} è stato <b>RIATTIVATO</b>!\n🗓️ {html.escape(dates or '')}\n🙋 {answer.capitalize()}."


# /reminder_edit_interest
EDIT_INTEREST_NOT_REMINDER = "❌ Le adesioni (🙋 Ci sarò / 🤔 Forse) si aprono solo sui promemoria (/reminder_process)."


EDIT_INTEREST_INVALID = "❌ Valore non valido. Usa <code>aperte</code> o <code>chiuse</code> (senza valore inverte)."
