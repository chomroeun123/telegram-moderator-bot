"""
SQLite Database Management Module using aiosqlite.
Manages persistent storage for users, warnings, group settings, and audit logs.
"""

import aiosqlite
import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
from config import DATABASE_PATH

class Database:
    """Async SQLite Database Wrapper for Telegram Moderator Bot."""

    def __init__(self, db_path: Path = DATABASE_PATH):
        self.db_path = str(db_path)

    async def init_db(self) -> None:
        """Creates tables if they do not exist."""
        async with aiosqlite.connect(self.db_path) as db:
            # Users table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_verified INTEGER DEFAULT 1,
                    is_muted INTEGER DEFAULT 0,
                    muted_until TIMESTAMP,
                    is_banned INTEGER DEFAULT 0
                )
            """)

            # Warnings table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS warnings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    chat_id INTEGER,
                    reason TEXT,
                    warn_count INTEGER DEFAULT 1,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, chat_id)
                )
            """)

            # Settings table (per chat group)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    chat_id INTEGER PRIMARY KEY,
                    link_protection INTEGER DEFAULT 1,
                    file_protection INTEGER DEFAULT 1,
                    badwords_filter INTEGER DEFAULT 1,
                    flood_protection INTEGER DEFAULT 1,
                    captcha_enabled INTEGER DEFAULT 1,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Audit logs table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    username TEXT,
                    chat_id INTEGER,
                    action TEXT,
                    reason TEXT,
                    message_text TEXT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            await db.commit()

    # --- User Operations ---

    async def add_or_update_user(self, user_id: int, username: Optional[str], first_name: str, is_verified: int = 1) -> None:
        """Inserts or updates a Telegram user record."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                INSERT INTO users (user_id, username, first_name, is_verified)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name,
                    is_verified = CASE WHEN users.is_verified = 1 THEN 1 ELSE excluded.is_verified END
            """, (user_id, username, first_name, is_verified))
            await db.commit()

    async def set_verification(self, user_id: int, verified: bool) -> None:
        """Sets verification status of a user."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE users SET is_verified = ? WHERE user_id = ?",
                (1 if verified else 0, user_id)
            )
            await db.commit()

    async def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Retrieves user information by ID."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cursor:
                row = await cursor.fetchone()
                return dict(row) if row else None

    # --- Warning Operations ---

    async def add_warning(self, user_id: int, chat_id: int, reason: str) -> int:
        """Adds or increments warnings for a user in a chat. Returns updated warning count."""
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT warn_count FROM warnings WHERE user_id = ? AND chat_id = ?",
                (user_id, chat_id)
            ) as cursor:
                row = await cursor.fetchone()

            if row:
                new_count = row[0] + 1
                await db.execute("""
                    UPDATE warnings SET warn_count = ?, reason = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ? AND chat_id = ?
                """, (new_count, reason, user_id, chat_id))
            else:
                new_count = 1
                await db.execute("""
                    INSERT INTO warnings (user_id, chat_id, reason, warn_count)
                    VALUES (?, ?, ?, 1)
                """, (user_id, chat_id, reason))

            await db.commit()
            return new_count

    async def get_warnings(self, user_id: int, chat_id: int) -> int:
        """Returns the current warning count for a user in a chat."""
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT warn_count FROM warnings WHERE user_id = ? AND chat_id = ?",
                (user_id, chat_id)
            ) as cursor:
                row = await cursor.fetchone()
                return row[0] if row else 0

    async def reset_warnings(self, user_id: int, chat_id: int) -> None:
        """Resets warning count for a user in a chat."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "DELETE FROM warnings WHERE user_id = ? AND chat_id = ?",
                (user_id, chat_id)
            )
            await db.commit()

    # --- Group Settings Operations ---

    async def get_settings(self, chat_id: int) -> Dict[str, Any]:
        """Gets settings for a specific chat, initializing default if absent."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM settings WHERE chat_id = ?", (chat_id,)) as cursor:
                row = await cursor.fetchone()
                if row:
                    return dict(row)

            # Insert defaults
            default_settings = {
                "chat_id": chat_id,
                "link_protection": 1,
                "file_protection": 1,
                "badwords_filter": 1,
                "flood_protection": 1,
                "captcha_enabled": 1
            }
            await db.execute("""
                INSERT INTO settings (chat_id, link_protection, file_protection, badwords_filter, flood_protection, captcha_enabled)
                VALUES (?, 1, 1, 1, 1, 1)
            """, (chat_id,))
            await db.commit()
            return default_settings

    async def update_setting(self, chat_id: int, key: str, value: int) -> None:
        """Updates a specific group setting."""
        allowed_keys = {"link_protection", "file_protection", "badwords_filter", "flood_protection", "captcha_enabled"}
        if key not in allowed_keys:
            raise ValueError(f"Invalid setting key: {key}")

        async with aiosqlite.connect(self.db_path) as db:
            # Ensure row exists without opening a nested connection
            await db.execute("""
                INSERT OR IGNORE INTO settings (chat_id, link_protection, file_protection, badwords_filter, flood_protection, captcha_enabled)
                VALUES (?, 1, 1, 1, 1, 1)
            """, (chat_id,))
            await db.execute(f"UPDATE settings SET {key} = ?, updated_at = CURRENT_TIMESTAMP WHERE chat_id = ?", (value, chat_id))
            await db.commit()

    # --- Audit Log Operations ---

    async def add_log(self, user_id: int, username: Optional[str], chat_id: int, action: str, reason: str, message_text: str = "") -> None:
        """Inserts a structured moderation log entry into database."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                INSERT INTO logs (user_id, username, chat_id, action, reason, message_text)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, username or "N/A", chat_id, action, reason, message_text))
            await db.commit()

    async def get_recent_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieves recent audit logs."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,)) as cursor:
                rows = await cursor.fetchall()
                return [dict(r) for r in rows]

# Global database instance singleton
db_instance = Database()
