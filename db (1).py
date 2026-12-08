import sqlite3
from datetime import datetime, timezone
from flask import g, current_app

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  category TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  version TEXT NOT NULL DEFAULT '',
  original_name TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  thumb_name TEXT NOT NULL DEFAULT '',
  mime TEXT NOT NULL DEFAULT 'application/octet-stream',
  ext TEXT NOT NULL DEFAULT '',
  size INTEGER NOT NULL DEFAULT 0,
  sha256 TEXT NOT NULL DEFAULT '',
  scan_status TEXT NOT NULL DEFAULT 'skipped',
  published INTEGER NOT NULL DEFAULT 1,
  downloads INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_files_cat ON files(category, published, created_at);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS social_links (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT NOT NULL, url TEXT NOT NULL, icon TEXT NOT NULL DEFAULT 'link',
  sort_order INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS admins (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS download_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  ts TEXT NOT NULL, ip_hash TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_dl_ts ON download_log(ts);
CREATE INDEX IF NOT EXISTS idx_dl_file ON download_log(file_id);
"""

DEFAULT_SETTINGS = {
    "site_name": "FXA DARK BD",
    "tagline": "Secure Digital File Library",
    "welcome_title": "Welcome to FXA DARK BD",
    "welcome_text": "A curated library of Android apps, tools, videos and pictures. "
                    "Browse, search and download - no account needed.",
    "profile_image": "",          # storage key; empty = bundled default image
    "profile_version": "1",
    "footer_text": "FXA DARK BD. All rights reserved.",
    "max_upload_mb": "512",
    "per_page": "12",
}

DEFAULT_LINKS = [
    ("Main Telegram Channel", "https://t.me/mafia_cyber_world", "telegram", 1),
    ("Backup Telegram Channel", "https://t.me/FXA_DARKBackup", "telegram", 2),
    ("Hacking Bot", "https://t.me/Phantomfxabot", "bot", 3),
    ("Development & Payments Bot", "https://t.me/FXA_Payments_Bot", "bot", 4),
    ("Facebook Page", "https://www.facebook.com/profile.php?id=61596403274813", "facebook", 5),
]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def connect(path):
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def init_db(path):
    """Idempotent: creates tables and seeds defaults. Safe to run on every start."""
    con = connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    for k, v in DEFAULT_SETTINGS.items():
        con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
    if con.execute("SELECT COUNT(*) FROM social_links").fetchone()[0] == 0:
        con.executemany("INSERT INTO social_links(label,url,icon,sort_order) VALUES(?,?,?,?)", DEFAULT_LINKS)
    con.commit()
    con.close()


def get_settings():
    if "settings" not in g:
        rows = get_db().execute("SELECT key,value FROM settings").fetchall()
        s = dict(DEFAULT_SETTINGS)
        s.update({r["key"]: r["value"] for r in rows})
        g.settings = s
    return g.settings


def set_setting(key, value):
    get_db().execute("INSERT INTO settings(key,value) VALUES(?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    g.pop("settings", None)


def get_social_links(active_only=True):
    q = "SELECT * FROM social_links"
    if active_only:
        q += " WHERE active=1"
    q += " ORDER BY sort_order, id"
    return get_db().execute(q).fetchall()
