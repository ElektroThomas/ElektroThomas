"""SQLite-Speicher: erkennt neue Inserate und Preissenkungen zwischen den Läufen.

Dieselbe Datenbank nutzt auch das Team-Portal (suchportal/) – es ergänzt eigene Tabellen
für Benutzer, Status, Kommentare und Anfragen.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .models import VERWORFEN, Listing

_SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    key TEXT PRIMARY KEY,
    url TEXT, source TEXT, title TEXT, vtype TEXT,
    year INTEGER, price REAL, price_gross REAL, km INTEGER, location TEXT,
    score INTEGER, category TEXT, reject_reason TEXT, flags TEXT,
    first_seen TEXT, last_seen TEXT, prev_price REAL, notified INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS details (
    url TEXT PRIMARY KEY, fetched TEXT, data TEXT
);
"""

# Spalten, die nach Version 1.0 dazugekommen sind (werden bei alten Datenbanken ergänzt)
_EXTRA_COLUMNS = {
    "reasons": "TEXT DEFAULT '[]'",
    "text": "TEXT DEFAULT ''",
    "also_on": "TEXT DEFAULT '[]'",
    "price_net": "INTEGER DEFAULT 0",
    "negotiable": "INTEGER DEFAULT 0",
    "price_on_request": "INTEGER DEFAULT 0",
    "year_estimated": "INTEGER DEFAULT 0",
    "contact_email": "TEXT DEFAULT ''",
    "manual": "INTEGER DEFAULT 0",
}


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")  # Portal und Suchlauf greifen gleichzeitig zu
    db.execute("PRAGMA foreign_keys=ON")
    return db


def ensure_schema(db: sqlite3.Connection) -> None:
    db.executescript(_SCHEMA)
    have = {r[1] for r in db.execute("PRAGMA table_info(listings)")}
    for col, decl in _EXTRA_COLUMNS.items():
        if col not in have:
            db.execute(f"ALTER TABLE listings ADD COLUMN {col} {decl}")
    db.commit()


class Store:
    def __init__(self, path: Path):
        self.db = connect(path)
        ensure_schema(self.db)
        self.now = datetime.now().isoformat(timespec="seconds")

    # ------------------------------------------------------------ Detail-Cache
    def cached_details(self, url: str, max_age_days: int) -> dict | None:
        row = self.db.execute("SELECT fetched, data FROM details WHERE url=?", (url,)).fetchone()
        if not row:
            return None
        if datetime.fromisoformat(row["fetched"]) < datetime.now() - timedelta(days=max_age_days):
            return None
        return json.loads(row["data"])

    def save_details(self, lst: Listing) -> None:
        data = {k: getattr(lst, k) for k in (
            "title", "text", "price", "price_net", "price_on_request", "negotiable",
            "year", "year_estimated", "km", "location", "foreign", "maybe_foreign", "contact_email")}
        data["text"] = data["text"][:12000]
        self.db.execute(
            "INSERT OR REPLACE INTO details(url, fetched, data) VALUES (?,?,?)",
            (lst.url, self.now, json.dumps(data, ensure_ascii=False)),
        )

    # -------------------------------------------------------------- Inserate
    def update(self, listings: list[Listing]) -> None:
        for lst in listings:
            row = self.db.execute(
                "SELECT first_seen, price_gross, category, contact_email FROM listings WHERE key=?", (lst.key,)
            ).fetchone()
            if row is None:
                lst.first_seen = self.now
                lst.is_new = lst.category != VERWORFEN
            else:
                lst.first_seen = row["first_seen"]
                # "neu" auch, wenn ein Inserat erst jetzt die Kriterien erfüllt
                lst.is_new = row["category"] == VERWORFEN and lst.category != VERWORFEN
                prev = row["price_gross"]
                if prev and lst.price_gross and lst.price_gross < prev - 1:
                    lst.previous_price = prev
                if not lst.contact_email and row["contact_email"]:
                    lst.contact_email = row["contact_email"]
            self.db.execute(
                """INSERT INTO listings(key,url,source,title,vtype,year,price,price_gross,km,location,
                       score,category,reject_reason,flags,first_seen,last_seen,prev_price,
                       reasons,text,also_on,price_net,negotiable,price_on_request,year_estimated,
                       contact_email,manual)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET url=excluded.url, source=excluded.source,
                       title=excluded.title, vtype=excluded.vtype, year=excluded.year,
                       price=excluded.price, price_gross=excluded.price_gross, km=excluded.km,
                       location=excluded.location, score=excluded.score, category=excluded.category,
                       reject_reason=excluded.reject_reason, flags=excluded.flags,
                       last_seen=excluded.last_seen,
                       prev_price=COALESCE(excluded.prev_price, listings.prev_price),
                       reasons=excluded.reasons, text=excluded.text, also_on=excluded.also_on,
                       price_net=excluded.price_net, negotiable=excluded.negotiable,
                       price_on_request=excluded.price_on_request, year_estimated=excluded.year_estimated,
                       contact_email=excluded.contact_email, manual=excluded.manual""",
                (lst.key, lst.url, lst.source, lst.title, lst.vtype, lst.year, lst.price,
                 lst.price_gross, lst.km, lst.location, lst.score, lst.category,
                 lst.reject_reason, json.dumps(lst.flags, ensure_ascii=False),
                 lst.first_seen, self.now, lst.previous_price,
                 json.dumps(lst.reasons, ensure_ascii=False), lst.text[:4000],
                 json.dumps(lst.also_on, ensure_ascii=False), int(lst.price_net), int(lst.negotiable),
                 int(lst.price_on_request), int(lst.year_estimated), lst.contact_email, int(lst.manual)),
            )
        self.db.commit()

    def unnotified(self, keys: list[str]) -> set[str]:
        if not keys:
            return set()
        q = ",".join("?" * len(keys))
        rows = self.db.execute(f"SELECT key FROM listings WHERE notified=0 AND key IN ({q})", keys)
        return {r["key"] for r in rows}

    def mark_notified(self, keys: list[str]) -> None:
        self.db.executemany("UPDATE listings SET notified=1 WHERE key=?", [(k,) for k in keys])
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()
