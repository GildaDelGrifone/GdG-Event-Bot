"""Daily recap texts (caption, links, /recap_generate, recap job)."""
import html

from core import config
from utils.event_kinds import is_reminder
from utils.templates.common import CAPTION_LIMIT, format_event_title_link
from utils.templates.reminder import format_recap_reminder_line, format_recap_reminder_link


def format_contacts(handles):
    """"@a", "@a o @b", "@a, @b o @c" (Italian list of the RECAP_CONTACTS handles)."""
    if len(handles) <= 1:
        return "".join(handles)
    return f"{', '.join(handles[:-1])} o {handles[-1]}"


def recap_generate_text(day_str, date_str, events):
    header = (
        f"Quali sono le proposte della Gilda del Grifone per stasera, {day_str} {date_str}? 🎲\n\n"
        f"Ecco i tavoli in programma! Trovi i link per prenotarti nei commenti qui sotto:\n\n"
    )
    
    body = ""
    tables = [ev for ev in events if not is_reminder(ev)]
    for ev in tables:
        sys_val = ev.get('system')
        sys_str = f" ({html.escape(sys_val)})" if sys_val else ""
        
        booked = int(ev.get('booked_seats', 0) or 0)
        max_s = ev.get('max_seats')
        
        if max_s is None:
            seats_display = f"Nessun limite (Prenotati: {booked})"
        else:
            max_s = int(max_s)
            avail = max_s - booked
            if avail <= 0:
                seats_display = f"0/{max_s} Completo"
            else:
                seats_display = f"{avail}/{max_s}"
            
        title = html.escape(ev.get('title') or 'Evento')
            
        if ev.get('status') == 'cancelled':
            if max_s is None:
                seats_display = "0 (Nessun limite)"
            else:
                seats_display = f"0/{max_s}"
            body += f"- ❌ <b>{title}</b>{sys_str} : {seats_display} [ANNULLATO]\n\n"
        else:
            body += f"- <b>{title}</b>{sys_str} : {seats_display}\n\n"
    # Reminders (a party, an opening...) after the tables, in italics and without seats
    body += "".join(format_recap_reminder_line(ev) for ev in events if is_reminder(ev))

    contacts = format_contacts(config.RECAP_CONTACTS)
    footer = (
        "Tutto pieno? Vieni lo stesso! Abbiamo oltre 400 giochi a disposizione. "
        f"Se invece vuoi proporre tu una serata, contatta {contacts}.\n\n"
        f"Ci vediamo alle {config.EVENT_START_TIME}! 🦅"
    )
    
    full_text = header + body + footer
    
    if len(full_text) > CAPTION_LIMIT:
        slim_header = (
            f"Proposte di stasera, {day_str} {date_str} 🎲\n"
            f"Trovi i link per prenotarti nei commenti qui sotto:\n\n"
        )
        slim_footer = (
            f"\nVuoi proporre una serata? Scrivi a {contacts}.\n"
            f"Ci vediamo alle {config.EVENT_START_TIME}! 🦅"
        )
        return slim_header + body + slim_footer
        
    return full_text


def recap_links_text(events):
    if not events:
        return ""
    active = [ev for ev in events if ev.get('status') != 'cancelled']
    text = "🔗 <b>Link agli eventi per prenotarsi:</b>\n\n"
    for ev in active:
        if is_reminder(ev):
            continue
        sys_val = ev.get('system')
        sys_str = f" ({html.escape(sys_val)})" if sys_val else ""
        text += f"- {format_event_title_link(ev)}{sys_str}\n"
    # Reminders after the tables, in italics
    text += "".join(format_recap_reminder_link(format_event_title_link(ev)) for ev in active if is_reminder(ev))
    return text


RECAP_INVALID_DATE = "❌ Formato data non valido.\nUsa il formato DD-MM-YYYY (es. /recap_generate 05-09-2026)."


def format_recap_done(date_str):
    return f"Recap generato per la data: {date_str or 'Oggi'}"


RECAP_ARTICLE_INVALID_DATE = "❌ Formato data non valido.\nUsa il formato DD-MM-YYYY (es. /recap_article_generate 05-09-2026)."


def format_recap_article_started(date_str):
    return f"⏳ Rigenerazione dell'articolo per la data: {date_str}"


RECAP_NO_EVENTS_TODAY = "Nessun evento in programma per oggi."


def format_recap_no_events_for_date(date_str):
    return f"Nessun evento in programma per la data {date_str}."
