"""
Automated Moderation Handlers.
Processes inbound messages for unauthorized links, dangerous file uploads,
forbidden Khmer/English bad words, and rapid flood spamming.
"""

import html
import tempfile
import time
import datetime
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple
from telegram import Update, ChatPermissions
from telegram.ext import ContextTypes
from config import (
    FLOOD_MAX_MESSAGES,
    FLOOD_TIME_WINDOW,
    FLOOD_MUTE_DURATION,
    WARN_MUTE_THRESHOLD,
    WARN_BAN_THRESHOLD,
    WARN_MUTE_DURATION,
    MAX_ARCHIVE_SCAN_BYTES
)
from database.db import db_instance
from utils.admin_check import is_admin
from utils.archive_scanner import scan_archive
from utils.logger import log_moderation_event

# In-Memory Sliding Window Tracker for Flood Protection: (chat_id, user_id) -> List of timestamps
user_message_timestamps: Dict[Tuple[int, int], List[float]] = defaultdict(list)


def _format_user_mention(user_id: int, first_name: str) -> str:
    return f"<a href='tg://user?id={user_id}'>{html.escape(first_name or 'User')}</a>"


async def _apply_escalation(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int,
    warn_count: int
) -> str:
    """Applies mute on 2nd offense and ban on 3rd+ offense. Returns status suffix."""
    if warn_count == WARN_MUTE_THRESHOLD:
        until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=WARN_MUTE_DURATION)
        try:
            await context.bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=user_id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until
            )
        except Exception:
            pass
        return "\n🔇 <b>Action:</b> Muted for 30 minutes.\n<i>Next violation will result in a permanent ban.</i>"
    elif warn_count >= WARN_BAN_THRESHOLD:
        try:
            await context.bot.ban_chat_member(chat_id=chat_id, user_id=user_id)
        except Exception:
            pass
        return "\n🚫 <b>Action:</b> Banned from the group."
    return "\n<i>Next violation will result in a 30-minute mute.</i>"


async def handle_link_violation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles messages containing unauthorized links or domain invites."""
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not user or not chat:
        return

    # Ignore bots and admins
    if user.is_bot or await is_admin(update, context, user.id):
        return

    # Check group settings
    settings = await db_instance.get_settings(chat.id)
    if not settings.get("link_protection", 1):
        return

    content_snippet = message.text or message.caption or "[Link]"

    # 1. Delete offending message immediately
    try:
        await message.delete()
    except Exception as e:
        pass

    # 2. Add warning and check escalation
    warn_count = await db_instance.add_warning(user.id, chat.id, "Unauthorized Link / Domain Invite")

    user_mention = _format_user_mention(user.id, user.first_name)

    if warn_count == 1:
        # First Offense: Warning
        action_name = "Link Warning (1/3)"
        reply_msg = (
            f"⚠️ {user_mention}, links are strictly prohibited in this group!\n"
            f"<b>Warning Count:</b> 1/3\n"
            f"<i>Next violation will result in a 30-minute mute.</i>"
        )
    elif warn_count == 2:
        # Second Offense: Mute for 30 minutes
        action_name = "Muted 30 mins (2/3)"
        until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=WARN_MUTE_DURATION)
        try:
            await context.bot.restrict_chat_member(
                chat_id=chat.id,
                user_id=user.id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until
            )
        except Exception:
            pass

        reply_msg = (
            f"🔇 {user_mention} has been <b>muted for 30 minutes</b> for repeated link violations!\n"
            f"<b>Warning Count:</b> 2/3\n"
            f"<i>Next violation will result in a permanent ban.</i>"
        )
    else:
        # Third Offense: Ban
        action_name = "Banned (3/3)"
        try:
            await context.bot.ban_chat_member(chat_id=chat.id, user_id=user.id)
        except Exception:
            pass

        reply_msg = f"🚫 {user_mention} has been <b>banned</b> from the group after 3 link violations."

    await chat.send_message(text=reply_msg, parse_mode="HTML")

    # 3. Log event
    await log_moderation_event(
        context=context,
        user_id=user.id,
        username=user.username,
        chat_id=chat.id,
        action=action_name,
        reason="Link Protection Triggered",
        message_text=content_snippet
    )


async def handle_dangerous_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles uploaded document attachments with high-risk file extensions."""
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not user or not chat or not message.document:
        return

    # Ignore bots and admins
    if user.is_bot or await is_admin(update, context, user.id):
        return

    # Check group settings
    settings = await db_instance.get_settings(chat.id)
    if not settings.get("file_protection", 1):
        return

    file_name = message.document.file_name or "Unknown File"

    # 1. Delete file immediately
    try:
        await message.delete()
    except Exception:
        pass

    user_mention = _format_user_mention(user.id, user.first_name)
    warn_count = await db_instance.add_warning(user.id, chat.id, f"Dangerous File: {file_name}")
    escalation_note = await _apply_escalation(context, chat.id, user.id, warn_count)

    reply_msg = (
        f"🚨 <b>DANGEROUS FILE DETECTED!</b>\n"
        f"User {user_mention} attempted to send a risky executable or script (<code>{html.escape(file_name)}</code>).\n"
        f"The file has been deleted immediately to protect members from malware.\n"
        f"<b>Warning Count:</b> {warn_count}/3"
        f"{escalation_note}"
    )

    await chat.send_message(text=reply_msg, parse_mode="HTML")

    await log_moderation_event(
        context=context,
        user_id=user.id,
        username=user.username,
        chat_id=chat.id,
        action="Dangerous File Deleted",
        reason=f"File Extension Violation ({file_name})",
        message_text=file_name
    )


async def handle_archive_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Smart Archive Scanner:
    Peeks inside .zip/.rar/.7z/.tar/.gz files WITHOUT extracting.
    - Clean archives (PDF/DOCX/images/videos) are allowed silently.
    - Archives hiding executables/scripts (.exe, .lnk, .bat, .js, .apk, etc.) are deleted immediately!
    - Password-protected or oversized archives receive a polite caution notice (not falsely deleted).
    """
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not user or not chat or not message.document:
        return

    if user.is_bot or await is_admin(update, context, user.id):
        return

    settings = await db_instance.get_settings(chat.id)
    if not settings.get("file_protection", 1):
        return

    doc = message.document
    file_name = doc.file_name or "archive.zip"
    file_size = doc.file_size or 0
    user_mention = _format_user_mention(user.id, user.first_name)

    if file_size > MAX_ARCHIVE_SCAN_BYTES:
        await message.reply_text(
            f"⚠️ <b>Security Notice:</b> ឯកសារ <code>{html.escape(file_name)}</code> ធំជាង 20MB ដូច្នេះ Bot មិនអាចឆែកខាងក្នុងបានទេ។\n"
            f"<i>សូមប្រាកដថាអ្នកស្គាល់ប្រភពឯកសារមុនពេលបើក!</i>",
            parse_mode="HTML"
        )
        return

    suffix = Path(file_name).suffix.lower() or ".zip"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_file:
            tmp_path = Path(tmp_file.name)

        tg_file = await context.bot.get_file(doc.file_id)
        await tg_file.download_to_drive(custom_path=str(tmp_path))
        result = scan_archive(tmp_path)
    except Exception as e:
        await message.reply_text(
            f"⚠️ <b>Security Notice:</b> មិនអាចឆែកខាងក្នុងឯកសារ <code>{html.escape(file_name)}</code> បានទេ។\n"
            f"<i>សូមប្រុងប្រយ័ត្នមុនពេលបើក!</i>",
            parse_mode="HTML"
        )
        return
    finally:
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass

    status = result.get("status")
    if status == "infected":
        dangerous = result.get("dangerous_files", [])
        preview = ", ".join(html.escape(name) for name in dangerous[:5])
        if len(dangerous) > 5:
            preview += f" (+{len(dangerous) - 5} more)"

        try:
            await message.delete()
        except Exception:
            pass

        warn_count = await db_instance.add_warning(
            user.id, chat.id, f"Malware Hidden Inside Archive: {file_name}"
        )
        escalation_note = await _apply_escalation(context, chat.id, user.id, warn_count)

        reply_msg = (
            f"🚨 <b>MALWARE HIDDEN INSIDE ARCHIVE!</b>\n"
            f"User {user_mention} sent archive <code>{html.escape(file_name)}</code> containing risky file(s):\n"
            f"• <code>{preview}</code>\n"
            f"The archive has been deleted immediately to protect members.\n"
            f"<b>Warning Count:</b> {warn_count}/3"
            f"{escalation_note}"
        )
        await chat.send_message(text=reply_msg, parse_mode="HTML")

        await log_moderation_event(
            context=context,
            user_id=user.id,
            username=user.username,
            chat_id=chat.id,
            action="Infected Archive Deleted",
            reason=f"Hidden dangerous file(s) inside {file_name}",
            message_text=", ".join(dangerous[:5])
        )
    elif status == "password_protected":
        await message.reply_text(
            f"🔒 <b>Caution:</b> ឯកសារ <code>{html.escape(file_name)}</code> មានជាប់ <b>Password</b> ដូច្នេះ Bot មិនអាចឆែកមើលខាងក្នុងបានទេ។\n"
            f"<i>សូមប្រុងប្រយ័ត្នមេរោគ! បើមិនស្គាល់ប្រភព កុំបើក run ឱ្យសោះ។</i>",
            parse_mode="HTML"
        )
    elif status in ("unsupported", "error"):
        await message.reply_text(
            f"⚠️ <b>Security Notice:</b> មិនអាចអានបញ្ជីឯកសារខាងក្នុង <code>{html.escape(file_name)}</code> បានទេ។\n"
            f"<i>សូមប្រាកដថាអ្នកស្គាល់ប្រភពឯកសារមុនពេលបើក!</i>",
            parse_mode="HTML"
        )
    # If status == "clean", silently allow the legitimate archive!


async def handle_badword_violation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles messages containing forbidden bad words (Khmer / English / Unicode)."""
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not user or not chat:
        return

    # Ignore bots and admins
    if user.is_bot or await is_admin(update, context, user.id):
        return

    # Check group settings
    settings = await db_instance.get_settings(chat.id)
    if not settings.get("badwords_filter", 1):
        return

    content_snippet = message.text or message.caption or "[Badword]"

    # 1. Delete message immediately
    try:
        await message.delete()
    except Exception:
        pass

    warn_count = await db_instance.add_warning(user.id, chat.id, "Forbidden Word / Profanity")
    user_mention = _format_user_mention(user.id, user.first_name)
    escalation_note = await _apply_escalation(context, chat.id, user.id, warn_count)

    reply_msg = (
        f"🤬 {user_mention}, please keep conversation respectful and family-friendly!\n"
        f"Your message was deleted due to forbidden language.\n"
        f"<b>Warning Count:</b> {warn_count}/3"
        f"{escalation_note}"
    )

    await chat.send_message(text=reply_msg, parse_mode="HTML")

    await log_moderation_event(
        context=context,
        user_id=user.id,
        username=user.username,
        chat_id=chat.id,
        action="Bad Word Deleted",
        reason="Forbidden Word Violation",
        message_text=content_snippet
    )


async def handle_flood_control(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Sliding Window Flood Protection.
    If a user sends >5 messages within 10 seconds, automatically delete spam and mute user for 10 minutes.
    """
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not user or not chat:
        return

    # Ignore bots and admins
    if user.is_bot or await is_admin(update, context, user.id):
        return

    # Check group settings
    settings = await db_instance.get_settings(chat.id)
    if not settings.get("flood_protection", 1):
        return

    now = time.time()
    user_id = user.id
    flood_key = (chat.id, user_id)

    # Add current timestamp to window
    timestamps = user_message_timestamps[flood_key]
    timestamps.append(now)

    # Filter out timestamps older than FLOOD_TIME_WINDOW (10 seconds)
    user_message_timestamps[flood_key] = [t for t in timestamps if now - t <= FLOOD_TIME_WINDOW]

    # Check message count
    if len(user_message_timestamps[flood_key]) >= FLOOD_MAX_MESSAGES:
        # Reset window to avoid repeating trigger instantly
        user_message_timestamps[flood_key].clear()

        # Delete the triggering message
        try:
            await message.delete()
        except Exception:
            pass

        # Mute user for 10 minutes (600 seconds)
        until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=FLOOD_MUTE_DURATION)
        try:
            await context.bot.restrict_chat_member(
                chat_id=chat.id,
                user_id=user_id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until
            )
        except Exception:
            pass

        user_mention = _format_user_mention(user.id, user.first_name)
        warning_text = (
            f"🌊 <b>FLOOD PROTECTION ACTIVATED!</b>\n"
            f"User {user_mention} sent too many messages in a short time (>5 msgs / 10s).\n"
            f"<b>Action:</b> Muted for 10 minutes."
        )

        await chat.send_message(text=warning_text, parse_mode="HTML")

        await log_moderation_event(
            context=context,
            user_id=user_id,
            username=user.username,
            chat_id=chat.id,
            action="Muted 10m (Flood)",
            reason=f"Flood Control (> {FLOOD_MAX_MESSAGES} msgs in {FLOOD_TIME_WINDOW}s)",
            message_text=message.text or ""
        )
