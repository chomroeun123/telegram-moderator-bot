"""
Telegram Moderation Bot - Main Application Entry Point.
Built with Python 3.13 and python-telegram-bot (v22+).
"""

import sys
import logging
import asyncio
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes
)

from config import BOT_TOKEN, validate_config
from database.db import db_instance
from filters.custom_filters import IS_LINK, IS_DANGEROUS_FILE, IS_ARCHIVE_FILE, IS_BADWORD
from web_dashboard import set_bot_info, start_dashboard_server
from handlers.moderation import (
    handle_link_violation,
    handle_dangerous_file,
    handle_archive_file,
    handle_badword_violation,
    handle_flood_control
)
from handlers.welcome import (
    handle_new_member,
    handle_verification_callback
)
from handlers.admin import (
    command_admins,
    command_settings,
    command_addword,
    command_removeword,
    command_warnings,
    command_mute,
    command_unmute,
    command_ban,
    command_unban,
    command_help,
    handle_settings_toggle_callback
)

logger = logging.getLogger("BotMain")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Global exception handler for unexpected telegram errors."""
    logger.error("Exception occurred while handling an update:", exc_info=context.error)


async def post_init(application) -> None:
    """Post initialization hook: Initializes SQLite database tables."""
    logger.info("Initializing SQLite database connection...")
    await db_instance.init_db()
    logger.info("Database initialized successfully.")

    bot_info = await application.bot.get_me()
    set_bot_info(bot_info.username, bot_info.id, bot_info.first_name)
    logger.info(f"Bot booted successfully: @{bot_info.username} (ID: {bot_info.id})")


def main() -> None:
    """Main execution function configuring ApplicationBuilder and dispatchers."""
    validate_config()

    if not BOT_TOKEN:
        logger.critical("BOT_TOKEN is missing! Set BOT_TOKEN in .env and restart.")
        sys.exit(1)

    # Build Application
    application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    # --- Register Admin Command Handlers ---
    application.add_handler(CommandHandler("admins", command_admins))
    application.add_handler(CommandHandler("settings", command_settings))
    application.add_handler(CommandHandler("addword", command_addword))
    application.add_handler(CommandHandler("removeword", command_removeword))
    application.add_handler(CommandHandler("warnings", command_warnings))
    application.add_handler(CommandHandler("mute", command_mute))
    application.add_handler(CommandHandler("unmute", command_unmute))
    application.add_handler(CommandHandler("ban", command_ban))
    application.add_handler(CommandHandler("unban", command_unban))
    application.add_handler(CommandHandler("help", command_help))
    application.add_handler(CommandHandler("start", command_help))

    # --- Register Callback Query Handlers ---
    application.add_handler(CallbackQueryHandler(handle_verification_callback, pattern=r"^verify_captcha_"))
    application.add_handler(CallbackQueryHandler(handle_settings_toggle_callback, pattern=r"^toggle_setting_"))

    # --- Register New Chat Member Handler ---
    application.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, handle_new_member))

    # --- Register Protection Filters (Higher Priority) ---
    application.add_handler(MessageHandler(IS_DANGEROUS_FILE, handle_dangerous_file), group=1)
    application.add_handler(MessageHandler(IS_ARCHIVE_FILE, handle_archive_file), group=5)
    application.add_handler(MessageHandler(IS_LINK, handle_link_violation), group=2)
    application.add_handler(MessageHandler(IS_BADWORD, handle_badword_violation), group=3)
    application.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), handle_flood_control), group=4)

    # --- Error Handler ---
    application.add_error_handler(error_handler)

    # Start Dashboard & Health Check HTTP Server (for local UI & Render Free Web Service)
    start_dashboard_server()

    # Start Polling Mode
    logger.info("Starting Telegram Moderation Bot in Polling Mode...")
    application.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
