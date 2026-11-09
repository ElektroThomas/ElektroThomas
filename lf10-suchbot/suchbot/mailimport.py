"""Import von E-Mail-Suchaufträgen (mobile.de, Kleinanzeigen, truckscout24 …) per IMAP.

Portale mit starkem Bot-Schutz (v. a. mobile.de, Kleinanzeigen) lassen sich zuverlässig und
regelkonform über ihre eigenen "Suchauftrag"/"Suche speichern"-E-Mails überwachen. Der Bot liest
diese Mails (nur lesend, ohne sie als gelesen zu markieren) und bewertet die enthaltenen Inserate
genauso wie die direkt abgerufenen.
"""
from __future__ import annotations

import email
import imaplib
import os
import re
from datetime import date, timedelta
from email.policy import default as default_policy
from html import escape

from .config import FIRE_KEYWORDS, KNOWN_DETAIL_PATTERNS
from .extract import extract_listings
from .models import Listing

_DETAIL_RE = re.compile("|".join(f"(?:{p})" for p in KNOWN_DETAIL_PATTERNS), re.I)


def _html_of(msg) -> str:
    part = msg.get_body(preferencelist=("html", "plain"))
    if part is None:
        return ""
    content = part.get_content()
    if part.get_content_type() == "text/plain":
        # Klartext-Mail: Links anklickbar machen, damit derselbe Extraktor greift
        lines = [
            re.sub(r"(https?://\S+)", r'<a href="\1">\1</a>', escape(line, quote=False))
            for line in content.splitlines()
        ]
        content = "<div>" + "</div><div>".join(lines) + "</div>"
    return content


def import_mails(cfg: dict, today: date, log=print) -> tuple[list[Listing], dict]:
    status = {"name": "E-Mail-Suchaufträge", "pages": 0, "found": 0, "ok": True, "status": ""}
    password = os.environ.get(cfg.get("passwort_env") or "", "") or str(cfg.get("passwort") or "")
    if not (cfg.get("imap_server") and cfg.get("benutzer") and password):
        status.update(ok=False, status="imap_server/benutzer/Passwort fehlen")
        return [], status
    senders = [s.lower() for s in (cfg.get("absender_filter") or [])]
    since = (today - timedelta(days=int(cfg.get("tage", 14)))).strftime("%d-%b-%Y")
    out: list[Listing] = []
    try:
        imap = imaplib.IMAP4_SSL(cfg["imap_server"], int(cfg.get("imap_port", 993)))
        imap.login(cfg["benutzer"], password)
        imap.select(cfg.get("ordner", "INBOX"), readonly=True)
        _, data = imap.search(None, f'(SINCE "{since}")')
        ids = data[0].split()
        for mid in ids:
            _, msg_data = imap.fetch(mid, "(BODY.PEEK[])")
            raw = next((p[1] for p in msg_data if isinstance(p, tuple)), None)
            if not raw:
                continue
            msg = email.message_from_bytes(raw, policy=default_policy)
            sender = str(msg.get("From", "")).lower()
            if senders and not any(s in sender for s in senders):
                continue
            html = _html_of(msg)
            if not html:
                continue
            status["pages"] += 1
            m = re.search(r"@([\w.-]+)", sender)
            src = f"E-Mail ({m.group(1) if m else 'Suchauftrag'})"
            found = extract_listings(html, "", src, detail_re=_DETAIL_RE, today=today)
            if not found:  # unbekannte Link-Struktur -> generischer Modus über Feuerwehr-Begriffe
                found = extract_listings(html, "", src, keyword_re=FIRE_KEYWORDS, today=today)
            out.extend(found)
        imap.logout()
    except (imaplib.IMAP4.error, OSError) as exc:
        status.update(ok=False, status=f"IMAP-Fehler: {exc}")
        return out, status
    status["found"] = len(out)
    status["status"] = f"{status['pages']} Mails ausgewertet"
    log(f"  E-Mail-Suchaufträge: {status['pages']} Mails, {len(out)} Inserate")
    return out, status
