import importlib.util
import os
import logging
from telegram import Update, BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeDefault, BotCommandScopeChat
from telegram.error import NetworkError
from telegram.ext import ContextTypes

from telegram.ext import Application, MessageHandler, CommandHandler, filters, CallbackQueryHandler
from core import config
from core.config import (
    TELEGRAM_BOT_TOKEN, PUBLIC_CHANNEL_ID, DISCUSSION_GROUP_ID, ADMIN_CHAT_ID,
    LOGS_DIR
)
from core.db import init_db
from core.eventbrite import eventbrite_enabled
from bot.common.auth import drop_commands_outside_command_chats
from bot.handlers.albums import cache_admin_media_group
from bot.handlers.control import (
    bot_pause_command, bot_resume_command, bot_eventbrite_only_toggle_command, bot_eventbrite_venue_command, bot_status_command,
    bot_eventbrite_notif_toggle_command, bot_settings_clear_command,
)
from bot.handlers.edit import event_edit_command
from bot.handlers.eventbrite import event_publish_eventbrite_command
from bot.handlers.event_status import (
    event_cancel_command, event_cancel_eventbrite_command, event_delete_command, event_discard_command,
)
from bot.handlers.ingestion import process_message, manual_trigger_command
from bot.handlers.reminder import reminder_process_command
from bot.handlers.public import event_mine_command, event_next_command, event_subs_command, start_command
from bot.handlers.recap import manual_recap_command, recap_article_generate_command, recap_reminder_send_command, handle_discussion_forward
from bot.handlers.repost import event_repost_command, event_schedule_invoke_command
from bot.handlers.repost_schedule import (
    event_schedule_command, event_schedule_update_command, event_schedule_list_command,
)
from bot.handlers.subscribers import event_sub_add_command, event_sub_remove_command, handle_admin_reply
from bot.handlers.story import event_regenerate_story_command
from utils.templates.commands import ADMIN_COMMAND_DESCRIPTIONS, DEFAULT_COMMAND_DESCRIPTIONS
from bot.event_generator.command import event_generate_command
from bot.callbacks.router import handle_callback_query
from bot.state import load_persisted_state
from bot.service.eventbrite_cleanup import delete_cancelled_eventbrite_events
from bot.service.eventbrite_poll import poll_eventbrite_bookings
from bot.service.open_seats import scheduled_open_seats_reminder
from bot.service.reminders import send_event_reminders
from core.scheduler.runner import add_cron_job, add_interval_job, start_scheduler, stop_scheduler
from core.log_utils import DailyMonthlyLogHandler, JobLinesToDebug

log_file_path = os.path.join(LOGS_DIR, "bot.log")

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=getattr(logging, config.LOG_LEVEL),
    handlers=[
        DailyMonthlyLogHandler(log_file_path),
        logging.StreamHandler()
    ]
)

# Set httpx logging to WARNING to prevent clutter from Telegram getUpdates polling
logging.getLogger("httpx").setLevel(logging.WARNING)
# The Eventbrite poller runs every minute: its "Running job" / "executed successfully" lines are DEBUG only
logging.getLogger("apscheduler.executors.default").addFilter(JobLinesToDebug(("poll_eventbrite_bookings",)))

logger = logging.getLogger(__name__)

async def post_init(application: Application):
    load_persisted_state()
    start_scheduler(application.bot)
    if config.REMINDER_ENABLED:
        add_cron_job(send_event_reminders, *config.REMINDER_TIME, [application.bot])
    if config.OPEN_SEATS_REMINDER_ENABLED:
        add_cron_job(scheduled_open_seats_reminder, *config.OPEN_SEATS_REMINDER_TIME, [application.bot])
    if eventbrite_enabled():
        add_interval_job(poll_eventbrite_bookings, config.EVENTBRITE_POLL_MINUTES, [application.bot])
        add_cron_job(delete_cancelled_eventbrite_events, *config.EVENTBRITE_CLEANUP_TIME, [application.bot])

    # Default commands for users in private chats (commands are never answered in groups or the channel)
    default_commands = [BotCommand(name, description) for name, description in DEFAULT_COMMAND_DESCRIPTIONS]

    # Admin commands available in ADMIN_CHAT_ID with syntax descriptions
    admin_commands = [BotCommand(name, description) for name, description in ADMIN_COMMAND_DESCRIPTIONS]

    try:
        # The menu used to be registered for every chat: drop it there so groups show no command menu
        await application.bot.delete_my_commands(scope=BotCommandScopeDefault())
        await application.bot.set_my_commands(default_commands, scope=BotCommandScopeAllPrivateChats())
        if ADMIN_CHAT_ID:
            admin_target = int(ADMIN_CHAT_ID) if str(ADMIN_CHAT_ID).lstrip("-").isdigit() else str(ADMIN_CHAT_ID)
            await application.bot.set_my_commands(
                admin_commands + default_commands,
                scope=BotCommandScopeChat(chat_id=admin_target)
            )
            logger.info("Comandi bot registrati con successo tramite API (Default + Admin Chat).")
    except Exception as e:
        logger.error(f"Errore durante l'impostazione dei comandi bot via API: {e}")

async def post_shutdown(application: Application):
    stop_scheduler()

async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Global error handler catching exceptions across all handlers and polling loops."""
    if isinstance(context.error, NetworkError):
        logger.warning(
            "Errore di rete temporaneo con Telegram (natura transiente, si risolve automaticamente): %s",
            context.error
        )
    else:
        logger.error("Eccezione non gestita durante l'elaborazione di un update:", exc_info=context.error)

def warn_if_boto3_missing():
    """The Astro backend uploads to R2 with boto3; a venv that was not updated after a pull would only fail at the first recap."""
    if config.ARTICLE_BACKEND == "astro" and importlib.util.find_spec("boto3") is None:
        logger.warning("ARTICLE_BACKEND=astro ma boto3 non è installato: gli upload su R2 falliranno. Esegui: pip install -r requirements.txt")


def main():
    missing = config.missing_required_settings()
    if missing:
        logger.error(f"Impostazioni obbligatorie mancanti nel file .env: {', '.join(missing)}. Il bot non può avviarsi.")
        return

    warn_if_boto3_missing()
    init_db()
    
    application = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .connect_timeout(15.0)
        .read_timeout(30.0)
        .write_timeout(30.0)
        .pool_timeout(15.0)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    
    # Commands are answered only in private chats and ADMIN_CHAT_ID: anywhere else (channel, discussion group,
    # other groups) any message starting with '/' stops here, before every command handler
    application.add_handler(
        MessageHandler(filters.Regex(r"^/") | filters.CaptionRegex(r"^/"), drop_commands_outside_command_chats),
        group=-2,
    )

    # Handlers that anyone can trigger (buttons, private-chat commands) run with block=False: updates are otherwise
    # handled one at a time, so a user spamming them (or a Telegram flood-control wait inside one of them) would hold
    # back every other update. Channel posts and discussion forwards stay blocking: their order matters.
    # Handlers for admin commands
    application.add_handler(CommandHandler("start", start_command, block=False))
    application.add_handler(CommandHandler("event_process", manual_trigger_command, block=False))
    application.add_handler(CommandHandler("ep", manual_trigger_command, block=False))
    application.add_handler(CommandHandler("event_generate", event_generate_command, block=False))
    application.add_handler(CommandHandler("reminder_process", reminder_process_command, block=False))
    application.add_handler(CommandHandler("event_next", event_next_command, block=False))
    application.add_handler(CommandHandler("event_mine", event_mine_command, block=False))
    application.add_handler(CommandHandler(["event_subs", "subs"], event_subs_command, block=False))
    application.add_handler(MessageHandler(filters.Regex(r"^/(?:event_subs|subs)(?:_\d+|\s+\d+|$)") | filters.CaptionRegex(r"^/(?:event_subs|subs)(?:_\d+|\s+\d+|$)"), event_subs_command, block=False))
    application.add_handler(CommandHandler("recap_generate", manual_recap_command))
    application.add_handler(CommandHandler("rg", manual_recap_command))
    application.add_handler(CommandHandler("recap_article_generate", recap_article_generate_command, block=False))
    application.add_handler(CommandHandler("recap_reminder_send", recap_reminder_send_command))
    application.add_handler(CommandHandler("bot_pause", bot_pause_command))
    application.add_handler(CommandHandler("bot_resume", bot_resume_command))
    application.add_handler(CommandHandler("bot_status", bot_status_command))
    application.add_handler(CommandHandler("bot_eventbrite_only_toggle", bot_eventbrite_only_toggle_command))
    application.add_handler(CommandHandler("bot_eventbrite_venue", bot_eventbrite_venue_command))
    application.add_handler(CommandHandler("bot_eventbrite_notif_toggle", bot_eventbrite_notif_toggle_command))
    application.add_handler(CommandHandler("bot_settings_clear", bot_settings_clear_command))
    
    edit_cmds = [
        "event_edit_title", "event_edit_date",
        "event_edit_system", "event_edit_seats", "event_edit_booked",
        "event_edit_host", "event_edit_extra", "event_edit_extra_add", "event_edit_description",
        "event_edit_image", "event_edit_type", "event_edit_booking", "reminder_edit_end_date", "reminder_edit_interest"
    ]
    for cmd in edit_cmds:
        application.add_handler(CommandHandler(cmd, event_edit_command, block=False))
    application.add_handler(CommandHandler("event_regenerate_story", event_regenerate_story_command, block=False))
    application.add_handler(CommandHandler("event_publish_eventbrite", event_publish_eventbrite_command, block=False))
    application.add_handler(CommandHandler("event_discard", event_discard_command))
    application.add_handler(CommandHandler("event_cancel", event_cancel_command))
    application.add_handler(CommandHandler("event_cancel_eventbrite", event_cancel_eventbrite_command))
    application.add_handler(CommandHandler("event_delete", event_delete_command))
    application.add_handler(CommandHandler("event_sub_add", event_sub_add_command))
    application.add_handler(CommandHandler("event_sub_remove", event_sub_remove_command))
    application.add_handler(CommandHandler("event_repost", event_repost_command, block=False))
    application.add_handler(CommandHandler("event_schedule", event_schedule_command, block=False))
    application.add_handler(CommandHandler("event_schedule_invoke", event_schedule_invoke_command, block=False))
    application.add_handler(CommandHandler("event_schedule_update", event_schedule_update_command, block=False))
    application.add_handler(CommandHandler("event_schedule_list", event_schedule_list_command, block=False))

    # Caption command handlers (PTB CommandHandler only matches message.text, not message.caption)
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/(event_edit_|reminder_edit_)"), event_edit_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/(event_process|ep)(\s|$|@)"), manual_trigger_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_generate(\s|$|@)"), event_generate_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/reminder_process(\s|$|@)"), reminder_process_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_regenerate_story(\s|$|@)"), event_regenerate_story_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_publish_eventbrite(\s|$|@)"), event_publish_eventbrite_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/(recap_generate|rg)(\s|$|@)"), manual_recap_command))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/recap_article_generate(\s|$|@)"), recap_article_generate_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_repost(\s|$|@)"), event_repost_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_schedule(\s|$|@)"), event_schedule_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_schedule_invoke(\s|$|@)"), event_schedule_invoke_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_schedule_update(\s|$|@)"), event_schedule_update_command, block=False))
    application.add_handler(MessageHandler(filters.CaptionRegex(r"^/event_schedule_list(\s|$|@)"), event_schedule_list_command, block=False))
    
    # Listen to admin chat for prompt replies and album photos caching
    if ADMIN_CHAT_ID:
        try:
            admin_id = int(ADMIN_CHAT_ID)
            # Register caching in group=-1 so incoming admin photos are cached without consuming group=0
            application.add_handler(MessageHandler(filters.Chat(chat_id=admin_id) & (filters.PHOTO | filters.Document.IMAGE), cache_admin_media_group, block=False), group=-1)
            application.add_handler(MessageHandler(filters.Chat(chat_id=admin_id) & filters.TEXT & filters.REPLY, handle_admin_reply))
        except ValueError:
            logger.error("ADMIN_CHAT_ID deve essere un intero valido.")

    
    # Listen to public channel
    if PUBLIC_CHANNEL_ID:
        try:
            channel_id = int(PUBLIC_CHANNEL_ID)
            application.add_handler(MessageHandler(filters.Chat(chat_id=channel_id) & (filters.TEXT | filters.PHOTO), process_message))
        except ValueError:
            logger.error("PUBLIC_CHANNEL_ID deve essere un intero valido.")
            
    # Listen to discussion group for automatic forwards
    if DISCUSSION_GROUP_ID:
        try:
            discussion_id = int(DISCUSSION_GROUP_ID)
            application.add_handler(MessageHandler(filters.Chat(chat_id=discussion_id), handle_discussion_forward))
        except ValueError:
            logger.error("DISCUSSION_GROUP_ID deve essere un intero valido.")
            
    async def debug_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message or update.channel_post
        if msg:
            logger.info(f"Ricevuto update non gestito da chat_id: {msg.chat_id} (Verifica se coincide con PUBLIC_CHANNEL_ID: {PUBLIC_CHANNEL_ID})")
            
    application.add_handler(MessageHandler(filters.ALL, debug_all))
        
    # Callback queries (buttons)
    # Callback queries (buttons): non-blocking, see the note on the public handlers above
    application.add_handler(CallbackQueryHandler(handle_callback_query, block=False))

    # Global error handler
    application.add_error_handler(global_error_handler)
    
    logger.info("Bot in esecuzione...")
    application.run_polling()

if __name__ == '__main__':
    main()

