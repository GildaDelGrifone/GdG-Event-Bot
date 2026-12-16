"""/event_edit_* command replies."""
import html

from utils.rich_text import sanitize_rich_text, truncate_html

EDIT_EVENTBRITE_SEATS_BLOCKED = ("❌ Impossibile: {seats} posti risultano prenotati su Eventbrite e non possono essere rimossi da qui. "
                                 "Gestiscili dalla dashboard Eventbrite.")


EDIT_IMAGE_MISSING = "Devi allegare un'immagine (o un album) a questo comando, oppure rispondere a un'immagine con il comando."


EDIT_IMAGE_SAVE_ERROR = "Errore durante il salvataggio dell'immagine."


EDIT_DATE_INVALID = (
    "❌ Formato data non valido.\n"
    "Usa il formato DD-MM-YYYY o DD-MM-YYYY HH:MM (es. 05-09-2026 oppure 05-09-2026 21:00) (i / funzionano anche)."
)


EDIT_SEATS_INVALID = "Formato non valido. Usa 'X/Y' (es. '2/2'), un numero intero (es. '4'), o 'null'."


EDIT_BOOKED_INVALID = "Il valore per i posti prenotati deve essere un numero intero."


EDIT_EXTRA_ADD_USAGE = "Devi specificare il testo da aggiungere. (es. <code>/event_edit_extra_add Note aggiuntive</code>)"


EDIT_TYPE_INVALID = (
    "❌ Tipo non valido.\n"
    "Usa <code>/event_edit_type rpg</code> (o gdr) per gioco di ruolo (Master),\n"
    "oppure <code>/event_edit_type boardgame</code> (o tavolo) per altri giochi (Host)."
)


# Plain text, at most 200 characters: the ✏️ Modifica toggle shows it as a popup
EDIT_BOOKING_EVENTBRITE_LINKED = ("❌ L'evento è su Eventbrite, dove chiunque può prenotare. Annullalo prima lì con "
                                  "🚫 Annulla su Eventbrite, poi attiva le iscrizioni solo tramite admin.")

EDIT_BOOKING_INVALID = (
    "❌ Valore non valido.\n"
    "Usa <code>/event_edit_booking admin</code> (o si) perché solo gli admin possano iscrivere le persone,\n"
    "<code>/event_edit_booking libere</code> (o no) per riattivare ➕ Prenota, oppure nessun valore per invertire."
)


def format_edit_usage(command):
    """No event card replied to and no id given."""
    if command == "/event_edit_image":
        return ("Rispondi alla scheda dell'evento allegando la nuova foto, "
                "oppure usa /event_edit_image <id> con la foto allegata (o in risposta alla foto).")
    return f"Rispondi alla scheda dell'evento che vuoi modificare, oppure usa: {command} <id> <valore>"


EDIT_EVENT_ID_UNKNOWN = ("Impossibile determinare l'ID dell'evento da questo messaggio. "
                         "Assicurati di rispondere al messaggio con i pulsanti (Publish, Discard, Cancel).")


EDIT_EVENT_NOT_FOUND = "Evento non trovato nel database (potrebbe essere stato eliminato o scartato)."


EDIT_DB_ERROR = "Errore durante l'aggiornamento del database."


EDIT_EVENT_MISSING_AFTER_UPDATE = "Evento non trovato nel DB dopo l'aggiornamento."


def format_edit_eventbrite_seats_blocked(seats):
    return EDIT_EVENTBRITE_SEATS_BLOCKED.format(seats=seats)


def format_caption_overflow_warning(length, limit):
    return (
        f"⚠️ <b>Attenzione:</b> il testo dell'evento supera la dimensione massima per la didascalia "
        f"({length}/{limit} caratteri)!\n"
        f"Se l'evento ha un'immagine, la pubblicazione o l'aggiornamento della didascalia fallirà."
    )


def format_edit_done(field):
    return f"✅ Campo '{field}' aggiornato con successo!"


# ✏️ Modifica menu of the admin card: (key in callback_data, button label, /event_edit_* command, hint for the prompt)
EDIT_MENU_FIELDS = (
    ("title", "Titolo", "/event_edit_title", ""),
    ("date", "Data", "/event_edit_date", "Formato DD-MM-YYYY o DD-MM-YYYY HH:MM."),
    ("system", "Sistema", "/event_edit_system", ""),
    ("seats", "Posti", "/event_edit_seats", "X/Y (liberi/totali), un numero (totale), oppure illimitati."),
    ("host", "Host", "/event_edit_host", ""),
    ("extra", "Extra", "/event_edit_extra", "Scrivi nessuno per svuotarlo."),
    ("desc", "Descrizione", "/event_edit_description", ""),
)

# ✏️ Modifica on a reminder (utils.event_kinds): no system, seats, host or extra info
REMINDER_EDIT_MENU_FIELDS = (
    ("title", "Titolo", "/event_edit_title", ""),
    ("date", "Inizio", "/event_edit_date", "Formato DD-MM-YYYY o DD-MM-YYYY HH:MM."),
    ("end", "Fine", "/reminder_edit_end_date",
     "Ultimo giorno, formato DD-MM-YYYY o DD-MM-YYYY HH:MM; null per un promemoria di un giorno."),
    ("desc", "Testo", "/event_edit_description", ""),
)

EDIT_PROMPT_MARKER = "✏️ Modifica evento #"


def format_edit_prompt(event_id, label, current_value, hint="", rich=False):
    """The ✏️ Modifica prompt, sent with parse_mode="HTML"; `rich` fields (details, description) show their links."""
    if current_value in (None, ""):
        current = "(vuoto)"
    elif rich:
        current = truncate_html(sanitize_rich_text(str(current_value)).strip(), 600, ellipsis="…")
    else:
        current = str(current_value).strip()
        current = html.escape(current[:600] + "…" if len(current) > 600 else current, quote=False)
    text = (f"{EDIT_PROMPT_MARKER}{event_id} — {html.escape(label, quote=False)}\n\nValore attuale:\n{current}\n\n"
            "Rispondi a questo messaggio con il nuovo valore.")
    if rich:
        text += "\nI link nascosti nel testo vengono mantenuti."
    return (text + (f"\n{html.escape(hint, quote=False)}" if hint else "")
            + "\nPer l'immagine usa /event_edit_image rispondendo alla scheda.")


EDIT_PROMPT_EXPIRED = "Questa richiesta di modifica non è più valida: riapri ✏️ Modifica sulla scheda dell'evento."
