"""Übersicht, Fahrzeug-Detailseite, Status/Kommentare, manuelle Erfassung, Suchläufe."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file,
                   url_for)

from suchbot import whatsapp
from suchbot.extract import listing_key
from suchbot.models import KNAPP_UEBER, PRUEFEN, TREFFER
from suchbot.report import fmt_eur

from .auth import login_required
from .db import (LISTING_SELECT, STATUS_LABEL, STATUSES, get_db, get_listing, key_token, latest_run,
                 listing_dict, log_activity, now, set_status, token_key)
from .inquiries import inquiry_rows
from .jobs import record_manual_listing

bp = Blueprint("main", __name__)

VIEWS = [("aktiv", "Alle aktiven"), (TREFFER, "Treffer"), (KNAPP_UEBER, "Knapp über Budget"),
         (PRUEFEN, "Prüfen"), ("bearbeitung", "In Bearbeitung"), ("alle", "Alles inkl. aussortierte")]


def _key_from_token(token: str) -> str:
    try:
        return token_key(token)
    except (ValueError, UnicodeDecodeError):
        abort(404)


def portal_link(token: str) -> str:
    base = str((current_app.config["BOT_CONFIG"].portal or {}).get("basis_url") or "").rstrip("/")
    return f"{base}{url_for('main.listing', token=token)}" if base else ""


def _stale_info(rows: list[dict], run: dict | None) -> None:
    """Inserate markieren, die beim letzten erfolgreichen Abruf ihrer Quelle nicht mehr dabei waren."""
    if not run:
        return
    ok_sources = {s.get("name") for s in (run["summary"].get("sources") or []) if s.get("ok") and s.get("pages")}
    for r in rows:
        r["stale"] = bool(not r.get("manual") and r.get("source") in ok_sources
                          and (r.get("last_seen") or "") < (run.get("started_at") or ""))


@bp.route("/")
@login_required
def index():
    db = get_db()
    view = request.args.get("ansicht", "aktiv")
    status = request.args.get("status", "")
    assignee = request.args.get("zustaendig", "")
    q = request.args.get("q", "").strip()
    show_closed = request.args.get("abgelehnte") == "1"

    where, args = [], []
    if view == "aktiv":
        where.append("(l.category IN ('treffer','knapp_ueber','pruefen') OR l.manual = 1)")
    elif view in (TREFFER, KNAPP_UEBER, PRUEFEN):
        where.append("l.category = ?")
        args.append(view)
    elif view == "bearbeitung":
        where.append("COALESCE(w.status,'neu') NOT IN ('neu','abgelehnt')")
    if status in STATUS_LABEL:
        where.append("COALESCE(w.status,'neu') = ?")
        args.append(status)
    elif not show_closed and view != "alle":
        where.append("COALESCE(w.status,'neu') != 'abgelehnt'")
    if assignee == "ich":
        where.append("w.assignee_id = ?")
        args.append(g.user["id"])
    elif assignee == "keiner":
        where.append("w.assignee_id IS NULL")
    elif assignee.isdigit():
        where.append("w.assignee_id = ?")
        args.append(int(assignee))
    if q:
        where.append("(l.title LIKE ? OR l.location LIKE ? OR l.vtype LIKE ? OR l.source LIKE ?)")
        args += [f"%{q}%"] * 4
    sql = LISTING_SELECT + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY (COALESCE(w.status,'neu') = 'abgelehnt'), l.score DESC, l.price_gross ASC LIMIT 500"
    rows = [listing_dict(r) for r in db.execute(sql, args).fetchall()]

    run = latest_run(db)
    _stale_info(rows, run)
    since = run["started_at"] if run else ""
    for r in rows:
        r["is_new"] = bool(since and (r.get("first_seen") or "") >= since and r["category"] != "verworfen")
        r["share"] = whatsapp.share_url(whatsapp.listing_text(r, portal_link=portal_link(r["token"])))

    counts = dict(db.execute("SELECT category, COUNT(*) FROM listings GROUP BY category").fetchall())
    in_work = db.execute("SELECT COUNT(*) FROM workflow WHERE status NOT IN ('neu','abgelehnt')").fetchone()[0]
    n_new = db.execute("SELECT COUNT(*) FROM listings WHERE category != 'verworfen' AND first_seen >= ?",
                       (since,)).fetchone()[0] if since else 0
    users = db.execute("SELECT id, display_name FROM users WHERE active=1 ORDER BY display_name").fetchall()
    activity = db.execute(
        """SELECT a.*, u.display_name AS user_name, l.title AS listing_title FROM activity a
           LEFT JOIN users u ON u.id = a.user_id LEFT JOIN listings l ON l.key = a.key
           ORDER BY a.id DESC LIMIT 12""").fetchall()
    activity = [dict(a, token=key_token(a["key"]) if a["key"] else None) for a in activity]

    top = [r for r in rows if r["category"] in (TREFFER, KNAPP_UEBER) and r["status"] != "abgelehnt"][:5]
    digest = [f"🚒 LF10-Suche – Stand {datetime.now():%d.%m.%Y}: {counts.get(TREFFER, 0)} Treffer, "
              f"{counts.get(KNAPP_UEBER, 0)} knapp über Budget, {counts.get(PRUEFEN, 0)} zu prüfen."]
    for r in top:
        digest.append(f"• {r['vtype']} · Bj. {r.get('year') or '?'} · {fmt_eur(r.get('price')) or 'Preis ?'} · "
                      f"{r.get('location') or '?'}\n  {portal_link(r['token']) or r['url']}")
    return render_template(
        "index.html", rows=rows, views=VIEWS, view=view, status=status, assignee=assignee, q=q,
        show_closed=show_closed, users=users, counts=counts, in_work=in_work, n_new=n_new, run=run,
        activity=activity, digest_share=whatsapp.share_url("\n".join(digest)))


@bp.route("/inserat/<token>")
@login_required
def listing(token: str):
    db = get_db()
    key = _key_from_token(token)
    l = get_listing(db, key)
    if not l:
        abort(404)
    _stale_info([l], latest_run(db))
    comments = db.execute(
        """SELECT c.*, u.display_name AS user_name FROM comments c LEFT JOIN users u ON u.id = c.user_id
           WHERE c.key=? ORDER BY c.id""", (key,)).fetchall()
    activity = db.execute(
        """SELECT a.*, u.display_name AS user_name FROM activity a LEFT JOIN users u ON u.id = a.user_id
           WHERE a.key=? ORDER BY a.id DESC LIMIT 50""", (key,)).fetchall()
    users = db.execute("SELECT id, display_name FROM users WHERE active=1 ORDER BY display_name").fetchall()
    share = whatsapp.share_url(whatsapp.listing_text(l, portal_link=portal_link(token)))
    return render_template("listing.html", l=l, comments=comments, activity=activity, users=users,
                           statuses=STATUSES, inquiries=inquiry_rows(db, "WHERE i.key = ?", (key,)), share=share)


@bp.route("/inserat/<token>/status", methods=["POST"])
@login_required
def listing_status(token: str):
    db = get_db()
    key = _key_from_token(token)
    l = get_listing(db, key)
    if not l:
        abort(404)
    status = request.form.get("status", l["status"])
    if status not in STATUS_LABEL:
        abort(400)
    raw_assignee = request.form.get("assignee", "")
    assignee = None
    if raw_assignee.isdigit():
        if not db.execute("SELECT 1 FROM users WHERE id=? AND active=1", (int(raw_assignee),)).fetchone():
            abort(400)
        assignee = int(raw_assignee)
    old = set_status(db, key, status, g.user["id"], assignee_id=assignee)
    if old != status:
        log_activity(db, key, g.user["id"], f"Status: {STATUS_LABEL.get(old, old)} → {STATUS_LABEL[status]}")
    if assignee != l["assignee_id"]:
        name = db.execute("SELECT display_name FROM users WHERE id=?", (assignee,)).fetchone() if assignee else None
        log_activity(db, key, g.user["id"], f"Zuständig: {name[0] if name else 'niemand'}")
    note = request.form.get("comment", "").strip()
    if note:
        db.execute("INSERT INTO comments(key, user_id, text, created_at) VALUES (?,?,?,?)",
                   (key, g.user["id"], note[:5000], now()))
    db.commit()
    flash("Gespeichert.", "ok")
    return redirect(url_for("main.listing", token=token))


@bp.route("/inserat/<token>/kommentar", methods=["POST"])
@login_required
def listing_comment(token: str):
    db = get_db()
    key = _key_from_token(token)
    if not get_listing(db, key):
        abort(404)
    text = request.form.get("text", "").strip()
    if text:
        db.execute("INSERT INTO comments(key, user_id, text, created_at) VALUES (?,?,?,?)",
                   (key, g.user["id"], text[:5000], now()))
        log_activity(db, key, g.user["id"], "hat kommentiert")
        db.commit()
    return redirect(url_for("main.listing", token=token) + "#kommentare")


@bp.route("/erfassen", methods=["GET", "POST"])
@login_required
def manual():
    form = request.form if request.method == "POST" else {}
    if request.method == "POST":
        errors = []
        if not form.get("title", "").strip():
            errors.append("Bezeichnung fehlt.")
        url = form.get("url", "").strip()
        if url and not url.startswith(("http://", "https://")):
            errors.append("Link muss mit http:// oder https:// beginnen.")
        for field, label in (("price", "Preis"), ("year", "Baujahr"), ("km", "Kilometer")):
            v = form.get(field, "").replace(".", "").strip()
            if v and not v.isdigit():
                errors.append(f"{label} bitte als Zahl eingeben.")
        if url and not errors:
            existing = get_listing(get_db(), listing_key(url))
            if existing:
                flash("Dieses Inserat ist schon im Portal.", "ok")
                return redirect(url_for("main.listing", token=existing["token"]))
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            data = {k: form.get(k, "").replace(".", "").strip() if k in ("price", "year", "km") else form.get(k, "")
                    for k in ("title", "url", "price", "year", "km", "location", "notes", "contact_email", "price_net")}
            key = record_manual_listing(current_app.config["DB_PATH"], current_app.config["BOT_CONFIG"], data,
                                        g.user["id"])
            flash("Fahrzeug erfasst.", "ok")
            return redirect(url_for("main.listing", token=key_token(key)))
    return render_template("manual.html", form=form)


# ------------------------------------------------------------------ Suchläufe

@bp.route("/laeufe")
@login_required
def runs():
    db = get_db()
    rows = []
    for r in db.execute("SELECT id, started_at, finished_at, triggered_by, ok, summary FROM runs "
                        "ORDER BY id DESC LIMIT 30").fetchall():
        d = dict(r)
        try:
            d["summary"] = json.loads(d["summary"] or "{}")
        except ValueError:
            d["summary"] = {}
        rows.append(d)
    return render_template("runs.html", runs=rows, latest=latest_run(db), jobs=current_app.extensions["jobs"])


@bp.route("/laeufe/<int:rid>")
@login_required
def run_log(rid: int):
    row = get_db().execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    return render_template("run_log.html", r=row)


@bp.route("/laeufe/start", methods=["POST"])
@login_required
def run_start():
    jobs = current_app.extensions["jobs"]
    db = get_db()
    cooldown = int((current_app.config["BOT_CONFIG"].portal or {}).get("manuelle_suche_sperre_minuten", 30))
    last = db.execute("SELECT started_at FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if (g.user["role"] != "admin" and last and last[0] and
            datetime.fromisoformat(last[0]) > datetime.now() - timedelta(minutes=cooldown)):
        flash(f"Der letzte Suchlauf ist weniger als {cooldown} Minuten her – die Portale nicht unnötig belasten.",
              "error")
    elif jobs.start_run(f"manuell ({g.user['display_name']})"):
        log_activity(db, None, g.user["id"], "hat einen Suchlauf gestartet")
        db.commit()
        flash("Suchlauf gestartet – das dauert einige Minuten. Die Seite zeigt den Fortschritt.", "ok")
    else:
        flash("Es läuft bereits ein Suchlauf.", "error")
    return redirect(url_for("main.runs"))


@bp.route("/bericht")
@login_required
def report():
    path = current_app.config["BOT_CONFIG"].output_dir / "bericht.html"
    if not path.exists():
        flash("Noch kein Bericht vorhanden – zuerst einen Suchlauf starten.", "error")
        return redirect(url_for("main.runs"))
    return send_file(path, mimetype="text/html")


@bp.route("/gesund")
def health():
    return {"status": "ok", "zeit": now()}
