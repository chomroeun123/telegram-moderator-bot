"""
Custom Filter Definitions for python-telegram-bot v22.
Detects unauthorized links, dangerous file extensions, and forbidden bad words.
"""

import re
import json
import logging
from pathlib import Path
from typing import List, Set, Pattern
from telegram import Message
from telegram.ext.filters import MessageFilter
from config import BADWORDS_FILE, FORBIDDEN_EXTENSIONS, ARCHIVE_EXTENSIONS

logger = logging.getLogger(__name__)

# Regular Expression for Detecting URLs and Invites
URL_PATTERN = re.compile(
    r"(https?://\S+)"                           # http:// or https://
    r"|(t\.me/\S+)"                              # t.me/ links
    r"|(telegram\.me/\S+)"                       # telegram.me/ links
    r"|(bit\.ly/\S+)"                            # bit.ly short links
    r"|(tinyurl\.com/\S+)"                       # tinyurl short links
    r"|(discord\.(gg|com/invite)/\S+)"           # Discord invites
    r"|(wa\.me/\S+|chat\.whatsapp\.com/\S+)"     # WhatsApp invites
    r"|([a-zA-Z0-9-]+\.(com|net|org|io|me|app|link|xyz|tk|ml|top)\b)", # General domain extensions
    re.IGNORECASE
)


class LinkFilter(MessageFilter):
    """Filter that matches any message containing forbidden links or invites."""

    def filter(self, message: Message) -> bool:
        if not message.text and not message.caption:
            return False

        content = (message.text or "") + " " + (message.caption or "")

        # Also check Telegram Entities for URLs or Text Links
        if message.entities or message.caption_entities:
            all_entities = (message.entities or ()) + (message.caption_entities or ())
            for entity in all_entities:
                if entity.type in ("url", "text_link"):
                    return True

        return bool(URL_PATTERN.search(content))


class DangerousFileFilter(MessageFilter):
    """Filter that matches document attachments with dangerous file extensions."""

    def filter(self, message: Message) -> bool:
        if not message.document:
            return False

        file_name = message.document.file_name or ""
        ext = Path(file_name).suffix.lower()

        return ext in FORBIDDEN_EXTENSIONS


class ForbiddenWordsFilter(MessageFilter):
    """Dynamic Filter that matches text containing words from badwords.json (Khmer/English/Unicode)."""

    def __init__(self, badwords_path: Path = BADWORDS_FILE):
        super().__init__()
        self.badwords_path = badwords_path
        self._bad_words: Set[str] = set()
        self._ascii_patterns: List[Pattern[str]] = []
        self._unicode_words: Set[str] = set()
        self.reload_words()

    def reload_words(self) -> None:
        """Loads or reloads bad words from JSON file."""
        if not self.badwords_path.exists():
            logger.warning(f"Bad words file {self.badwords_path} not found.")
            self._bad_words = set()
            self._ascii_patterns = []
            self._unicode_words = set()
            return

        try:
            with open(self.badwords_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                words = data.get("bad_words", [])
                self._bad_words = {w.strip().lower() for w in words if w.strip()}

            ascii_patterns: List[Pattern[str]] = []
            unicode_words: Set[str] = set()
            for word in self._bad_words:
                # Use word boundaries for plain ASCII words/phrases to reduce false positives
                if word.isascii() and re.match(r"^[a-z0-9\s]+$", word):
                    ascii_patterns.append(re.compile(r"\b" + re.escape(word) + r"\b", re.IGNORECASE))
                else:
                    unicode_words.add(word)

            self._ascii_patterns = ascii_patterns
            self._unicode_words = unicode_words
            logger.info(f"Loaded {len(self._bad_words)} bad words into memory.")
        except Exception as e:
            logger.error(f"Failed to load bad words: {e}")

    def filter(self, message: Message) -> bool:
        if not message.text and not message.caption:
            return False

        text = (message.text or "") + " " + (message.caption or "")
        text_lower = text.lower()

        for pattern in self._ascii_patterns:
            if pattern.search(text):
                return True

        for word in self._unicode_words:
            if word in text_lower:
                return True

        return False


class ArchiveFileFilter(MessageFilter):
    """Filter that matches archive attachments (.zip, .rar, .7z, .tar, .gz) for smart scanning."""

    def filter(self, message: Message) -> bool:
        if not message.document:
            return False

        file_name = message.document.file_name or ""
        ext = Path(file_name).suffix.lower()

        return ext in ARCHIVE_EXTENSIONS


# Singleton Filter Instances
IS_LINK = LinkFilter()
IS_DANGEROUS_FILE = DangerousFileFilter()
IS_ARCHIVE_FILE = ArchiveFileFilter()
IS_BADWORD = ForbiddenWordsFilter()
