"""Datenbank des Portals: dieselbe SQLite-Datei wie der Suchbot (ausgabe/suchbot.db)."""
from __future__ import annotations

import base64
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import current_app, g

from suchbot.store import connect, ensure_schema

STATUSES = [
    ("neu", "Neu"),
    ("interessant", "Interessant"),
    ("angefragt", "Angefragt"),
    ("antwort", "Antwort erhalten"),
    ("besichtigung", "Besichtigung geplant"),
    ("verhandlung", "In Verhandlung"),
    ("abgelehnt", "Abgelehnt"),
    ("gekauft", "Gekauft"),
]
STATUS_LABEL = dict(STATUSES)
CLOSED_STATUSES = ("abgelehnt",)

_PORTAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'mitglied',
    email TEXT DEFAULT '', phone TEXT DEFAULT '', callmebot_apikey TEXT DEFAULT '',
    notify_email INTEGER DEFAULT 0, notify_whatsapp INTEGER DEFAULT 0,
    active INTEGER DEFAULT 1, created_at TEXT, last_login TEXT
);
CREATE TABLE IF NOT EXISTS workflow (
    key TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'neu', assignee_id INTEGER,
    updated_at TEXT, updated_by INTEGER
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL, user_id INTEGER, text TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS comments_key ON comments(key);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY, key TEXT, user_id INTEGER, action TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS activity_key ON activity(key);
CREATE TABLE IF NOT EXISTS dealers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT DEFAULT '', phone TEXT DEFAULT '',
    website TEXT DEFAULT '', notes TEXT DEFAULT '', active INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS inquiries (
    id INTEGER PRIMARY KEY, key TEXT, dealer_id INTEGER, to_email TEXT NOT NULL,
    subject TEXT NOT NULL, body TEXT NOT NULL, user_id INTEGER, message_id TEXT,
    sent_at TEXT, status TEXT DEFAULT 'gesendet', error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS inquiries_key ON inquiries(key);
CREATE TABLE IF NOT EXISTS replies (
    id INTEGER PRIMARY KEY, inquiry_id INTEGER NOT NULL, message_id TEXT UNIQUE, from_addr TEXT,
    subject TEXT, body TEXT, received_at TEXT
);
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY, reply_id INTEGER NOT NULL, filename TEXT NOT NULL, path TEXT NOT NULL,
    size INTEGER, content_type TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, triggered_by TEXT,
    ok INTEGER, summary TEXT, log TEXT
);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def init_db(path: Path) -> None:
    db = connect(path)
    try:
        ensure_schema(db)
        db.executescript(_PORTAL_SCHEMA)
        db.commit()
    finally:
        db.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------- Schlüssel in URLs

def key_token(key: str) -> str:
    return base64.urlsafe_b64encode(key.encode()).decode().rstrip("=")


def token_key(token: str) -> str:
    pad = "=" * (-len(token) % 4)
    return base64.urlsafe_b64decode(token + pad).decode()


# ------------------------------------------------------------------- Abfragen

LISTING_SELECT = """
SELECT l.rowid AS rid, l.*, COALESCE(w.status, 'neu') AS status, w.assignee_id,
       u.display_name AS assignee_name,
       (SELECT COUNT(*) FROM comments c WHERE c.key = l.key) AS n_comments,
       (SELECT COUNT(*) FROM inquiries i WHERE i.key = l.key) AS n_inquiries,
       (SELECT COUNT(*) FROM replies r JOIN inquiries i ON r.inquiry_id = i.id WHERE i.key = l.key) AS n_replies
FROM listings l
LEFT JOIN workflow w ON w.key = l.key
LEFT JOIN users u ON u.id = w.assignee_id
"""


def listing_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for k in ("flags", "reasons", "also_on"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except (TypeError, ValueError):
            d[k] = []
    d["token"] = key_token(d["key"])
    d["status_label"] = STATUS_LABEL.get(d.get("status") or "neu", d.get("status"))
    return d


def log_activity(db: sqlite3.Connection, key: str | None, user_id: int | None, action: str) -> None:
    db.execute("INSERT INTO activity(key, user_id, action, created_at) VALUES (?,?,?,?)",
               (key, user_id, action, now()))


def set_status(db: sqlite3.Connection, key: str, status: str, user_id: int | None,
               assignee_id: int | None = -1) -> str | None:
    """Status (und optional Zuständigkeit) setzen. Gibt den alten Status zurück."""
    row = db.execute("SELECT status, assignee_id FROM workflow WHERE key=?", (key,)).fetchone()
    old_status = row["status"] if row else "neu"
    old_assignee = row["assignee_id"] if row else None
    new_assignee = old_assignee if assignee_id == -1 else assignee_id
    db.execute(
        """INSERT INTO workflow(key, status, assignee_id, updated_at, updated_by) VALUES (?,?,?,?,?)
           ON CONFLICT(key) DO UPDATE SET status=excluded.status, assignee_id=excluded.assignee_id,
               updated_at=excluded.updated_at, updated_by=excluded.updated_by""",
        (key, status, new_assignee, now(), user_id),
    )
    return old_status


def latest_run(db: sqlite3.Connection) -> dict | None:
    row = db.execute("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["summary"] = json.loads(d.get("summary") or "{}")
    except ValueError:
        d["summary"] = {}
    return d


def get_listing(db: sqlite3.Connection, key: str) -> dict | None:
    row = db.execute(LISTING_SELECT + " WHERE l.key = ?", (key,)).fetchone()
    return listing_dict(row) if row else None
