"""Hintergrund-Aufgaben des Portals: Suchläufe (Zeitplan + manuell), Benachrichtigung des Teams,
Abruf von Antworten aus dem Team-Postfach."""
from __future__ import annotations

import json
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from suchbot.cli import run
from suchbot.config import load_config
from suchbot.notify import MailNotConfigured, notify
from suchbot.store import Store, connect

from .db import key_token, log_activity, now


class Jobs:
    def __init__(self, config_path: Path, db_path: Path, log=print):
        self.config_path = config_path
        self.db_path = db_path
        self.log = log
        self._lock = threading.Lock()
        self.running_since: str | None = None
        self.running_by: str | None = None
        self._stop = threading.Event()
        self._done_slots: set[str] = set()
        self._last_reply_check = 0.0

    # ---------------------------------------------------------------- Suchlauf
    @property
    def running(self) -> bool:
        return self.running_since is not None

    def start_run(self, triggered_by: str, only: set[str] | None = None, wait: bool = False) -> bool:
        """Startet einen Suchlauf im Hintergrund. False, wenn bereits einer läuft."""
        if not self._lock.acquire(blocking=False):
            return False
        self.running_since, self.running_by = now(), triggered_by
        t = threading.Thread(target=self._run, args=(triggered_by, only), daemon=True, name="suchlauf")
        t.start()
        if wait:
            t.join()
        return True

    def _run(self, triggered_by: str, only: set[str] | None) -> None:
        lines: list[str] = []

        def log(msg: str) -> None:
            lines.append(msg)
            self.log(msg)

        db = connect(self.db_path)
        run_id = db.execute("INSERT INTO runs(started_at, triggered_by) VALUES (?,?)",
                            (now(), triggered_by)).lastrowid
        db.commit()
        summary, ok = {}, 0
        try:
            cfg = load_config(self.config_path)  # bei jedem Lauf neu – Änderungen greifen sofort
            summary = run(cfg, only=only, notify_enabled=False, log=log)
            ok = 1
            self.notify_team(cfg, summary.get("notify") or [], log)
        except Exception:
            log("FEHLER im Suchlauf:\n" + traceback.format_exc())
        finally:
            db.execute("UPDATE runs SET finished_at=?, ok=?, summary=?, log=? WHERE id=?",
                       (now(), ok, json.dumps(summary, ensure_ascii=False, default=str),
                        "\n".join(lines)[-30000:], run_id))
            db.commit()
            db.close()
            self.running_since = self.running_by = None
            self._lock.release()

    # --------------------------------------------------------- Benachrichtigung
    def notify_team(self, cfg, items: list[dict], log) -> None:
        if not items:
            return
        base = str((cfg.portal or {}).get("basis_url") or "").rstrip("/")
        link_fn = (lambda x: f"{base}/inserat/{key_token(x['key'])}") if base else (lambda x: x["url"])
        db = connect(self.db_path)
        try:
            users = [dict(r) for r in db.execute("SELECT * FROM users WHERE active=1")]
        finally:
            db.close()
        emails = [u["email"] for u in users if u["notify_email"] and u["email"]]
        wa = [{"name": u["display_name"], "telefon": u["phone"], "callmebot_apikey": u["callmebot_apikey"]}
              for u in users if u["notify_whatsapp"] and u["phone"]]
        log(f"→ Team-Benachrichtigung über {len(items)} Inserate")
        if notify(cfg.notify or {}, items, log=log, whatsapp_cfg=cfg.whatsapp, extra_email=emails,
                  whatsapp_recipients=wa, link_fn=link_fn):
            store = Store(self.db_path)
            store.mark_notified([x["key"] for x in items])
            store.close()

    # ------------------------------------------------------------- Antworten
    def check_replies(self) -> int:
        from .inquiries import fetch_replies

        cfg = load_config(self.config_path)
        try:
            return fetch_replies(self.db_path, cfg.mail_account, cfg.output_dir / "anhaenge", log=self.log)
        except MailNotConfigured:
            return 0

    # ------------------------------------------------------------- Zeitplan
    def start_scheduler(self) -> None:
        threading.Thread(target=self._scheduler, daemon=True, name="zeitplan").start()

    def stop(self) -> None:
        self._stop.set()

    def _scheduler(self) -> None:
        while not self._stop.wait(30):
            try:
                self._tick(datetime.now())
            except Exception:
                self.log("Zeitplan-Fehler:\n" + traceback.format_exc())

    def _tick(self, moment: datetime) -> None:
        cfg = load_config(self.config_path)
        portal = cfg.portal or {}
        slot = moment.strftime("%H:%M")
        times = [str(t) for t in (portal.get("suchzeiten") or [])]
        slot_id = f"{moment.date()} {slot}"
        if slot in times and slot_id not in self._done_slots:
            self._done_slots.add(slot_id)
            if self.start_run("Zeitplan"):
                self.log(f"Geplanter Suchlauf gestartet ({slot})")
        minutes = float(portal.get("antworten_abrufen_minuten", 15) or 0)
        if minutes > 0 and time.monotonic() - self._last_reply_check >= minutes * 60:
            self._last_reply_check = time.monotonic()
            try:
                self.check_replies()
            except Exception as exc:
                self.log(f"Postfach-Abruf fehlgeschlagen: {exc}")


def record_manual_listing(db_path: Path, cfg, data: dict, user_id: int) -> str:
    """Vom Team gemeldetes Fahrzeug (Telefon-Tipp, Händler-Mail …) als Inserat anlegen."""
    import uuid

    from suchbot.classify import classify
    from suchbot.extract import listing_key, parse_location
    from suchbot.models import Listing

    url = data.get("url", "").strip()
    lst = Listing(url=url or "", source="manuell", title=data["title"].strip(), text=data.get("notes", ""))
    lst.key = listing_key(url) if url else f"manuell:{uuid.uuid4().hex[:12]}"
    lst.price = float(data["price"]) if data.get("price") else None
    lst.price_net = bool(data.get("price_net"))
    lst.year = int(data["year"]) if data.get("year") else None
    lst.km = int(data["km"]) if data.get("km") else None
    lst.location = data.get("location", "").strip() or parse_location(data.get("notes", ""))
    lst.contact_email = data.get("contact_email", "").strip()
    lst.manual = True
    classify(lst, cfg.criteria)
    if lst.reject_reason:
        lst.flags.append(f"Bot hätte aussortiert: {lst.reject_reason}")
    store = Store(db_path)
    try:
        store.update([lst])
    finally:
        store.close()
    db = connect(db_path)
    try:
        log_activity(db, lst.key, user_id, "hat das Fahrzeug manuell erfasst")
        db.commit()
    finally:
        db.close()
    return lst.key
