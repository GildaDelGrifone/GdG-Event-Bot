"""Booking/unbooking notices, same-day conflict warnings, admin seat actions and status notices."""
import html


POPUP_TABLE_FULL = "I posti per questo tavolo sono esauriti!"


# [🔒 Iscrizioni tramite admin]: the event needs a booking fee and the admins add the people. Who to contact is
# always written in the event's extra info, shown on the post as 🏷️ Dettagli.
POPUP_ADMIN_ONLY_BOOKING = ("🔒 Le iscrizioni a questo evento sono gestite dagli admin: nei 🏷️ Dettagli del post "
                            "trovi la quota e chi contattare per prenotare o liberare un posto.")


def format_waitlist_joined_popup(position):
    return (f"Sei in lista d'attesa (posizione {position}). Se si libera un posto ti prenoto automaticamente "
            "e ti avviso. Per uscire dalla lista premi ➖ Annulla.")


def format_waitlist_already_popup(position):
    return f"Sei già in lista d'attesa (posizione {position}). Per uscire dalla lista premi ➖ Annulla."


POPUP_WAITLIST_LEFT = "Sei uscito dalla lista d'attesa."


def format_waitlist_promoted_notice(user_tag, event_link):
    return f"🎉 Si è liberato un posto: {user_tag} lo prende dalla lista d'attesa per: {event_link}"


def format_waitlist_promoted_dm(event_link):
    return (f"🎉 Si è liberato un posto e ti ho prenotato dalla lista d'attesa per: {event_link}\n\n"
            "Se non puoi più venire, libera il posto con ➖ Annulla sotto il post dell'evento.")


def format_status_notice(icon, status_word, event_link, subscribers_label=None, tags=None):
    text = f"{icon} <b>ATTENZIONE:</b> L'evento {event_link} è stato <b>{status_word}</b>!"
    if tags:
        text += f"\n\n{subscribers_label}: {tags}"
    return text


CONFLICT_WARNING_FOOTER = (
    "\n\n<i>La tua prenotazione è stata registrata regolarmente. "
    "Se necessario, ricordati di liberare il posto dall'evento a cui non parteciperai!</i>"
)


# Same warning when an admin moves an event to a day where a subscriber already holds seats elsewhere
CONFLICT_WARNING_MOVED_FOOTER = (
    "\n\n<i>L'evento è stato spostato in un giorno in cui risulti già iscritto ad altro: "
    "ricordati di liberare il posto dall'evento a cui non parteciperai!</i>"
)


def format_conflict_warning(user_tag, count, items, footer=CONFLICT_WARNING_FOOTER):
    if count == 1:
        header = f"⚠️ <b>Attenzione {user_tag}:</b> risulti già iscritto a un altro evento per la stessa data:\n"
    else:
        header = f"⚠️ <b>Attenzione {user_tag}:</b> risulti già iscritto ad altri {count} eventi per la stessa data:\n"
    return header + "\n".join(items) + footer


def format_conflict_item(event_link, system=None):
    system_str = f" (<i>{html.escape(system)}</i>)" if system else ""
    return f"• {event_link}{system_str}"


def format_booking_notice(user_mention, event_link):
    return f"✅ {user_mention} ha prenotato 1 posto per: {event_link}"


def format_unbooking_notice(user_mention, event_link):
    return f"❌ {user_mention} ha liberato 1 posto per: {event_link}"


def format_admin_action_notice(admin_suffix, icon, verb, user_tag, event_link):
    return (
        f"🛠️ <b>Operazione effettuata da un admin degli eventi{admin_suffix}:</b>\n"
        f"{icon} {verb} per {user_tag} per: {event_link}"
    )


def format_seats_added_verb(seats):
    return "Aggiunto 1 posto" if seats == 1 else f"Aggiunti {seats} posti"


def format_seats_removed_verb(seats):
    return "Rimosso 1 posto" if seats == 1 else f"Rimossi {seats} posti"


SEATS_ADDED_ICON = "✅"


SEATS_REMOVED_ICON = "❌"


NOTICE_CANCELLED = ("⚠️", "ANNULLATO", "Iscritti avvisati")


NOTICE_REACTIVATED = ("✅", "RIATTIVATO", "Iscritti prenotati")


def _seats_phrase(seats):
    return "1 posto" if seats == 1 else f"{seats} posti"


RELEASE_SEAT_HINT = "Se non puoi più venire, libera il posto qui sotto: lo lasci a chi è in lista d'attesa."


def format_date_change_notice(event_link, old_date, new_date, tags=None):
    """Discussion-group notice for /event_edit_date on an approved event, tagging its subscribers."""
    text = (f"📅 <b>ATTENZIONE:</b> L'evento {event_link} è stato <b>SPOSTATO</b>!\n"
            f"🗓️ Nuova data: <b>{html.escape(new_date or '')}</b> (era: {html.escape(old_date or '')})")
    if tags:
        text += f"\n\nIscritti avvisati: {tags}"
    return text


def format_date_change_dm(event_link, old_date, new_date, seats, can_release=True):
    text = (f"📅 L'evento {event_link} a cui sei iscritto è stato <b>spostato</b>.\n"
            f"🗓️ Nuova data: <b>{html.escape(new_date or '')}</b> (era: {html.escape(old_date or '')})\n"
            f"🪑 Hai prenotato {_seats_phrase(seats)}.")
    if can_release:
        text += f"\n\n{RELEASE_SEAT_HINT}"
    return text


def format_cancellation_dm(event_link, date_str):
    return (f"⚠️ L'evento {event_link} a cui eri iscritto è stato <b>ANNULLATO</b>.\n"
            f"🗓️ {html.escape(date_str or '')}")


def format_reactivation_dm(event_link, date_str, seats):
    return (f"✅ L'evento {event_link} a cui eri iscritto è stato <b>RIATTIVATO</b>!\n"
            f"🗓️ {html.escape(date_str or '')}\n🪑 La tua prenotazione è ancora valida: {_seats_phrase(seats)}.")


def format_event_reminder(event_link, date_str, seats):
    return (f"⏰ Promemoria: oggi c'è {event_link}\n🗓️ {html.escape(date_str or '')}\n"
            f"🪑 Hai prenotato {_seats_phrase(seats)}.\n\n{RELEASE_SEAT_HINT}")


def format_seat_released_from_dm(event_link):
    return f"✅ Posto liberato per: {event_link}"


POPUP_NO_SEAT_TO_RELEASE = "Non hai posti prenotati da liberare per questo evento."
