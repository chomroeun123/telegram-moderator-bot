"""
Lightweight Web Dashboard & Health Check Server for SentinelBot.
Uses Python standard library (zero extra dependencies) and runs in a background daemon thread.
Provides:
  - GET /health         (public health check for Render Free Web Service / UptimeRobot)
  - GET /               (modern dark-mode Moderation Dashboard UI)
  - GET /api/overview   (stats, logs, warnings, settings, bad words)
  - POST /api/settings  (toggle group protection settings)
  - POST /api/badwords  (add or remove forbidden words live)
"""

import base64
import html
import json
import logging
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from config import BADWORDS_FILE, DATABASE_PATH
from filters.custom_filters import IS_BADWORD

logger = logging.getLogger("Dashboard")

START_TIME = time.time()
BOT_INFO: Dict[str, Any] = {"username": "unknown", "id": None, "first_name": "SentinelBot"}
ALLOWED_SETTING_KEYS = {
    "link_protection",
    "file_protection",
    "badwords_filter",
    "flood_protection",
    "captcha_enabled",
}
_badwords_lock = threading.Lock()


def set_bot_info(username: Optional[str], bot_id: Optional[int], first_name: Optional[str]) -> None:
    BOT_INFO["username"] = username or "unknown"
    BOT_INFO["id"] = bot_id
    BOT_INFO["first_name"] = first_name or "SentinelBot"


def _db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DATABASE_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _load_overview() -> Dict[str, Any]:
    stats = {
        "total_actions": 0,
        "muted_or_banned": 0,
        "deleted_violations": 0,
        "active_groups": 0,
        "tracked_users": 0,
        "badwords_count": 0,
        "uptime_seconds": int(time.time() - START_TIME),
    }
    logs: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    settings: List[Dict[str, Any]] = []

    if DATABASE_PATH.exists():
        try:
            with _db_connect() as conn:
                cur = conn.execute("SELECT COUNT(*) FROM logs")
                stats["total_actions"] = cur.fetchone()[0]

                cur = conn.execute(
                    "SELECT COUNT(*) FROM logs WHERE lower(action) LIKE '%mute%' OR lower(action) LIKE '%ban%' OR lower(action) LIKE '%kick%'"
                )
                stats["muted_or_banned"] = cur.fetchone()[0]

                cur = conn.execute(
                    "SELECT COUNT(*) FROM logs WHERE lower(action) LIKE '%delete%' OR lower(action) LIKE '%warning%'"
                )
                stats["deleted_violations"] = cur.fetchone()[0]

                cur = conn.execute("SELECT COUNT(*) FROM settings")
                stats["active_groups"] = cur.fetchone()[0]

                cur = conn.execute("SELECT COUNT(*) FROM users")
                stats["tracked_users"] = cur.fetchone()[0]

                cur = conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 60")
                logs = [dict(r) for r in cur.fetchall()]

                cur = conn.execute(
                    "SELECT * FROM warnings ORDER BY warn_count DESC, updated_at DESC LIMIT 30"
                )
                warnings = [dict(r) for r in cur.fetchall()]

                cur = conn.execute("SELECT * FROM settings ORDER BY chat_id ASC")
                settings = [dict(r) for r in cur.fetchall()]
        except Exception as e:
            logger.error(f"Dashboard DB read error: {e}")

    badwords = _read_badwords()
    stats["badwords_count"] = len(badwords)

    return {
        "bot": BOT_INFO,
        "stats": stats,
        "logs": logs,
        "warnings": warnings,
        "settings": settings,
        "badwords": badwords,
        "auth_enabled": bool(os.getenv("DASHBOARD_PASSWORD", "").strip()),
    }


def _read_badwords() -> List[str]:
    if not BADWORDS_FILE.exists():
        return []
    try:
        with open(BADWORDS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return [str(w).strip() for w in data.get("bad_words", []) if str(w).strip()]
    except Exception as e:
        logger.error(f"Dashboard badwords read error: {e}")
        return []


def _mutate_badwords(action: str, word: str) -> Dict[str, Any]:
    word = word.strip().lower()
    if not word:
        return {"ok": False, "error": "Word cannot be empty."}

    with _badwords_lock:
        data: Dict[str, Any] = {
            "description": "Forbidden words list for Telegram Moderation Bot (Khmer, English, Unicode)",
            "bad_words": [],
        }
        if BADWORDS_FILE.exists():
            with open(BADWORDS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)

        words = [str(w).strip() for w in data.get("bad_words", []) if str(w).strip()]
        if action == "add":
            if any(w.lower() == word for w in words):
                return {"ok": False, "error": f"'{word}' is already in the list."}
            words.append(word)
        elif action == "remove":
            new_words = [w for w in words if w.lower() != word]
            if len(new_words) == len(words):
                return {"ok": False, "error": f"'{word}' was not found."}
            words = new_words
        else:
            return {"ok": False, "error": "Invalid action."}

        data["bad_words"] = words
        with open(BADWORDS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    IS_BADWORD.reload_words()
    return {"ok": True, "badwords": words}


def _update_group_setting(chat_id: int, key: str, value: int) -> Dict[str, Any]:
    if key not in ALLOWED_SETTING_KEYS:
        return {"ok": False, "error": f"Invalid setting key: {key}"}
    val = 1 if value else 0
    try:
        with _db_connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO settings (chat_id, link_protection, file_protection, badwords_filter, flood_protection, captcha_enabled)
                VALUES (?, 1, 1, 1, 1, 1)
                """,
                (chat_id,),
            )
            conn.execute(
                f"UPDATE settings SET {key} = ?, updated_at = CURRENT_TIMESTAMP WHERE chat_id = ?",
                (val, chat_id),
            )
            conn.commit()
        return {"ok": True, "chat_id": chat_id, "key": key, "value": val}
    except Exception as e:
        logger.error(f"Dashboard setting update error: {e}")
        return {"ok": False, "error": str(e)}


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="km">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>SentinelBot — Moderation Dashboard</title>
  <style>
    :root {
      --bg: #0b1020;
      --surface: #121a30;
      --surface-2: #192440;
      --border: #253358;
      --text: #e8eefc;
      --muted: #93a4cc;
      --accent: #4f8cff;
      --ok: #22c55e;
      --warn: #f59e0b;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Khmer OS Battambang", "Noto Sans Khmer", sans-serif;
      background: radial-gradient(circle at top right, #162447 0%, var(--bg) 52%);
      color: var(--text);
      min-height: 100vh;
    }
    .container { max-width: 1180px; margin: 0 auto; padding: 24px 18px 48px; }
    header {
      display: flex; flex-wrap: wrap; gap: 12px; justify-content: space-between; align-items: center;
      margin-bottom: 22px; padding-bottom: 16px; border-bottom: 1px solid var(--border);
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .logo {
      width: 42px; height: 42px; border-radius: 12px;
      background: linear-gradient(135deg, #3b82f6, #1d4ed8);
      display: grid; place-items: center; font-size: 20px; font-weight: 700;
      box-shadow: 0 8px 24px rgba(59,130,246,0.35);
    }
    h1 { margin: 0; font-size: 20px; }
    .sub { color: var(--muted); font-size: 13px; margin-top: 2px; }
    .status-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .pill {
      display: inline-flex; align-items: center; gap: 7px;
      padding: 6px 12px; border-radius: 999px; font-size: 12.5px;
      background: rgba(34,197,94,0.14); border: 1px solid rgba(34,197,94,0.35); color: #86efac;
    }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
    button {
      cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
      padding: 7px 14px; border-radius: 8px; font-size: 13px; font-weight: 600;
      transition: background .15s, border-color .15s;
    }
    button:hover { border-color: var(--accent); background: #203055; }
    button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
    button.primary:hover { background: #3b78eb; }
    .grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 12px; margin-bottom: 22px;
    }
    .card {
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
    }
    .kpi-label { font-size: 12px; color: var(--muted); margin-bottom: 6px; }
    .kpi-val { font-size: 26px; font-weight: 700; letter-spacing: -0.02em; }
    .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
    .tab.active { background: var(--accent); border-color: var(--accent); color: #fff; }
    .panel { display: none; }
    .panel.active { display: block; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }
    th { color: var(--muted); font-size: 12px; font-weight: 600; background: rgba(255,255,255,0.02); }
    .table-wrap { overflow-x: auto; border-radius: 12px; border: 1px solid var(--border); background: var(--surface); }
    .badge {
      display: inline-block; padding: 3px 8px; border-radius: 6px; font-size: 11.5px; font-weight: 600;
      background: rgba(79,140,255,0.16); color: #93c5fd;
    }
    .badge.danger { background: rgba(239,68,68,0.16); color: #fca5a5; }
    .badge.warn { background: rgba(245,158,11,0.16); color: #fcd34d; }
    .badge.ok { background: rgba(34,197,94,0.16); color: #86efac; }
    code { background: rgba(255,255,255,0.06); padding: 2px 6px; border-radius: 5px; font-size: 12px; }
    .settings-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; }
    .toggle-row {
      display: flex; justify-content: space-between; align-items: center;
      padding: 8px 0; border-bottom: 1px solid rgba(255,255,255,0.06);
    }
    .toggle-row:last-child { border-bottom: none; }
    .word-form { display: flex; gap: 8px; margin-bottom: 14px; flex-wrap: wrap; }
    input[type="text"] {
      flex: 1; min-width: 200px; padding: 9px 12px; border-radius: 8px;
      border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 13.5px;
    }
    .chips { display: flex; flex-wrap: wrap; gap: 8px; }
    .chip {
      display: inline-flex; align-items: center; gap: 8px;
      padding: 6px 10px; border-radius: 999px; font-size: 13px;
      background: var(--surface-2); border: 1px solid var(--border);
    }
    .chip button { padding: 1px 6px; border-radius: 999px; font-size: 11px; background: rgba(239,68,68,0.15); border-color: rgba(239,68,68,0.35); color: #fca5a5; }
    .empty { color: var(--muted); padding: 22px; text-align: center; font-size: 13.5px; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="brand">
        <div class="logo">🛡️</div>
        <div>
          <h1 id="bot-title">SentinelBot Dashboard</h1>
          <div class="sub" id="bot-sub">កំពុងផ្ទុកទិន្នន័យ...</div>
        </div>
      </div>
      <div class="status-row">
        <span class="pill"><span class="dot"></span> Online &middot; <span id="uptime">0s</span></span>
        <button onclick="loadData()">↻ Refresh</button>
      </div>
    </header>

    <section class="grid">
      <div class="card"><div class="kpi-label">Total Actions</div><div class="kpi-val" id="kpi-total">0</div></div>
      <div class="card"><div class="kpi-label">Deleted / Warned</div><div class="kpi-val" id="kpi-deleted">0</div></div>
      <div class="card"><div class="kpi-label">Muted / Banned</div><div class="kpi-val" id="kpi-muted">0</div></div>
      <div class="card"><div class="kpi-label">Active Groups</div><div class="kpi-val" id="kpi-groups">0</div></div>
      <div class="card"><div class="kpi-label">Forbidden Words</div><div class="kpi-val" id="kpi-words">0</div></div>
    </section>

    <div class="tabs">
      <button class="tab active" onclick="showTab('logs', this)">📋 Moderation Logs</button>
      <button class="tab" onclick="showTab('warnings', this)">⚠️ Warnings</button>
      <button class="tab" onclick="showTab('settings', this)">⚙️ Group Settings</button>
      <button class="tab" onclick="showTab('badwords', this)">🤬 Bad Words</button>
    </div>

    <div id="panel-logs" class="panel active">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Time (UTC)</th><th>Action</th><th>User</th><th>Chat ID</th><th>Reason</th><th>Content</th>
            </tr>
          </thead>
          <tbody id="logs-body"></tbody>
        </table>
      </div>
    </div>

    <div id="panel-warnings" class="panel">
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>User ID</th><th>Chat ID</th><th>Warnings</th><th>Last Reason</th><th>Updated (UTC)</th></tr>
          </thead>
          <tbody id="warnings-body"></tbody>
        </table>
      </div>
    </div>

    <div id="panel-settings" class="panel">
      <div id="settings-container" class="settings-grid"></div>
    </div>

    <div id="panel-badwords" class="panel">
      <div class="card">
        <form class="word-form" onsubmit="addWord(event)">
          <input type="text" id="new-word" placeholder="បញ្ចូលពាក្យហាមឃាត់ (ខ្មែរ / English / Emoji)..." required />
          <button type="submit" class="primary">+ Add Word</button>
        </form>
        <div id="badwords-list" class="chips"></div>
      </div>
    </div>
  </div>

  <script>
    const SETTING_LABELS = {
      link_protection: "Link Protection",
      file_protection: "Dangerous File Protection",
      badwords_filter: "Forbidden Words Filter",
      flood_protection: "Flood Control (5/10s)",
      captcha_enabled: "New Member Captcha",
    };

    function esc(s) {
      return String(s ?? "").replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      }[c]));
    }

    function fmtUptime(sec) {
      const h = Math.floor(sec / 3600);
      const m = Math.floor((sec % 3600) / 60);
      const s = sec % 60;
      if (h > 0) return `${h}h ${m}m`;
      if (m > 0) return `${m}m ${s}s`;
      return `${s}s`;
    }

    function badgeClass(action) {
      const a = String(action || "").toLowerCase();
      if (a.includes("ban") || a.includes("danger") || a.includes("kick")) return "badge danger";
      if (a.includes("mute") || a.includes("warn")) return "badge warn";
      if (a.includes("pass") || a.includes("unmute") || a.includes("unban")) return "badge ok";
      return "badge";
    }

    function showTab(name, btn) {
      document.querySelectorAll(".panel").forEach(p => p.classList.remove("active"));
      document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
      document.getElementById("panel-" + name).classList.add("active");
      btn.classList.add("active");
    }

    async function loadData() {
      const res = await fetch("/api/overview");
      if (!res.ok) return;
      const d = await res.json();

      document.getElementById("bot-title").textContent = `${d.bot.first_name || "SentinelBot"} Dashboard`;
      document.getElementById("bot-sub").textContent = `@${d.bot.username || "unknown"} (ID: ${d.bot.id || "-"})`;
      document.getElementById("uptime").textContent = fmtUptime(d.stats.uptime_seconds);
      document.getElementById("kpi-total").textContent = d.stats.total_actions;
      document.getElementById("kpi-deleted").textContent = d.stats.deleted_violations;
      document.getElementById("kpi-muted").textContent = d.stats.muted_or_banned;
      document.getElementById("kpi-groups").textContent = d.stats.active_groups;
      document.getElementById("kpi-words").textContent = d.stats.badwords_count;

      const logsBody = document.getElementById("logs-body");
      logsBody.innerHTML = d.logs.length ? d.logs.map(l => `
        <tr>
          <td>${esc(l.timestamp)}</td>
          <td><span class="${badgeClass(l.action)}">${esc(l.action)}</span></td>
          <td>${esc(l.username)} <code>${esc(l.user_id)}</code></td>
          <td><code>${esc(l.chat_id)}</code></td>
          <td>${esc(l.reason)}</td>
          <td><code>${esc((l.message_text || "").slice(0, 60))}</code></td>
        </tr>
      `).join("") : `<tr><td colspan="6" class="empty">មិនទាន់មាន Moderation Logs នៅឡើយទេ</td></tr>`;

      const warnBody = document.getElementById("warnings-body");
      warnBody.innerHTML = d.warnings.length ? d.warnings.map(w => `
        <tr>
          <td><code>${esc(w.user_id)}</code></td>
          <td><code>${esc(w.chat_id)}</code></td>
          <td><span class="badge ${w.warn_count >= 3 ? 'danger' : 'warn'}">${esc(w.warn_count)}/3</span></td>
          <td>${esc(w.reason)}</td>
          <td>${esc(w.updated_at)}</td>
        </tr>
      `).join("") : `<tr><td colspan="5" class="empty">មិនទាន់មាន Warnings នៅឡើយទេ</td></tr>`;

      const settingsEl = document.getElementById("settings-container");
      settingsEl.innerHTML = d.settings.length ? d.settings.map(s => `
        <div class="card">
          <div style="margin-bottom:10px;font-weight:700;">Group <code>${esc(s.chat_id)}</code></div>
          ${Object.entries(SETTING_LABELS).map(([k, label]) => `
            <div class="toggle-row">
              <span>${esc(label)}</span>
              <button onclick="toggleSetting(${Number(s.chat_id)}, '${k}', ${s[k] ? 0 : 1})">
                ${s[k] ? "✅ ON" : "❌ OFF"}
              </button>
            </div>
          `).join("")}
        </div>
      `).join("") : `<div class="card empty">មិនទាន់មាន Group Settings នៅឡើយទេ (ផ្ញើ /settings ក្នុង Group)</div>`;

      const wordsEl = document.getElementById("badwords-list");
      wordsEl.innerHTML = d.badwords.length ? d.badwords.map(w => `
        <span class="chip">${esc(w)} <button onclick="removeWord(${JSON.stringify(w)})">✕</button></span>
      `).join("") : `<div class="empty">មិនទាន់មានពាក្យហាមឃាត់</div>`;
    }

    async function toggleSetting(chatId, key, value) {
      await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chatId, key, value })
      });
      loadData();
    }

    async function addWord(e) {
      e.preventDefault();
      const input = document.getElementById("new-word");
      const word = input.value.trim();
      if (!word) return;
      const res = await fetch("/api/badwords", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "add", word })
      });
      const data = await res.json();
      if (!data.ok) alert(data.error || "Failed");
      input.value = "";
      loadData();
    }

    async function removeWord(word) {
      const res = await fetch("/api/badwords", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "remove", word })
      });
      const data = await res.json();
      if (!data.ok) alert(data.error || "Failed");
      loadData();
    }

    loadData();
    setInterval(loadData, 15000);
  </script>
</body>
</html>
"""


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return  # keep console clean

    def _is_authorized(self) -> bool:
        password = os.getenv("DASHBOARD_PASSWORD", "").strip()
        if not password:
            return True
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(auth[6:]).decode("utf-8")
            _, supplied = decoded.split(":", 1)
            return supplied == password
        except Exception:
            return False

    def _require_auth(self) -> bool:
        if self._is_authorized():
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="SentinelBot Dashboard"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Unauthorized")
        return False

    def _send_json(self, payload: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        path = urlparse(self.path).path

        # Public health check endpoint for Render Free Web Service / UptimeRobot
        if path in ("/health", "/healthz"):
            self._send_json(
                {
                    "status": "ok",
                    "bot": BOT_INFO.get("username"),
                    "uptime_seconds": int(time.time() - START_TIME),
                }
            )
            return

        if not self._require_auth():
            return

        if path == "/api/overview":
            self._send_json(_load_overview())
            return

        if path == "/":
            body = DASHBOARD_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self._send_json({"ok": False, "error": "Not found"}, status=404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self._require_auth():
            return

        try:
            payload = self._read_json_body()
        except Exception:
            self._send_json({"ok": False, "error": "Invalid JSON body"}, status=400)
            return

        if path == "/api/settings":
            chat_id = payload.get("chat_id")
            key = str(payload.get("key", ""))
            value = int(payload.get("value", 0))
            if not isinstance(chat_id, int):
                self._send_json({"ok": False, "error": "Invalid chat_id"}, status=400)
                return
            result = _update_group_setting(chat_id, key, value)
            self._send_json(result, status=200 if result.get("ok") else 400)
            return

        if path == "/api/badwords":
            action = str(payload.get("action", ""))
            word = str(payload.get("word", ""))
            result = _mutate_badwords(action, word)
            self._send_json(result, status=200 if result.get("ok") else 400)
            return

        self._send_json({"ok": False, "error": "Not found"}, status=404)


def start_dashboard_server(port: Optional[int] = None) -> ThreadingHTTPServer:
    """Starts the dashboard HTTP server in a background daemon thread."""
    listen_port = port if port is not None else int(os.getenv("PORT", os.getenv("DASHBOARD_PORT", "8080")))
    server = ThreadingHTTPServer(("0.0.0.0", listen_port), DashboardHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="DashboardHTTP")
    thread.start()
    logger.info(f"Dashboard & Health server running on http://0.0.0.0:{listen_port} (health: /health)")
    return server
