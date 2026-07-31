# 🛡️ Professional Telegram Moderation Bot (Python 3.13 + python-telegram-bot v22)

A production-grade, asynchronous Telegram group protection bot designed to shield your community from links, malicious file uploads, spam flooding, and profanity in Khmer, English, and Unicode.

---

## 🚀 Key Features

1. **🔗 Link Protection & Invite Blocker**
   - Automatically detects and deletes: `http://`, `https://`, `t.me/`, `telegram.me/`, `bit.ly`, `tinyurl`, Discord invites (`discord.gg`), WhatsApp invites (`wa.me/`), and external URL domain patterns.
   - Escalation Policy:
     - 1st offense ➔ Formal Warning message.
     - 2nd offense ➔ Mute for 30 minutes.
     - 3rd offense ➔ Permanent Ban.

2. **☣️ Dangerous File Protection**
   - Instantly deletes high-risk attachment uploads containing extensions:
     `.exe`, `.bat`, `.cmd`, `.scr`, `.com`, `.msi`, `.ps1`, `.vbs`, `.js`, `.jar`, `.apk`, `.iso`.
   - Sends security alert warning to user.

3. **🤬 Forbidden Words Filter (`badwords.json`)**
   - Dynamic regex matching supporting **Khmer**, **English**, and **Unicode** profanity.
   - Live runtime updates via `/addword` and `/removeword` commands without requiring bot restart.

4. **🌊 Sliding-Window Flood Control**
   - Detects users sending **>5 messages within 10 seconds**.
   - Deletes spam and automatically mutes offender for **10 minutes**.

5. **🔒 New Member Human Verification (Captcha)**
   - Sends an interactive welcome message requiring inline button click (`✅ ខ្ញុំមិនមែនជា Robot ទេ`).
   - Restricts message permissions for new joins.
   - Kicks / removes unverified users after **5 minutes** timeout.

6. **👑 Admin Controls & Commands**
   - `/admins` - View group administrators and custom titles.
   - `/settings` - Toggle moderation modules via interactive UI.
   - `/addword <word>` - Append new forbidden word/phrase.
   - `/removeword <word>` - Remove forbidden word/phrase.
   - `/warnings` - Check warnings count for a user.
   - `/mute [minutes]` - Mute specified user (default 30 mins).
   - `/unmute` - Unmute user and reset warnings.
   - `/ban [reason]` - Ban user from group.
   - `/unban` - Unban user.
   - `/help` - Show command usage manual.

7. **📊 Audit Logging & SQLite Database**
   - SQLite tables: `users`, `warnings`, `settings`, `logs`.
   - Daily file logging in `logs/moderator.log`.
   - Optional live notification forwarding to `LOG_CHAT_ID`.

---

## 🛠️ Project Structure

```
telegram-moderator/
│
├── bot.py                  # Main async bot application entry point
├── config.py               # Environment configuration & constants
├── badwords.json           # Forbidden words dictionary (Khmer, English, Unicode)
├── requirements.txt        # Python 3.13 dependencies
├── .env.example            # Environment variables template
├── Dockerfile              # Container definition
├── docker-compose.yml      # Multi-container orchestration
├── README.md               # Documentation & deployment guide
│
├── database/               # SQLite database layer
│   ├── __init__.py
│   └── db.py               # Async aiosqlite wrapper & schema initialization
│
├── filters/                # Message filters
│   ├── __init__.py
│   └── custom_filters.py   # Link, dangerous file & bad words filters
│
├── handlers/               # Handler modules
│   ├── __init__.py
│   ├── moderation.py       # Link, file, badword & flood protection handlers
│   ├── welcome.py          # New member captcha verification & 5m timeout
│   └── admin.py            # Admin commands & settings toggle UI
│
├── utils/                  # Utilities
│   ├── __init__.py
│   ├── admin_check.py      # Admin verification helpers
│   └── logger.py           # File, DB & Telegram channel logger
│
├── data/                   # SQLite database directory (moderator.db)
└── logs/                   # Log output directory (moderator.log)
```

---

## 💻 Deployment Instructions

### 1. Windows Setup (Python 3.13)

```cmd
:: 1. Clone repository & enter folder
cd telegram-moderator

:: 2. Create Python 3.13 virtual environment
python -m venv venv
venv\Scripts\activate

:: 3. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

:: 4. Setup environment variables
copy .env.example .env
:: Edit .env with your BOT_TOKEN from @BotFather

:: 5. Run the Bot
python bot.py
```

---

### 2. Ubuntu / Debian Linux Setup (Systemd Service)

```bash
# 1. Update system & install Python 3.13
sudo apt update && sudo apt install -y python3.13 python3.13-venv git

# 2. Clone repository
cd /opt
sudo git clone <your-repo-url> telegram-moderator
cd telegram-moderator

# 3. Create virtual environment & install requirements
sudo python3.13 -m venv venv
sudo ./venv/bin/pip install -r requirements.txt

# 4. Create .env file
sudo cp .env.example .env
sudo nano .env   # Enter BOT_TOKEN, OWNER_ID, LOG_CHAT_ID

# 5. Create Systemd Service for 24/7 background execution
sudo nano /etc/systemd/system/telegram-moderator.service
```

Paste the following systemd service configuration:
```ini
[Unit]
Description=Telegram Moderation Bot Service
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/telegram-moderator
ExecStart=/opt/telegram-moderator/venv/bin/python bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Enable and start the service:
```bash
sudo systemctl daemon-reload
sudo systemctl enable telegram-moderator
sudo systemctl start telegram-moderator

# Check live logs
sudo journalctl -u telegram-moderator -f
```

---

### 3. Docker & Docker Compose Setup

```bash
# 1. Copy environment template
cp .env.example .env
# Edit .env with your BOT_TOKEN

# 2. Build & Launch in detached mode
docker-compose up -d --build

# 3. View container logs
docker-compose logs -f
```

---

## ⚙️ Security & Best Practices

1. **Bot Admin Rights**: Ensure you grant your bot Administrator privileges in your Telegram Group:
   - Delete messages
   - Ban users
   - Restrict members
   - Pin messages
2. **Admin Immunity**: Bot will **NEVER** delete messages sent by administrators or creators.
3. **Bot Immunity**: Messages sent by other bots are safely ignored to prevent infinite loops.
