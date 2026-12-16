"""Event field edits shared by /event_edit_* (bot.handlers.edit) and the ✏️ Modifica menu (bot.callbacks.edit_menu)."""
import logging
import os

from telegram import InputMediaPhoto

from core import config
from core.db import clear_waitlist, eventbrite_seat_count, get_event, update_event_field
from utils.date_utils import parse_user_date, format_standard_event_date
from utils.image_utils import move_image_locally
from utils.rich_text import sanitize_rich_text, to_plain, visible_length
from utils.templates.approval import APPROVED_SUFFIX, CANCELLED_SUFFIX, DISCARDED_SUFFIX
from utils.templates.edit import (
    EDIT_BOOKED_INVALID, EDIT_DATE_INVALID, EDIT_DB_ERROR, EDIT_EVENT_MISSING_AFTER_UPDATE,
    EDIT_BOOKING_EVENTBRITE_LINKED, EDIT_BOOKING_INVALID, EDIT_EVENT_NOT_FOUND, EDIT_EXTRA_ADD_USAGE, EDIT_SEATS_INVALID, EDIT_TYPE_INVALID,
    format_caption_overflow_warning, format_edit_done, format_edit_eventbrite_seats_blocked,
)
from utils.templates.event import format_public_event_message
from bot.common.auth import describe_user
from bot.common.media import send_photo_resilient
from bot.common.messages import CAPTION_LIMIT, is_not_modified_error, truncate_caption, with_html_fallback
from bot.common.parsing import UNLIMITED_SEATS_DISPLAY, parse_seats_input
from bot.common.previews import build_admin_warning_block
from bot.keyboards import admin_card_keyboard
from bot.service.edit_errors import EditInputError
from bot.service.reminder_edits import drop_end_not_after, edit_end_date, edit_reminder_signups
from bot.service.notices import send_date_change_notice
from bot.service.posts import update_event_messages
from bot.state import runtime_state

logger = logging.getLogger(__name__)

STATUS_SUFFIXES = {
    'approved': APPROVED_SUFFIX,
    'discarded': DISCARDED_SUFFIX,
    'cancelled': CANCELLED_SUFFIX,
}

EDIT_COMMAND_FIELDS = {
    "/event_edit_title": "title",
    "/event_edit_date": "date",
    "/event_edit_system": "system",
    "/event_edit_seats": "seats",
    "/event_edit_booked": "booked_seats",
    "/event_edit_host": "host",
    "/event_edit_extra": "extra_info",
    "/event_edit_extra_add": "extra_info",
    "/event_edit_description": "description",
    "/event_edit_image": "image_path",
    "/event_edit_type": "is_roleplay",
    "/event_edit_booking": "admin_only_booking",
    "/reminder_edit_end_date": "end_date",  # reminders only (bot.service.reminder_edits)
    "/reminder_edit_interest": "reminder_signups",  # reminders only: 🙋 Ci sarò / 🤔 Forse buttons
}

# Commands whose value keeps the message's hidden links (utils.rich_text); the others take the plain text
RICH_EDIT_COMMANDS = frozenset({"/event_edit_extra", "/event_edit_extra_add", "/event_edit_description"})

# Fields shown on the Eventbrite listing: editing one of them re-pushes the event page
EVENTBRITE_CONTENT_FIELDS = frozenset({
    "title", "date", "end_date", "system", "host", "extra_info", "description", "is_roleplay", "seats",
})

ROLEPLAY_TRUE_TOKENS = {"rpg", "gdr", "ruolo", "master", "true", "1", "si", "sì", "yes"}
ROLEPLAY_FALSE_TOKENS = {"boardgame", "gdt", "tavolo", "host", "false", "0", "no", "non rpg", "non gdr"}
ADMIN_ONLY_TRUE_TOKENS = {"admin", "solo admin", "chiuse", "true", "1", "si", "sì", "yes", "on"}
ADMIN_ONLY_FALSE_TOKENS = {"libere", "aperte", "tutti", "false", "0", "no", "off"}
CLEAR_EXTRA_TOKENS = {"null", "nessuno", "0", "none", "elimina", "cancella"}


def _ensure_booked_not_below_eventbrite(event_id, new_booked):
    eb_seats = eventbrite_seat_count(event_id)
    if new_booked < eb_seats:
        raise EditInputError(format_edit_eventbrite_seats_blocked(eb_seats))


async def _edit_date(update, event_id, current_event, value):
    parsed = parse_user_date(value)
    if not parsed:
        raise EditInputError(EDIT_DATE_INVALID)
    formatted_date, norm_date = format_standard_event_date(*parsed)
    success = update_event_field(event_id, "date", formatted_date)
    success = update_event_field(event_id, "normalized_date", norm_date) and success
    if success:
        drop_end_not_after(event_id, current_event, norm_date)

    old_image_path = current_event.get("image_path")
    if success and old_image_path:
        new_img_path = move_image_locally(old_image_path, config.DATA_DIR, norm_date)
        if new_img_path and new_img_path != old_image_path:
            update_event_field(event_id, "image_path", new_img_path)
    return success


async def edit_seats(update, event_id, current_event, value):
    try:
        seats = parse_seats_input(value)
    except ValueError:
        raise EditInputError(EDIT_SEATS_INVALID)

    if seats is None:
        update_event_field(event_id, "max_seats", None)
        update_event_field(event_id, "seats", UNLIMITED_SEATS_DISPLAY)
        return True

    free, total = seats
    if free is None:
        current_booked = current_event.get('booked_seats', 0) or 0
        free = max(0, total - current_booked)
    else:
        _ensure_booked_not_below_eventbrite(event_id, max(0, total - free))
        update_event_field(event_id, "booked_seats", max(0, total - free))
    update_event_field(event_id, "max_seats", total)
    update_event_field(event_id, "seats", f"{free}/{total}")
    return True


async def _edit_booked_seats(update, event_id, current_event, value):
    try:
        booked = int(value)
    except ValueError:
        raise EditInputError(EDIT_BOOKED_INVALID)
    _ensure_booked_not_below_eventbrite(event_id, booked)
    success = update_event_field(event_id, "booked_seats", booked)
    max_seats = current_event.get('max_seats')
    if max_seats is not None:
        update_event_field(event_id, "seats", f"{max(0, max_seats - booked)}/{max_seats}")
    return success


async def _edit_extra_info(update, event_id, current_event, value):
    if to_plain(value).strip().lower() in CLEAR_EXTRA_TOKENS:
        value = ""
    return update_event_field(event_id, "extra_info", value)


async def _edit_extra_info_add(update, event_id, current_event, value):
    if not value:
        raise EditInputError(EDIT_EXTRA_ADD_USAGE, parse_mode="HTML")

    current_extra = sanitize_rich_text(current_event.get("extra_info")).strip()
    value = sanitize_rich_text(value).strip()
    new_extra = f"{current_extra}\n{value}" if current_extra else value

    temp_event = dict(current_event)
    temp_event["extra_info"] = new_extra
    final_text = format_public_event_message(temp_event)

    if visible_length(final_text) > CAPTION_LIMIT and update is not None:
        warning_msg = format_caption_overflow_warning(visible_length(final_text), CAPTION_LIMIT)
        await with_html_fallback(lambda **kw: update.message.reply_text(warning_msg, **kw))

    return update_event_field(event_id, "extra_info", new_extra)


async def _edit_roleplay_type(update, event_id, current_event, value):
    clean = value.strip().lower()
    if clean in ROLEPLAY_TRUE_TOKENS:
        new_val = 1
    elif clean in ROLEPLAY_FALSE_TOKENS:
        new_val = 0
    elif clean == "":
        new_val = 0 if current_event.get("is_roleplay") else 1
    else:
        raise EditInputError(EDIT_TYPE_INVALID, parse_mode="HTML")
    return update_event_field(event_id, "is_roleplay", new_val)


def _bookable_on_eventbrite(event_id, event):
    """Linked to an Eventbrite event that is not cancelled there (a draft would resume), or being published now."""
    if event_id in runtime_state.eventbrite_publishing:
        return True
    return bool(event.get("eventbrite_event_id")) and event.get("eventbrite_status") != "canceled"


async def _edit_admin_only_booking(update, event_id, current_event, value):
    """Admin-only bookings (e.g. a paid lesson): `admin`/`libere`, empty = toggle. Turning it on empties the waitlist,
    since nobody may book from it any more."""
    clean = value.strip().lower()
    if clean in ADMIN_ONLY_TRUE_TOKENS:
        new_val = 1
    elif clean in ADMIN_ONLY_FALSE_TOKENS:
        new_val = 0
    elif clean == "":
        new_val = 0 if current_event.get("admin_only_booking") else 1
    else:
        raise EditInputError(EDIT_BOOKING_INVALID, parse_mode="HTML")
    if new_val and _bookable_on_eventbrite(event_id, current_event):
        # Eventbrite would keep selling seats: the admin cancels the event there first
        raise EditInputError(EDIT_BOOKING_EVENTBRITE_LINKED)
    if not update_event_field(event_id, "admin_only_booking", new_val):
        return False
    if new_val and current_event.get("waitlist_count"):
        removed = clear_waitlist(event_id)
        logger.info(f"Event #{event_id} is now admin-only: {removed} waitlist entries removed.")
    return True


# Editors take (update, event_id, current_event, value) and return the DB success flag. `update` is the admin's
# message (None for a button press); the image editor needs an album download, so it lives in bot.handlers.edit.
FIELD_EDITORS = {
    "/event_edit_extra_add": _edit_extra_info_add,
    "extra_info_add": _edit_extra_info_add,
    "date": _edit_date,
    "seats": edit_seats,
    "booked_seats": _edit_booked_seats,
    "extra_info": _edit_extra_info,
    "is_roleplay": _edit_roleplay_type,
    "admin_only_booking": _edit_admin_only_booking,
    "end_date": edit_end_date,
    "reminder_signups": edit_reminder_signups,
}


def _plain_field_editor(field):
    async def edit(update, event_id, current_event, value):
        return update_event_field(event_id, field, value)
    return edit


def _admin_card_text(event, has_photo, suffix):
    """The admin card text: warnings, the public post text and the status line (cut to a caption for photo cards)."""
    final_text = format_public_event_message(event)
    warning_block = build_admin_warning_block(
        event, final_text, has_image=has_photo, check_date_anomalies=event.get('status') == 'pending'
    )
    text = warning_block + final_text + suffix
    return truncate_caption(text) if has_photo else text


async def redraw_stored_admin_card(bot, event, suffix, keyboard):
    """Redraws the event's admin card (events.admin_message_id) when it is not the message at hand, e.g. after a
    command. Photo cards get a caption edit; text cards (Telegram: "no caption") a text edit. No stored card: no-op."""
    message_id = event.get('admin_message_id')
    if not (message_id and config.ADMIN_CHAT_ID):
        return
    target = dict(chat_id=config.ADMIN_CHAT_ID, message_id=message_id, reply_markup=keyboard)
    try:
        try:
            await with_html_fallback(lambda **kw: bot.edit_message_caption(
                caption=_admin_card_text(event, True, suffix), **target, **kw))
        except Exception as e:
            if "no caption" not in str(e).lower():
                raise
            await with_html_fallback(lambda **kw: bot.edit_message_text(
                text=_admin_card_text(event, False, suffix), **target, **kw))
    except Exception as e:
        if not is_not_modified_error(e) and "message to edit not found" not in str(e).lower():
            logger.error(f"Could not redraw the admin card of event #{event['id']}: {e}")


async def refresh_admin_message(target_msg, event, image_changed, keyboard=None):
    has_photo = bool(getattr(target_msg, "photo", None))
    image_path = event.get('image_path')
    will_have_photo = has_photo or bool(image_changed and image_path and os.path.exists(image_path))
    new_text = _admin_card_text(event, will_have_photo, STATUS_SUFFIXES.get(event['status'], ""))
    keyboard = keyboard if keyboard is not None else target_msg.reply_markup

    try:
        if image_changed and image_path and os.path.exists(image_path):
            if has_photo:
                await send_photo_resilient(lambda photo, parse_mode=None, **kw: target_msg.edit_media(
                    media=InputMediaPhoto(media=photo, caption=new_text, parse_mode=parse_mode),
                    reply_markup=keyboard, **kw
                ), image_path)
            else:
                new_msg = None
                new_msg = await send_photo_resilient(lambda photo, **kw: target_msg.reply_photo(
                    photo=photo, caption=new_text, reply_markup=keyboard, **kw
                ), image_path)
                if new_msg and getattr(new_msg, "message_id", None):
                    update_event_field(event['id'], "admin_message_id", new_msg.message_id)
                try:
                    await target_msg.delete()
                except Exception as del_err:
                    logger.debug(f"Could not delete old admin text message #{getattr(target_msg, 'message_id', None)}: {del_err}")
        elif has_photo:
            await with_html_fallback(lambda **kw: target_msg.edit_caption(caption=new_text, reply_markup=keyboard, **kw))
        else:
            await with_html_fallback(lambda **kw: target_msg.edit_text(text=new_text, reply_markup=keyboard, **kw))
    except Exception as e:
        if not is_not_modified_error(e):
            logger.error(f"Error editing admin message: {e}")


def _date_moved(old_event, event):
    """True when the shown date/time or the day of the event changed."""
    return (old_event.get('date'), old_event.get('normalized_date')) != (event.get('date'), event.get('normalized_date'))


def editor_for(cmd):
    field = EDIT_COMMAND_FIELDS[cmd]
    return FIELD_EDITORS.get(cmd) or FIELD_EDITORS.get(field) or _plain_field_editor(field)


async def apply_edit(context, event_id, cmd, value, reply, admin_user, target_msg=None, update=None, editor=None,
                     card_keyboard=None):
    """Edits one field of an event and refreshes everything that shows it.

    Shared by /event_edit_* and the ✏️ Modifica menu of the admin card. `reply(text, parse_mode=None)` answers the
    admin; `target_msg` is the admin card to redraw (if known), with `card_keyboard(event)` as its buttons when given
    (else the card keeps its own); `editor` overrides the one of the command.
    Returns True on success.
    """
    field = EDIT_COMMAND_FIELDS[cmd]
    current_event = get_event(event_id)
    if not current_event:
        await reply(EDIT_EVENT_NOT_FOUND)
        return False

    editor = editor or editor_for(cmd)
    try:
        success = await editor(update, event_id, current_event, value)
    except EditInputError as e:
        await reply(e.reply, parse_mode=e.parse_mode)
        return False

    admin_identifier = describe_user(admin_user)
    if not success:
        logger.warning(f"{admin_identifier} failed to update field '{field}' to '{to_plain(value)}' for event #{event_id}.")
        await reply(EDIT_DB_ERROR)
        return False

    logger.info(f"{admin_identifier} successfully updated field '{field}' to '{to_plain(value)}' for event #{event_id}.")

    event = get_event(event_id)
    if not event:
        await reply(EDIT_EVENT_MISSING_AFTER_UPDATE)
        return False

    if target_msg:
        keyboard = card_keyboard(event) if card_keyboard else None
        await refresh_admin_message(target_msg, event, image_changed=(field == "image_path"), keyboard=keyboard)
    else:  # `/event_edit_* <id>` without the card at hand: redraw the stored one (text and buttons; not the photo)
        keyboard = card_keyboard(event) if card_keyboard else admin_card_keyboard(event)
        await redraw_stored_admin_card(context.bot, event, STATUS_SUFFIXES.get(event['status'], ""), keyboard)

    if event['status'] in ['approved', 'cancelled']:
        await update_event_messages(
            context, event_id, event=event, update_image=(field == "image_path"),
            eventbrite_content=field in EVENTBRITE_CONTENT_FIELDS,
            eventbrite_type_changed=(field == "is_roleplay"),
        )

    if field == "date" and event['status'] == 'approved' and _date_moved(current_event, event):
        await send_date_change_notice(context, current_event, event)

    await reply(format_edit_done(field))
    return True
