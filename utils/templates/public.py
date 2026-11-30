"""/event_process, /event_next, /event_subs and /start texts, and the daily open-seats reminder."""
import html

PROCESS_NO_TEXT_IN_REPLY = "Nessun testo trovato nel messaggio o nel comando. Includi il testo o invia una didascalia."


PROCESS_NO_TEXT = "Rispondi a un messaggio o fornisci il testo."


PROCESSED_REPLY = "Processato il messaggio risposto."


PROCESSED_TEXT = "Processato il testo inviato."


EVENT_NEXT_INVALID_DATE = "❌ Data non valida. Usa /event_next [gg-mm-aaaa | oggi | lunedì | mercoledì | venerdì | sabato | domenica]"


EVENT_NEXT_DATE_PAST = "ℹ️ Quella data è già passata."


EVENT_NEXT_NONE = "Nessun evento in programma per oggi o per i prossimi giorni."


EVENT_NEXT_PENDING_SUFFIX = " <i>[In attesa di approvazione]</i>"


EVENT_NEXT_CANCELLED_SUFFIX = " ❌ <i>[ANNULLATO]</i>"


EVENT_NEXT_TITLE_DEFAULT = "Eventi di oggi e prossimi in programma"


EVENT_NEXT_HINT = "<i>Per visualizzare i partecipanti usa /event_subs &lt;id&gt; oppure clicca su 👥 Iscritti.</i>"


EVENT_MINE_NONE = (
    "Non risulti prenotato a nessun evento di oggi o dei prossimi giorni.\n"
    "Le prenotazioni fatte su Eventbrite non sono collegate al tuo account Telegram e non compaiono qui."
)


EVENT_MINE_TITLE = "Le tue prenotazioni"


EVENT_MINE_HINT = "<i>Per liberare un posto usa il pulsante ➖ Annulla sul post dell'evento (o, in chat privata, i pulsanti qui sotto). Le prenotazioni su Eventbrite non sono incluse.</i>"


EVENT_SUBS_USAGE = "❌ Specifica l'ID dell'evento (es. /event_subs 123 o /subs 123)."


EVENT_SUBS_INVALID_ID = "❌ ID evento non valido. Deve essere un numero intero."


EVENT_REMOVED = "❌ Evento non trovato o già rimosso."


START_INVALID_ID = "❌ ID evento non valido."


START_WELCOME = (
    "👋 Ciao! Sono il bot per la gestione degli eventi della Gilda del Grifone.\n\n"
    "Puoi visualizzare le proposte e gestire le prenotazioni direttamente dai pulsanti interattivi sul canale e nel gruppo di discussione!\n\n"
    "Inoltre puoi visualizzare facilmente gli eventi in programma e i partecipanti con i seguenti comandi:\n"
    "/event_next [data] - Visualizza gli eventi in programma, o solo quelli di un giorno (gg-mm-aaaa, oggi, lunedì, mercoledì, venerdì, sabato, domenica)\n"
    "/event_subs <id> - Visualizza i partecipanti a un evento specifico\n"
    "/event_mine - Visualizza gli eventi a cui sei prenotato\n"
)


def format_event_next_none_for_day(day_label):
    return f"Nessun evento in programma per {day_label}."


def format_event_next_prefix(day_label=""):
    title = f"Eventi di {day_label}" if day_label else EVENT_NEXT_TITLE_DEFAULT
    return f"📅 <b>{title}:</b>\n{EVENT_NEXT_HINT}\n\n"


def format_event_next_entry(event_id, escaped_title, status_suffix, escaped_date, links):
    return (
        f"• <b>{escaped_title}</b> (ID {event_id}){status_suffix}\n"
        f"  🗓️ Data: {escaped_date}\n"
        f"  🔗 {' | '.join(links)}\n"
    )


def format_event_mine_prefix():
    return f"🎟️ <b>{EVENT_MINE_TITLE}:</b>\n{EVENT_MINE_HINT}\n\n"


def format_event_mine_entry(event_id, escaped_title, escaped_date, my_seats, links):
    return (
        f"• <b>{escaped_title}</b> (ID {event_id})\n"
        f"  🗓️ Data: {escaped_date}\n"
        f"  🪑 Posti prenotati da te: {my_seats}\n"
        f"  🔗 {' | '.join(links)}\n"
    )


def format_event_next_subscribers_link(seats_str, bot_username=None, event_id=None):
    if bot_username:
        return f'<a href="https://t.me/{bot_username.lstrip("@")}?start=subs_{event_id}">👥 Iscritti</a> ({seats_str})'
    return f'👥 Iscritti ({seats_str})'


OPEN_SEATS_TITLE = "🎲 <b>Posti ancora disponibili</b>"


# Seats shown for an event with no seat limit (the same string as the channel post)
OPEN_SEATS_UNLIMITED = "no limit"
# After the seats of an event where only admins add people
OPEN_SEATS_ADMIN_ONLY = "🔒 su prenotazione"


def format_open_seats_count(event):
    """Free seats of an event as `free/max`, or OPEN_SEATS_UNLIMITED when it has no limit."""
    max_seats = event.get('max_seats')
    if max_seats is None:
        return OPEN_SEATS_UNLIMITED
    free = int(max_seats) - int(event.get('booked_seats') or 0)
    return f"{max(free, 0)}/{int(max_seats)}"


def format_open_seats_day_header(day_label):
    return f"📅 <b>{html.escape(day_label)}</b>"


def format_open_seats_entry(title_link, system, seats_text):
    """One event line; `title_link` is already HTML (format_event_title_link), `system` is raw text."""
    system = (system or "").strip()
    system_part = f" ({html.escape(system)})" if system else ""
    return f"• {title_link}{system_part} — {html.escape(seats_text)}"


OPEN_SEATS_NO_DISCUSSION_GROUP = "❌ DISCUSSION_GROUP_ID non è configurato: non so dove pubblicare l'elenco."


OPEN_SEATS_NOTHING_TO_SEND = "ℹ️ Nessun evento con posti liberi da domani in poi: niente da pubblicare."


OPEN_SEATS_SEND_FAILED = "⚠️ Pubblicazione dell'elenco nel gruppo di discussione non riuscita. Controlla i log."


def format_open_seats_posted(count):
    events = "1 evento" if count == 1 else f"{count} eventi"
    return f"✅ Elenco dei posti disponibili pubblicato nel gruppo di discussione ({events})."
