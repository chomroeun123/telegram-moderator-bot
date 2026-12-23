"""
Logging Utility for Telegram Moderation Bot.
Logs structured events to disk file (logs/moderator.log) and SQLite database.
Optionally forwards critical alerts to LOG_CHAT_ID channel.
"""

import html
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional
from telegram.ext import ContextTypes
from config import LOGS_DIR, LOG_CHAT_ID
from database.db import db_instance

# Configure File & Console Logging
log_file = LOGS_DIR / "moderator.log"

formatter = logging.Formatter(
    "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)

# Console Handler
console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)

# File Handler with Rotation (5MB per file, 3 backups)
file_handler = RotatingFileHandler(
    log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
)
file_handler.setFormatter(formatter)

# Configure Root Logger (avoid duplicate handlers on re-import)
root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
if not root_logger.handlers:
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

logger = logging.getLogger("ModeratorBot")


async def log_moderation_event(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    username: Optional[str],
    chat_id: int,
    action: str,
    reason: str,
    message_text: str = ""
) -> None:
    """
    Logs moderation action to console, disk log file, SQLite DB, and Telegram Log Chat.
    """
    safe_username = f"@{username}" if username else f"ID:{user_id}"
    log_msg = f"ACTION: {action} | USER: {safe_username} ({user_id}) | CHAT: {chat_id} | REASON: {reason}"
    if message_text:
        log_msg += f" | CONTENT: '{message_text[:50]}...'"

    logger.info(log_msg)

    # Save to SQLite Database
    try:
        await db_instance.add_log(
            user_id=user_id,
            username=username,
            chat_id=chat_id,
            action=action,
            reason=reason,
            message_text=message_text
        )
    except Exception as e:
        logger.error(f"Database logging error: {e}")

    # Forward to Log Channel / Admin Group if LOG_CHAT_ID is configured
    if LOG_CHAT_ID and LOG_CHAT_ID != 0:
        try:
            alert_text = (
                f"🛡️ <b>[MODERATION LOG]</b>\n\n"
                f"<b>Action:</b> {html.escape(str(action))}\n"
                f"<b>User:</b> {html.escape(safe_username)} (<code>{user_id}</code>)\n"
                f"<b>Reason:</b> {html.escape(str(reason))}\n"
                f"<b>Chat ID:</b> <code>{chat_id}</code>\n"
            )
            if message_text:
                alert_text += f"<b>Message:</b> <code>{html.escape(message_text[:100])}</code>"

            await context.bot.send_message(
                chat_id=LOG_CHAT_ID,
                text=alert_text,
                parse_mode="HTML"
            )
        except Exception as err:
            logger.warning(f"Could not send log to LOG_CHAT_ID ({LOG_CHAT_ID}): {err}")
