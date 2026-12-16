"""🙋 Ci sarò / 🤔 Forse / ➖ Non vengo più on a reminder whose sign-ups are open (core.db.interest).

Silent by design: the user gets a popup and the post's counters update, nothing is posted in the discussion group and
there is no same-day conflict check (a party and a game table the same night are normal).
"""
import logging

from telegram.error import TelegramError

from core.db import join_interest, leave_interest, mark_maybe
from core.db.interest import ALREADY, JOINED, MAYBE
from utils.templates.reminder import (
    POPUP_INTEREST_ALREADY_JOINED, POPUP_INTEREST_ALREADY_MAYBE, POPUP_INTEREST_CLOSED, POPUP_INTEREST_JOINED,
    POPUP_INTEREST_LEFT, POPUP_INTEREST_MAYBE, POPUP_INTEREST_NOTHING,
)
from bot.service.mentions import describe_telegram_user, get_user_display_name_and_username
from bot.service.posts import update_event_messages

logger = logging.getLogger(__name__)

# Popup by answer: once recorded, and when the user had already given that answer
_DONE_POPUPS = {JOINED: POPUP_INTEREST_JOINED, MAYBE: POPUP_INTEREST_MAYBE}
_ALREADY_POPUPS = {JOINED: POPUP_INTEREST_ALREADY_JOINED, MAYBE: POPUP_INTEREST_ALREADY_MAYBE}


async def _answer(query, text, alert=False):
    try:
        await query.answer(text, show_alert=alert)
    except TelegramError as e:
        logger.debug(f"Could not answer callback query: {e}")


async def _sign_up(event_id, user, query, context, answer):
    """Records 🙋 Ci sarò (answer=JOINED) or 🤔 Forse (answer=MAYBE) and refreshes the post."""
    username, full_name = get_user_display_name_and_username(user)
    action = join_interest if answer == JOINED else mark_maybe
    ok, code = action(event_id, user.id, username=username, full_name=full_name)
    if ok:
        logger.info(f"{describe_telegram_user(user)} answered '{answer}' on reminder #{event_id}.")
        await _answer(query, _DONE_POPUPS[answer])
        await update_event_messages(context, event_id, current_query=query)
    elif code == ALREADY:
        await _answer(query, _ALREADY_POPUPS[answer])
    else:
        await _answer(query, POPUP_INTEREST_CLOSED, alert=True)
    return ok


async def handle_interest_join(event_id, user, query, context):
    return await _sign_up(event_id, user, query, context, JOINED)


async def handle_interest_maybe(event_id, user, query, context):
    return await _sign_up(event_id, user, query, context, MAYBE)


async def handle_interest_leave(event_id, user, query, context, in_private=False):
    """➖ Non vengo più (also from a DM, in_private=True). Returns True when the user was signed up.

    From a private chat the clicked message is not the discussion reply, so it is not passed to update_event_messages."""
    if not leave_interest(event_id, user.id, username=getattr(user, 'username', None)):
        await _answer(query, POPUP_INTEREST_NOTHING, alert=True)
        return False
    logger.info(f"{describe_telegram_user(user)} withdrew from reminder #{event_id}.")
    await _answer(query, POPUP_INTEREST_LEFT)
    await update_event_messages(context, event_id, current_query=None if in_private else query)
    return True

