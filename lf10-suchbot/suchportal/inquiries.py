"""E-Mail-Anfragen an Verkäufer und Händler, Händlerliste, Antworten aus dem Team-Postfach."""
from __future__ import annotations

import email
import hashlib
import imaplib
import re
import time
from datetime import date, timedelta
from email.policy import default as default_policy
from email.utils import getaddresses, parseaddr
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup
from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file,
                   url_for)
from werkzeug.utils import secure_filename

from suchbot.notify import MailNotConfigured, build_mail, secret, sender_address, smtp_send
from suchbot.report import fmt_eur

from .auth import login_required
from .db import get_db, get_listing, log_activity, now, set_status, token_key

bp = Blueprint("anfragen", __name__)

REF_RE = re.compile(r"\[LF10-A(\d+)\]")
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}$")
MAX_ATTACHMENT = 20 * 1024 * 1024

DEFAULT_TEMPLATES = {
    "inserat_betreff": "Anfrage zu Ihrem Inserat: {titel}",
    "inserat_text": """Sehr geehrte Damen und Herren,

wir interessieren uns für Ihr Fahrzeug „{titel}“:
{link}

Könnten Sie uns bitte folgende Informationen zusenden?
- Ist das Fahrzeug noch verfügbar?
- Endpreis inkl. MwSt. – ist die feuerwehrtechnische Beladung enthalten? (gern mit Beladeliste)
- Kilometerstand und Pumpen-Betriebsstunden
- Prüfnachweise (Pumpe, Geräte, HU/SP) und Wartungshistorie
- Weitere Fotos und ein möglicher Termin für eine Besichtigung

Wir sind {organisation} und suchen ein Löschfahrzeug für unsere Feuerwehr.

Mit freundlichen Grüßen
{name}
{signatur}""",
    "haendler_betreff": "Suche: Löschfahrzeug LF 10 / HLF 10 / MLF ab Baujahr {min_baujahr}",
    "haendler_text": """Sehr geehrte Damen und Herren,

{organisation} sucht ein gebrauchtes Löschfahrzeug:

- LF 10 oder HLF 10 (alternativ LF 20 oder MLF)
- Baujahr/Erstzulassung ab {min_baujahr}
- möglichst mit feuerwehrtechnischer Beladung
- Budget bis {budget} brutto

Haben Sie passende Fahrzeuge im Bestand oder in Kürze im Zulauf – gern auch Vorführ- oder
Rückläuferfahrzeuge? Wir freuen uns über ein Angebot mit Fotos, Beladeliste und Preis.

Mit freundlichen Grüßen
{name}
{signatur}""",
}


class _Keep(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def _settings() -> dict:
    cfg = current_app.config["BOT_CONFIG"]
    return (cfg.portal or {}).get("anfragen") or {}


def template(name: str) -> str:
    return str(_settings().get(f"vorlage_{name}") or DEFAULT_TEMPLATES[name])


def fill(text: str, listing: dict | None = None) -> str:
    cfg = current_app.config["BOT_CONFIG"]
    portal = cfg.portal or {}
    values = {
        "organisation": portal.get("organisation") or "unsere Feuerwehr",
        "name": g.user["display_name"] if g.get("user") else "",
        "signatur": str(_settings().get("signatur") or "").strip(),
        "min_baujahr": cfg.criteria.min_year,
        "budget": fmt_eur(cfg.criteria.max_price),
    }
    if listing:
        values.update(titel=listing["title"], link=listing["url"], baujahr=listing.get("year") or "?",
                      preis=fmt_eur(listing.get("price")) or "auf Anfrage", standort=listing.get("location") or "")
    return text.format_map(_Keep(values)).strip()


def with_ref(subject: str, inquiry_id: int) -> str:
    return subject if REF_RE.search(subject) else f"{subject} [LF10-A{inquiry_id}]"


def send_inquiry(db, to_email: str, subject: str, body: str, key: str | None = None,
                 dealer_id: int | None = None) -> tuple[bool, str]:
    """Anfrage speichern und über das Team-Postfach senden. -> (ok, Meldung)"""
    account = current_app.config["BOT_CONFIG"].mail_account
    cur = db.execute(
        "INSERT INTO inquiries(key, dealer_id, to_email, subject, body, user_id, sent_at, status) "
        "VALUES (?,?,?,?,?,?,?, 'entwurf')",
        (key, dealer_id, to_email, subject, body, g.user["id"], now()),
    )
    inquiry_id = cur.lastrowid
    subject = with_ref(subject, inquiry_id)
    cc = [g.user["email"]] if _settings().get("kopie_an_absender", True) and g.user.get("email") else None
    try:
        msg = build_mail(account, [to_email], subject, body, reply_to=sender_address(account), cc=cc)
        message_id = smtp_send(account, msg)
    except MailNotConfigured as exc:
        db.execute("UPDATE inquiries SET status='fehler', error=?, subject=? WHERE id=?",
                   (str(exc), subject, inquiry_id))
        db.commit()
        return False, f"{exc}. Bitte das Team-Postfach in config.yaml (email_konto) eintragen."
    except Exception as exc:  # SMTP-Fehler sichtbar machen, Lauf nicht abbrechen
        db.execute("UPDATE inquiries SET status='fehler', error=?, subject=? WHERE id=?",
                   (str(exc)[:500], subject, inquiry_id))
        db.commit()
        return False, f"Versand fehlgeschlagen: {exc}"
    db.execute("UPDATE inquiries SET status='gesendet', message_id=?, subject=? WHERE id=?",
               (message_id, subject, inquiry_id))
    db.commit()
    return True, "Anfrage gesendet"


def mailto_link(to: str, subject: str, body: str) -> str:
    return f"mailto:{quote(to, safe='@')}?subject={quote(subject)}&body={quote(body)}"


# ------------------------------------------------------------- Anfrage zum Inserat

@bp.route("/inserat/<token>/anfrage", methods=["GET", "POST"])
@login_required
def listing_inquiry(token: str):
    db = get_db()
    try:
        key = token_key(token)
    except (ValueError, UnicodeDecodeError):
        abort(404)
    listing = get_listing(db, key)
    if not listing:
        abort(404)
    dealers = db.execute("SELECT * FROM dealers WHERE active=1 AND email != '' ORDER BY name").fetchall()
    if request.method == "POST":
        to = request.form.get("to", "").strip()
        subject = request.form.get("subject", "").strip()
        body = request.form.get("body", "").strip()
        if not EMAIL_RE.match(to):
            flash("Bitte eine gültige E-Mail-Adresse des Verkäufers eintragen.", "error")
        elif not subject or not body:
            flash("Betreff und Text dürfen nicht leer sein.", "error")
        else:
            ok, message = send_inquiry(db, to, subject, body, key=key)
            if ok:
                if listing["status"] in ("neu", "interessant"):
                    set_status(db, key, "angefragt", g.user["id"])
                log_activity(db, key, g.user["id"], f"hat eine Anfrage an {to} gesendet")
                db.commit()
                flash(f"{message} an {to}. Antworten erscheinen automatisch beim Fahrzeug.", "ok")
                return redirect(url_for("main.listing", token=token))
            flash(message, "error")
        form = {"to": to, "subject": subject, "body": body}
    else:
        form = {"to": listing.get("contact_email") or "", "subject": fill(template("inserat_betreff"), listing),
                "body": fill(template("inserat_text"), listing)}
    return render_template("inquiry.html", l=listing, form=form, dealers=dealers,
                           mailto=mailto_link(form["to"], form["subject"], form["body"]))


# ------------------------------------------------------------------- Händler

@bp.route("/haendler", methods=["GET", "POST"])
@login_required
def dealers():
    db = get_db()
    if request.method == "POST":
        f = request.form
        name, mail = f.get("name", "").strip(), f.get("email", "").strip()
        if not name:
            flash("Name fehlt.", "error")
        elif mail and not EMAIL_RE.match(mail):
            flash("E-Mail-Adresse ist ungültig.", "error")
        else:
            db.execute("INSERT INTO dealers(name, email, phone, website, notes, created_at) VALUES (?,?,?,?,?,?)",
                       (name, mail, f.get("phone", "").strip(), f.get("website", "").strip(),
                        f.get("notes", "").strip(), now()))
            log_activity(db, None, g.user["id"], f"hat den Händler „{name}“ angelegt")
            db.commit()
            flash(f"Händler „{name}“ gespeichert.", "ok")
            return redirect(url_for("anfragen.dealers"))
    rows = db.execute(
        """SELECT d.*, (SELECT COUNT(*) FROM inquiries i WHERE i.dealer_id = d.id) AS n_inquiries,
                  (SELECT MAX(i.sent_at) FROM inquiries i WHERE i.dealer_id = d.id) AS last_inquiry
           FROM dealers d ORDER BY d.active DESC, d.name""").fetchall()
    return render_template("dealers.html", dealers=rows)


@bp.route("/haendler/<int:did>", methods=["GET", "POST"])
@login_required
def dealer_edit(did: int):
    db = get_db()
    d = db.execute("SELECT * FROM dealers WHERE id=?", (did,)).fetchone()
    if not d:
        abort(404)
    if request.method == "POST":
        f = request.form
        if f.get("aktion") == "loeschen":
            db.execute("UPDATE dealers SET active=0 WHERE id=?", (did,))
            log_activity(db, None, g.user["id"], f"hat den Händler „{d['name']}“ deaktiviert")
        else:
            mail = f.get("email", "").strip()
            if mail and not EMAIL_RE.match(mail):
                flash("E-Mail-Adresse ist ungültig.", "error")
                return redirect(url_for("anfragen.dealer_edit", did=did))
            db.execute("UPDATE dealers SET name=?, email=?, phone=?, website=?, notes=?, active=? WHERE id=?",
                       (f.get("name", "").strip() or d["name"], mail, f.get("phone", "").strip(),
                        f.get("website", "").strip(), f.get("notes", "").strip(), int(bool(f.get("active"))), did))
        db.commit()
        flash("Gespeichert.", "ok")
        return redirect(url_for("anfragen.dealers"))
    inquiries = db.execute("SELECT * FROM inquiries WHERE dealer_id=? ORDER BY id DESC", (did,)).fetchall()
    return render_template("dealer_edit.html", d=d, inquiries=inquiries)


@bp.route("/haendler/anfrage", methods=["GET", "POST"])
@login_required
def dealer_inquiry():
    db = get_db()
    dealers = db.execute("SELECT * FROM dealers WHERE active=1 AND email != '' ORDER BY name").fetchall()
    if request.method == "POST":
        ids = {int(x) for x in request.form.getlist("dealer") if x.isdigit()}
        subject = request.form.get("subject", "").strip()
        body = request.form.get("body", "").strip()
        chosen = [d for d in dealers if d["id"] in ids]
        if not chosen:
            flash("Bitte mindestens einen Händler auswählen.", "error")
        elif not subject or not body:
            flash("Betreff und Text dürfen nicht leer sein.", "error")
        else:
            sent, errors = 0, []
            for d in chosen:  # einzeln senden – keine offenen Verteiler
                ok, message = send_inquiry(db, d["email"], subject, body, dealer_id=d["id"])
                if ok:
                    sent += 1
                else:
                    errors.append(f"{d['name']}: {message}")
                    if "email_konto" in message:
                        break
                time.sleep(float(_settings().get("pause_sek", 1.0)))
            log_activity(db, None, g.user["id"], f"hat eine Suchanfrage an {sent} Händler gesendet")
            db.commit()
            if sent:
                flash(f"Suchanfrage an {sent} Händler gesendet.", "ok")
            for e in errors:
                flash(e, "error")
            return redirect(url_for("anfragen.inquiries"))
        form = {"subject": subject, "body": body, "ids": ids}
    else:
        form = {"subject": fill(template("haendler_betreff")), "body": fill(template("haendler_text")),
                "ids": {d["id"] for d in dealers}}
    return render_template("dealer_inquiry.html", dealers=dealers, form=form)


# ------------------------------------------------------------ Anfragen & Antworten

def inquiry_rows(db, where: str = "", args: tuple = ()) -> list[dict]:
    rows = db.execute(
        f"""SELECT i.*, u.display_name AS user_name, d.name AS dealer_name, l.title AS listing_title
            FROM inquiries i LEFT JOIN users u ON u.id = i.user_id LEFT JOIN dealers d ON d.id = i.dealer_id
            LEFT JOIN listings l ON l.key = i.key {where} ORDER BY i.id DESC""", args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["replies"] = [dict(x) for x in db.execute(
            "SELECT * FROM replies WHERE inquiry_id=? ORDER BY id", (r["id"],)).fetchall()]
        for rep in d["replies"]:
            rep["attachments"] = [dict(a) for a in db.execute(
                "SELECT * FROM attachments WHERE reply_id=? ORDER BY id", (rep["id"],)).fetchall()]
        out.append(d)
    return out


@bp.route("/anfragen")
@login_required
def inquiries():
    db = get_db()
    from .db import key_token
    rows = inquiry_rows(db)
    for r in rows:
        r["token"] = key_token(r["key"]) if r["key"] else None
    return render_template("inquiries.html", inquiries=rows)


@bp.route("/anfragen/postfach", methods=["POST"])
@login_required
def check_mailbox():
    cfg = current_app.config["BOT_CONFIG"]
    try:
        n = fetch_replies(current_app.config["DB_PATH"], cfg.mail_account, attachment_dir(), log=lambda *_: None)
    except Exception as exc:
        flash(f"Postfach konnte nicht gelesen werden: {exc}", "error")
    else:
        flash(f"Postfach geprüft: {n} neue Antwort(en).", "ok")
    return redirect(request.referrer or url_for("anfragen.inquiries"))


@bp.route("/anhang/<int:aid>")
@login_required
def attachment(aid: int):
    row = get_db().execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if not row:
        abort(404)
    base = attachment_dir().resolve()
    path = Path(row["path"]).resolve()
    if base not in path.parents or not path.is_file():
        abort(404)
    return send_file(path, as_attachment=True, download_name=row["filename"],
                     mimetype=row["content_type"] or "application/octet-stream")


def attachment_dir() -> Path:
    return current_app.config["BOT_CONFIG"].output_dir / "anhaenge"


# --------------------------------------------------------- Antworten importieren

_QUOTE = re.compile(
    r"^(?:>|Am .{4,120}schrieb|On .{4,120}wrote|-{2,}\s*(?:Ursprüngliche Nachricht|Original Message)|"
    r"Von:\s|From:\s|Gesendet:\s)", re.M | re.I)


def _body_text(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    content = part.get_content()
    if part.get_content_type() == "text/html":
        content = BeautifulSoup(content, "html.parser").get_text("\n")
    content = re.sub(r"\n{3,}", "\n\n", content.replace("\r", "")).strip()
    m = _QUOTE.search(content)
    if m and m.start() > 20:
        content = content[:m.start()].rstrip()
    return content[:8000]


def process_reply(db, raw: bytes, attach_dir: Path, own_address: str = "") -> bool:
    """Eine E-Mail als Antwort auf eine Anfrage speichern. -> True, wenn neu zugeordnet."""
    msg = email.message_from_bytes(raw, policy=default_policy)
    message_id = str(msg.get("Message-ID") or "").strip() or "sha1:" + hashlib.sha1(raw).hexdigest()
    if db.execute("SELECT 1 FROM replies WHERE message_id=?", (message_id,)).fetchone():
        return False
    from_addr = parseaddr(str(msg.get("From", "")))[1].lower()
    if own_address and from_addr == own_address.lower():
        return False
    inquiry = None
    m = REF_RE.search(str(msg.get("Subject", "")))
    if m:
        inquiry = db.execute("SELECT * FROM inquiries WHERE id=?", (int(m.group(1)),)).fetchone()
    if inquiry is None:
        refs = " ".join(str(msg.get(h, "")) for h in ("In-Reply-To", "References"))
        for mid in re.findall(r"<[^>]+>", refs):
            inquiry = db.execute("SELECT * FROM inquiries WHERE message_id=?", (mid,)).fetchone()
            if inquiry:
                break
    if inquiry is None:
        return False
    sender = getaddresses([str(msg.get("From", ""))])
    sender_label = (sender[0][0] or sender[0][1]) if sender else from_addr
    cur = db.execute(
        "INSERT INTO replies(inquiry_id, message_id, from_addr, subject, body, received_at) VALUES (?,?,?,?,?,?)",
        (inquiry["id"], message_id, str(msg.get("From", "")), str(msg.get("Subject", "")), _body_text(msg), now()),
    )
    reply_id = cur.lastrowid
    for part in msg.iter_attachments():
        data = part.get_payload(decode=True) or b""
        if not data or len(data) > MAX_ATTACHMENT:
            continue
        name = secure_filename(part.get_filename() or "") or "anhang.bin"
        folder = attach_dir / str(reply_id)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        n = 1
        while target.exists():
            target = folder / f"{target.stem}_{n}{target.suffix}"
            n += 1
        target.write_bytes(data)
        db.execute("INSERT INTO attachments(reply_id, filename, path, size, content_type) VALUES (?,?,?,?,?)",
                   (reply_id, part.get_filename() or name, str(target), len(data), part.get_content_type()))
    db.execute("UPDATE inquiries SET status='beantwortet' WHERE id=?", (inquiry["id"],))
    log_activity(db, inquiry["key"], None, f"Antwort von {sender_label} erhalten")
    if inquiry["key"]:
        row = db.execute("SELECT status FROM workflow WHERE key=?", (inquiry["key"],)).fetchone()
        if (row["status"] if row else "neu") in ("neu", "interessant", "angefragt"):
            set_status(db, inquiry["key"], "antwort", None)
    db.commit()
    return True


def fetch_replies(db_path: Path, account: dict, attach_dir: Path, days: int = 45, log=print) -> int:
    """Team-Postfach (IMAP) nach Antworten auf Anfragen durchsuchen (nur lesend)."""
    from suchbot.store import connect

    password = secret(account, "passwort_env", "passwort")
    if not (account.get("imap_server") and account.get("benutzer") and password):
        raise MailNotConfigured("IMAP-Zugang (email_konto) ist nicht vollständig konfiguriert")
    since = (date.today() - timedelta(days=days)).strftime("%d-%b-%Y")
    imap = imaplib.IMAP4_SSL(account["imap_server"], int(account.get("imap_port", 993)))
    db = connect(db_path)
    new = 0
    try:
        imap.login(account["benutzer"], password)
        imap.select(account.get("antworten_ordner") or account.get("ordner") or "INBOX", readonly=True)
        _, data = imap.search(None, f'(SINCE "{since}" SUBJECT "LF10-A")')
        for mid in data[0].split():
            _, msg_data = imap.fetch(mid, "(BODY.PEEK[])")
            raw = next((p[1] for p in msg_data if isinstance(p, tuple)), None)
            if raw and process_reply(db, raw, attach_dir, own_address=sender_address(account)):
                new += 1
    finally:
        db.close()
        try:
            imap.logout()
        except Exception:
            pass
    if new:
        log(f"  {new} neue Antwort(en) auf Anfragen")
    return new
