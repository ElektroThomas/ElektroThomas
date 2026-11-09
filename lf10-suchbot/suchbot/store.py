"""SQLite-Speicher: erkennt neue Inserate und Preissenkungen zwischen den Läufen."""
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


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)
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
            "year", "year_estimated", "km", "location", "foreign", "maybe_foreign")}
        data["text"] = data["text"][:12000]
        self.db.execute(
            "INSERT OR REPLACE INTO details(url, fetched, data) VALUES (?,?,?)",
            (lst.url, self.now, json.dumps(data, ensure_ascii=False)),
        )

    # -------------------------------------------------------------- Inserate
    def update(self, listings: list[Listing]) -> None:
        for lst in listings:
            row = self.db.execute(
                "SELECT first_seen, price_gross, category FROM listings WHERE key=?", (lst.key,)
            ).fetchone()
            if row is None:
                lst.first_seen = self.now
                lst.is_new = lst.category != VERWORFEN
                prev = None
            else:
                lst.first_seen = row["first_seen"]
                # "neu" auch, wenn ein Inserat erst jetzt die Kriterien erfüllt
                lst.is_new = row["category"] == VERWORFEN and lst.category != VERWORFEN
                prev = row["price_gross"]
                if prev and lst.price_gross and lst.price_gross < prev - 1:
                    lst.previous_price = prev
            self.db.execute(
                """INSERT INTO listings(key,url,source,title,vtype,year,price,price_gross,km,location,
                       score,category,reject_reason,flags,first_seen,last_seen,prev_price)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET url=excluded.url, source=excluded.source,
                       title=excluded.title, vtype=excluded.vtype, year=excluded.year,
                       price=excluded.price, price_gross=excluded.price_gross, km=excluded.km,
                       location=excluded.location, score=excluded.score, category=excluded.category,
                       reject_reason=excluded.reject_reason, flags=excluded.flags,
                       last_seen=excluded.last_seen,
                       prev_price=COALESCE(excluded.prev_price, listings.prev_price)""",
                (lst.key, lst.url, lst.source, lst.title, lst.vtype, lst.year, lst.price,
                 lst.price_gross, lst.km, lst.location, lst.score, lst.category,
                 lst.reject_reason, json.dumps(lst.flags, ensure_ascii=False),
                 lst.first_seen, self.now, lst.previous_price),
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
