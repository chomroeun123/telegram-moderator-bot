"""
New Member Captcha & Verification Handler.
Welcomes new group members and enforces human verification within 5 minutes.
Automatically restricts/removes members who fail verification.
"""

import asyncio
import datetime
import html
from typing import Dict
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ChatPermissions
from telegram.ext import ContextTypes
from config import CAPTCHA_TIMEOUT_SECONDS
from database.db import db_instance
from utils.logger import log_moderation_event

# Active pending verifications: (chat_id, user_id) -> message_id
pending_captcha_tasks: Dict[str, asyncio.Task] = {}


async def handle_new_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Triggered when new members join the Telegram group."""
    message = update.effective_message
    chat = update.effective_chat

    if not message or not chat or not message.new_chat_members:
        return

    settings = await db_instance.get_settings(chat.id)
    captcha_enabled = settings.get("captcha_enabled", 1)

    for new_user in message.new_chat_members:
        # Ignore bot joins
        if new_user.is_bot:
            continue

        # Register unverified user in DB
        await db_instance.add_or_update_user(
            user_id=new_user.id,
            username=new_user.username,
            first_name=new_user.first_name,
            is_verified=0 if captcha_enabled else 1
        )

        user_mention = f"<a href='tg://user?id={new_user.id}'>{html.escape(new_user.first_name or 'User')}</a>"

        if not captcha_enabled:
            welcome_text = (
                f"👋 <b>Welcome to the group, {user_mention}!</b>\n\n"
                f"Please make sure to follow group rules and keep discussions civil."
            )
            await chat.send_message(text=welcome_text, parse_mode="HTML")
            continue

        # 1. Restrict new member until verified
        try:
            await context.bot.restrict_chat_member(
                chat_id=chat.id,
                user_id=new_user.id,
                permissions=ChatPermissions(can_send_messages=False)
            )
        except Exception:
            pass

        # 2. Build verification inline button
        keyboard = [
            [
                InlineKeyboardButton(
                    "✅ ខ្ញុំមិនមែនជា Robot ទេ (Verify Human)",
                    callback_data=f"verify_captcha_{new_user.id}"
                )
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        welcome_text = (
            f"👋 <b>Welcome {user_mention}!</b>\n\n"
            f"🔒 <b>Human Verification Required:</b>\n"
            f"Please press the button below within <b>5 minutes</b> to get write access.\n"
            f"<i>Failure to verify will lead to automatic removal.</i>"
        )

        sent_msg = await chat.send_message(
            text=welcome_text,
            reply_markup=reply_markup,
            parse_mode="HTML"
        )

        # 3. Schedule 5-minute timeout auto-remove task
        task_key = f"{chat.id}_{new_user.id}"
        
        # Cancel any existing task for this user
        if task_key in pending_captcha_tasks and not pending_captcha_tasks[task_key].done():
            pending_captcha_tasks[task_key].cancel()

        timeout_task = asyncio.create_task(
            _captcha_timeout_checker(
                context=context,
                chat_id=chat.id,
                user_id=new_user.id,
                user_name=new_user.first_name,
                username=new_user.username,
                welcome_message_id=sent_msg.message_id
            )
        )
        pending_captcha_tasks[task_key] = timeout_task


async def handle_verification_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Callback query handler when user presses the verification button."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return

    data = query.data
    clicker_user = query.from_user

    if not data.startswith("verify_captcha_"):
        return

    target_user_id = int(data.split("verify_captcha_")[1])

    # Ensure only the target new member can click their button
    if clicker_user.id != target_user_id:
        await query.answer("❌ This verification button is not for you!", show_alert=True)
        return

    chat = update.effective_chat
    if not chat:
        return

    # Cancel pending timeout task
    task_key = f"{chat.id}_{clicker_user.id}"
    if task_key in pending_captcha_tasks and not pending_captcha_tasks[task_key].done():
        pending_captcha_tasks[task_key].cancel()
        del pending_captcha_tasks[task_key]

    # Grant write permissions back
    try:
        await context.bot.restrict_chat_member(
            chat_id=chat.id,
            user_id=clicker_user.id,
            permissions=ChatPermissions(
                can_send_messages=True,
                can_send_audios=True,
                can_send_documents=True,
                can_send_photos=True,
                can_send_videos=True,
                can_send_video_notes=True,
                can_send_voice_notes=True,
                can_send_polls=True,
                can_send_other_messages=True,
                can_add_web_page_previews=True
            )
        )
    except Exception as e:
        pass

    # Mark user as verified in database
    await db_instance.set_verification(clicker_user.id, True)

    # Edit verification message
    await query.answer("✅ Verification Successful! Welcome to the group.", show_alert=True)
    try:
        await query.edit_message_text(
            text=f"✅ <b>Verification Completed!</b>\nWelcome <a href='tg://user?id={clicker_user.id}'>{html.escape(clicker_user.first_name or 'User')}</a>, you may now send messages.",
            parse_mode="HTML"
        )
    except Exception:
        pass

    await log_moderation_event(
        context=context,
        user_id=clicker_user.id,
        username=clicker_user.username,
        chat_id=chat.id,
        action="Captcha Passed",
        reason="Verified Human via Inline Button"
    )


async def _captcha_timeout_checker(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int,
    user_name: str,
    username: str,
    welcome_message_id: int
) -> None:
    """Background task sleeping for 5 minutes; kicks unverified user if deadline expires."""
    try:
        await asyncio.sleep(CAPTCHA_TIMEOUT_SECONDS)

        # Check DB verification status
        user = await db_instance.get_user(user_id)
        if user and user.get("is_verified") == 1:
            return  # Already verified

        # Kick / unban to remove unverified user from group
        try:
            await context.bot.ban_chat_member(chat_id=chat_id, user_id=user_id)
            await context.bot.unban_chat_member(chat_id=chat_id, user_id=user_id)  # allows re-joining
        except Exception:
            pass

        # Delete original welcome captcha message
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=welcome_message_id)
        except Exception:
            pass

        # Send alert
        alert_msg = f"⏳ User <b>{html.escape(user_name or 'User')}</b> failed human verification within 5 minutes and was automatically removed."
        await context.bot.send_message(chat_id=chat_id, text=alert_msg, parse_mode="HTML")

        await log_moderation_event(
            context=context,
            user_id=user_id,
            username=username,
            chat_id=chat_id,
            action="Kicked (Captcha Timeout)",
            reason="Failed verification within 5 minutes"
        )
    except asyncio.CancelledError:
        pass
