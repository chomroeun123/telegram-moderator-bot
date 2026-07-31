"""
Admin Authorization Helpers.
Ensures command execution and moderation bypass rules for Telegram Administrators and Bot Owners.
"""

from typing import Optional, Tuple
from telegram import Update, User, ChatMember
from telegram.ext import ContextTypes
from config import OWNER_ID

async def is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: Optional[int] = None) -> bool:
    """
    Checks if a user is an administrator or creator of the chat, or the Bot Owner.
    Admins are immune to moderation actions and authorized to run admin commands.
    """
    if not update.effective_chat or not update.effective_user:
        return False

    target_user_id = user_id or update.effective_user.id

    # Bot owner override
    if target_user_id == OWNER_ID:
        return True

    # Private chat context
    if update.effective_chat.type == "private":
        return True

    try:
        member = await context.bot.get_chat_member(update.effective_chat.id, target_user_id)
        return member.status in (ChatMember.ADMINISTRATOR, ChatMember.OWNER)
    except Exception:
        return False


def is_bot_owner(user_id: int) -> bool:
    """Returns True if the user ID matches the BOT_TOKEN owner ID."""
    return user_id == OWNER_ID and OWNER_ID != 0


async def get_target_user_from_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> Tuple[Optional[User], Optional[str]]:
    """
    Extracts the target user from reply or command arguments.
    Usage: /mute @username or reply to a message
    Returns (User, error_message).
    """
    if not update.message:
        return None, "Invalid command message."

    # Option 1: Reply to a user message
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        return update.message.reply_to_message.from_user, None

    # Option 2: Command arguments (e.g., /mute 12345678 or /mute @username)
    if context.args:
        arg = context.args[0]

        # Numeric ID
        if arg.isdigit():
            user_id = int(arg)
            try:
                chat_member = await context.bot.get_chat_member(update.effective_chat.id, user_id)
                return chat_member.user, None
            except Exception:
                return None, f"User ID `{user_id}` not found in this chat."

        # Username
        if arg.startswith("@"):
            username = arg.lstrip("@")
            # Return dummy User object with username (Telegram API requires user_id for restrict/ban)
            return None, f"To mute/ban by username, please reply directly to their message or provide their numeric User ID."

    return None, "Please reply to a user's message or specify a valid numeric User ID (e.g. `/mute 12345678`)."
