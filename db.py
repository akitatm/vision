"""SQLite-сховище статистики Instagram."""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
REAL_DB = os.path.join(DATA_DIR, "instagram.db")
DEMO_DB = os.path.join(DATA_DIR, "demo.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS account_snapshots (
    date TEXT PRIMARY KEY,
    username TEXT, name TEXT, picture TEXT,
    followers INTEGER, follows INTEGER, media_count INTEGER
);
CREATE TABLE IF NOT EXISTS daily_insights (
    date TEXT, metric TEXT, value REAL,
    PRIMARY KEY (date, metric)
);
CREATE TABLE IF NOT EXISTS media (
    id TEXT PRIMARY KEY,
    media_type TEXT, product_type TEXT,
    caption TEXT, permalink TEXT, thumbnail TEXT,
    timestamp TEXT, like_count INTEGER, comments_count INTEGER,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS media_insights (
    media_id TEXT, metric TEXT, value REAL, updated_at TEXT,
    PRIMARY KEY (media_id, metric)
);
CREATE TABLE IF NOT EXISTS demographics (
    date TEXT, breakdown TEXT, key TEXT, value REAL,
    PRIMARY KEY (date, breakdown, key)
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY, value TEXT
);
"""


def connect(path=REAL_DB):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    # Міграції: нові колонки в старих базах.
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(account_snapshots)")}
    for col in ("biography", "website"):
        if col not in cols:
            conn.execute("ALTER TABLE account_snapshots ADD COLUMN %s TEXT" % col)
    return conn


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
