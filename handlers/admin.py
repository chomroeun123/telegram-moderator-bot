"""
Admin Command Handlers.
Implements administrative commands for Telegram group moderators:
/admins, /settings, /addword, /removeword, /warnings, /mute, /unmute, /ban, /unban, /help.
Strictly restricted to Telegram Administrators and Bot Owners.
"""

import html
import json
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ChatPermissions
from telegram.ext import ContextTypes
from config import BADWORDS_FILE
from database.db import db_instance
from utils.admin_check import is_admin, get_target_user_from_update
from utils.logger import log_moderation_event
from filters.custom_filters import IS_BADWORD


async def command_admins(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Lists group administrators and custom titles."""
    if not update.effective_chat:
        return

    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Permission Denied: Only group administrators can use this command.")
        return

    try:
        administrators = await context.bot.get_chat_administrators(update.effective_chat.id)
        msg_lines = [f"🛡️ <b>Administrators of {html.escape(update.effective_chat.title or 'Group')}:</b>\n"]

        for admin in administrators:
            user = admin.user
            title = admin.custom_title or ("Owner" if admin.status == "creator" else "Admin")
            status_icon = "👑" if admin.status == "creator" else "⭐️"
            msg_lines.append(f"{status_icon} <b>{html.escape(user.first_name or 'User')}</b> (@{html.escape(user.username or 'N/A')}) - <i>{html.escape(title)}</i>")

        await update.effective_message.reply_text("\n".join(msg_lines), parse_mode="HTML")
    except Exception as e:
        await update.effective_message.reply_text(f"❌ Failed to fetch administrators: {e}")


async def command_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Displays interactive group moderation settings menu."""
    if not update.effective_chat:
        return

    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Permission Denied: Only group administrators can manage settings.")
        return

    chat_id = update.effective_chat.id
    settings = await db_instance.get_settings(chat_id)

    # Build inline toggle buttons
    keyboard = [
        [
            InlineKeyboardButton(
                f"Link Protection: {'✅ ON' if settings.get('link_protection') else '❌ OFF'}",
                callback_data="toggle_setting_link_protection"
            )
        ],
        [
            InlineKeyboardButton(
                f"Dangerous File Protection: {'✅ ON' if settings.get('file_protection') else '❌ OFF'}",
                callback_data="toggle_setting_file_protection"
            )
        ],
        [
            InlineKeyboardButton(
                f"Forbidden Words Filter: {'✅ ON' if settings.get('badwords_filter') else '❌ OFF'}",
                callback_data="toggle_setting_badwords_filter"
            )
        ],
        [
            InlineKeyboardButton(
                f"Flood Control (5 msg / 10s): {'✅ ON' if settings.get('flood_protection') else '❌ OFF'}",
                callback_data="toggle_setting_flood_protection"
            )
        ],
        [
            InlineKeyboardButton(
                f"New Member Verification: {'✅ ON' if settings.get('captcha_enabled') else '❌ OFF'}",
                callback_data="toggle_setting_captcha_enabled"
            )
        ]
    ]

    markup = InlineKeyboardMarkup(keyboard)
    text = (
        f"⚙️ <b>Group Moderation Settings</b>\n\n"
        f"Click any feature below to toggle protection on or off for <b>{html.escape(update.effective_chat.title or 'Group')}</b>:"
    )

    await update.effective_message.reply_text(text=text, reply_markup=markup, parse_mode="HTML")


async def handle_settings_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles inline button clicks in settings menu."""
    query = update.callback_query
    if not query or not query.data or not query.effective_chat:
        return

    if not await is_admin(update, context):
        await query.answer("❌ Admin access required.", show_alert=True)
        return

    key = query.data.replace("toggle_setting_", "")
    chat_id = query.effective_chat.id

    settings = await db_instance.get_settings(chat_id)
    current_val = settings.get(key, 1)
    new_val = 0 if current_val == 1 else 1

    await db_instance.update_setting(chat_id, key, new_val)
    updated_settings = await db_instance.get_settings(chat_id)

    # Update inline keyboard UI
    keyboard = [
        [
            InlineKeyboardButton(
                f"Link Protection: {'✅ ON' if updated_settings.get('link_protection') else '❌ OFF'}",
                callback_data="toggle_setting_link_protection"
            )
        ],
        [
            InlineKeyboardButton(
                f"Dangerous File Protection: {'✅ ON' if updated_settings.get('file_protection') else '❌ OFF'}",
                callback_data="toggle_setting_file_protection"
            )
        ],
        [
            InlineKeyboardButton(
                f"Forbidden Words Filter: {'✅ ON' if updated_settings.get('badwords_filter') else '❌ OFF'}",
                callback_data="toggle_setting_badwords_filter"
            )
        ],
        [
            InlineKeyboardButton(
                f"Flood Control (5 msg / 10s): {'✅ ON' if updated_settings.get('flood_protection') else '❌ OFF'}",
                callback_data="toggle_setting_flood_protection"
            )
        ],
        [
            InlineKeyboardButton(
                f"New Member Verification: {'✅ ON' if updated_settings.get('captcha_enabled') else '❌ OFF'}",
                callback_data="toggle_setting_captcha_enabled"
            )
        ]
    ]

    await query.answer(f"Setting updated: {key.replace('_', ' ').title()} -> {'ON' if new_val else 'OFF'}")
    try:
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(keyboard))
    except Exception:
        pass


async def command_addword(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Adds a new forbidden word to badwords.json (Khmer / English / Unicode)."""
    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Admin access required.")
        return

    if not context.args:
        await update.effective_message.reply_text("Usage: `/addword <word_or_phrase>`\nExample: `/addword អា`", parse_mode="Markdown")
        return

    word = " ".join(context.args).strip().lower()

    try:
        data = {"bad_words": []}
        if BADWORDS_FILE.exists():
            with open(BADWORDS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)

        words = data.get("bad_words", [])
        if word in [w.lower() for w in words]:
            await update.effective_message.reply_text(f"⚠️ Word `{word}` is already in the forbidden words list.", parse_mode="Markdown")
            return

        words.append(word)
        data["bad_words"] = words

        with open(BADWORDS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        # Reload filter in memory
        IS_BADWORD.reload_words()

        await update.effective_message.reply_text(f"✅ Forbidden word `{word}` added successfully!", parse_mode="Markdown")
    except Exception as e:
        await update.effective_message.reply_text(f"❌ Failed to update bad words: {e}")


async def command_removeword(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Removes a forbidden word from badwords.json."""
    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Admin access required.")
        return

    if not context.args:
        await update.effective_message.reply_text("Usage: `/removeword <word_or_phrase>`", parse_mode="Markdown")
        return

    word = " ".join(context.args).strip().lower()

    try:
        if not BADWORDS_FILE.exists():
            await update.effective_message.reply_text("❌ badwords.json does not exist.")
            return

        with open(BADWORDS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        words = data.get("bad_words", [])
        filtered_words = [w for w in words if w.lower() != word]

        if len(words) == len(filtered_words):
            await update.effective_message.reply_text(f"⚠️ Word `{word}` was not found in forbidden list.", parse_mode="Markdown")
            return

        data["bad_words"] = filtered_words

        with open(BADWORDS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        IS_BADWORD.reload_words()

        await update.effective_message.reply_text(f"✅ Word `{word}` removed from forbidden words list.", parse_mode="Markdown")
    except Exception as e:
        await update.effective_message.reply_text(f"❌ Error: {e}")


async def command_warnings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Displays warning statistics for a user."""
    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Admin access required.")
        return

    target_user, err = await get_target_user_from_update(update, context)
    if err or not target_user:
        await update.effective_message.reply_text(err or "Please reply to a user message.")
        return

    chat_id = update.effective_chat.id
    warn_count = await db_instance.get_warnings(target_user.id, chat_id)

    await update.effective_message.reply_text(
        f"📊 <b>Warning Status for {html.escape(target_user.first_name or 'User')}</b> (<code>{target_user.id}</code>):\n"
        f"<b>Current Warnings:</b> {warn_count} / 3\n"
        f"<i>Use <code>/unmute</code> or clear warnings to reset user standing.</i>",
        parse_mode="HTML"
    )


async def command_mute(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mutes a user for specified minutes (default 30 mins)."""
    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Admin access required.")
        return

    target_user, err = await get_target_user_from_update(update, context)
    if err or not target_user:
        await update.effective_message.reply_text(err)
        return

    # Mute duration argument (default 30 mins)
    minutes = 30
    if len(context.args) > 1 and context.args[1].isdigit():
        minutes = int(context.args[1])
    elif len(context.args) == 1 and context.args[0].isdigit():
        minutes = int(context.args[0])

    import datetime
    until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=minutes)

    try:
        await context.bot.restrict_chat_member(
            chat_id=update.effective_chat.id,
            user_id=target_user.id,
            permissions=ChatPermissions(can_send_messages=False),
            until_date=until
        )

        user_mention = f"<a href='tg://user?id={target_user.id}'>{html.escape(target_user.first_name or 'User')}</a>"
        await update.effective_message.reply_text(
            f"🔇 {user_mention} has been <b>muted for {minutes} minutes</b> by administrator.",
            parse_mode="HTML"
        )

        await log_moderation_event(
            context=context,
            user_id=target_user.id,
            username=target_user.username,
            chat_id=update.effective_chat.id,
            action=f"Muted {minutes}m",
            reason=f"Manual Admin Command (/mute {minutes}m)"
        )
    except Exception as e:
        await update.effective_message.reply_text(f"❌ Failed to mute user: {e}")


async def command_unmute(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Unmutes a muted user and restores messaging privileges."""
    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Admin access required.")
        return

    target_user, err = await get_target_user_from_update(update, context)
    if err or not target_user:
        await update.effective_message.reply_text(err)
        return

    try:
        await context.bot.restrict_chat_member(
            chat_id=update.effective_chat.id,
            user_id=target_user.id,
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

        await db_instance.reset_warnings(target_user.id, update.effective_chat.id)

        user_mention = f"<a href='tg://user?id={target_user.id}'>{html.escape(target_user.first_name or 'User')}</a>"
        await update.effective_message.reply_text(
            f"🔊 {user_mention} has been <b>unmuted</b>. Warnings reset to 0.",
            parse_mode="HTML"
        )

        await log_moderation_event(
            context=context,
            user_id=target_user.id,
            username=target_user.username,
            chat_id=update.effective_chat.id,
            action="Unmuted",
            reason="Manual Admin Command (/unmute)"
        )
    except Exception as e:
        await update.effective_message.reply_text(f"❌ Failed to unmute user: {e}")


async def command_ban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Bans a user from the group."""
    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Admin access required.")
        return

    target_user, err = await get_target_user_from_update(update, context)
    if err or not target_user:
        await update.effective_message.reply_text(err)
        return

    reason = " ".join(context.args[1:]) if len(context.args) > 1 else "Violation of group rules"

    try:
        await context.bot.ban_chat_member(chat_id=update.effective_chat.id, user_id=target_user.id)
        user_mention = f"<a href='tg://user?id={target_user.id}'>{html.escape(target_user.first_name or 'User')}</a>"

        await update.effective_message.reply_text(
            f"🚫 {user_mention} has been <b>banned</b> from the group.\n<b>Reason:</b> {html.escape(reason)}",
            parse_mode="HTML"
        )

        await log_moderation_event(
            context=context,
            user_id=target_user.id,
            username=target_user.username,
            chat_id=update.effective_chat.id,
            action="Banned",
            reason=f"Manual Admin Command (/ban) - {reason}"
        )
    except Exception as e:
        await update.effective_message.reply_text(f"❌ Failed to ban user: {e}")


async def command_unban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Unbans a previously banned user."""
    if not await is_admin(update, context):
        await update.effective_message.reply_text("❌ Admin access required.")
        return

    target_user, err = await get_target_user_from_update(update, context)
    if err or not target_user:
        await update.effective_message.reply_text(err)
        return

    try:
        await context.bot.unban_chat_member(chat_id=update.effective_chat.id, user_id=target_user.id, only_if_banned=True)
        user_mention = f"<a href='tg://user?id={target_user.id}'>{html.escape(target_user.first_name or 'User')}</a>"

        await update.effective_message.reply_text(
            f"✅ {user_mention} has been <b>unbanned</b> and may now rejoin the group.",
            parse_mode="HTML"
        )

        await log_moderation_event(
            context=context,
            user_id=target_user.id,
            username=target_user.username,
            chat_id=update.effective_chat.id,
            action="Unbanned",
            reason="Manual Admin Command (/unban)"
        )
    except Exception as e:
        await update.effective_message.reply_text(f"❌ Failed to unban user: {e}")


async def command_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Displays user and administrator command guide."""
    help_text = (
        f"🤖 <b>Telegram Moderation Bot Guide</b>\n\n"
        f"<b>Automated Safeguards:</b>\n"
        f"• <b>Link Protection:</b> Deletes http/https/t.me/invite links. 1st=Warn, 2nd=Mute 30m, 3rd=Ban.\n"
        f"• <b>Dangerous Files:</b> Immediate deletion of .exe, .bat, .apk, .vbs, .iso, etc.\n"
        f"• <b>Forbidden Words:</b> Filter Khmer, English, and Unicode profanity.\n"
        f"• <b>Flood Protection:</b> Max 5 messages per 10s. Triggers 10-minute mute.\n"
        f"• <b>New Member Captcha:</b> 5-minute human verification timeout.\n\n"
        f"<b>Admin Commands:</b>\n"
        f"• <code>/admins</code> - List group administrators\n"
        f"• <code>/settings</code> - Toggle protection rules\n"
        f"• <code>/addword &lt;word&gt;</code> - Add word to badwords.json\n"
        f"• <code>/removeword &lt;word&gt;</code> - Remove word from badwords.json\n"
        f"• <code>/warnings</code> - View user warning status\n"
        f"• <code>/mute [minutes]</code> - Mute user (reply to message)\n"
        f"• <code>/unmute</code> - Unmute user &amp; reset warnings\n"
        f"• <code>/ban [reason]</code> - Ban user from group\n"
        f"• <code>/unban</code> - Unban user\n"
        f"• <code>/help</code> - Show this guide"
    )

    await update.effective_message.reply_text(help_text, parse_mode="HTML")
