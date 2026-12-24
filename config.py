"""
Configuration Module for Telegram Moderation Bot.
Handles environment variables loading, validation, and constants.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Base Directory
BASE_DIR = Path(__file__).resolve().parent

# Load .env file
load_dotenv(BASE_DIR / ".env")

# Telegram Bot Token
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")

# Bot Owner User ID (numeric Telegram user ID)
OWNER_ID_RAW = os.getenv("OWNER_ID", "0")
OWNER_ID: int = int(OWNER_ID_RAW) if OWNER_ID_RAW.isdigit() else 0

# Channel / Group Chat ID for audit logs
LOG_CHAT_ID_RAW = os.getenv("LOG_CHAT_ID", "0")
LOG_CHAT_ID: int = int(LOG_CHAT_ID_RAW) if LOG_CHAT_ID_RAW.lstrip("-").isdigit() else 0

# File Paths
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
BADWORDS_FILE = BASE_DIR / "badwords.json"
DATABASE_PATH = DATA_DIR / "moderator.db"

# Ensure required directories exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Protection Settings
FORBIDDEN_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".scr", ".com", ".msi",
    ".ps1", ".vbs", ".vbe", ".js", ".jse", ".jar",
    ".apk", ".iso", ".lnk", ".hta", ".dll", ".reg",
    ".pif", ".wsf", ".chm", ".docm", ".xlsm", ".pptm"
}

# Archive Extensions (inspected internally instead of blindly blocked)
ARCHIVE_EXTENSIONS = {
    ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz"
}

# Telegram Bot API file download limit (20 MB)
MAX_ARCHIVE_SCAN_BYTES: int = 20 * 1024 * 1024

# Flood Control Configuration
FLOOD_MAX_MESSAGES: int = 5       # Max allowed messages
FLOOD_TIME_WINDOW: int = 10       # Within seconds
FLOOD_MUTE_DURATION: int = 600    # Mute duration in seconds (10 minutes)

# Captcha Verification Timeout
CAPTCHA_TIMEOUT_SECONDS: int = 300  # 5 minutes

# Default Warning Escalation Policy
WARN_MUTE_THRESHOLD: int = 2     # 2nd offense -> Mute 30 mins
WARN_BAN_THRESHOLD: int = 3      # 3rd offense -> Ban

WARN_MUTE_DURATION: int = 1800   # 30 minutes in seconds


def validate_config() -> None:
    """Validates required environment variables."""
    if not BOT_TOKEN:
        print("[WARNING] BOT_TOKEN is empty! Please set it in .env file.")
