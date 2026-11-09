"""Anmeldung, Benutzerverwaltung, CSRF-Schutz."""
from __future__ import annotations

import functools
import hmac
import re
import secrets
import time

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, session,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, log_activity, now

bp = Blueprint("auth", __name__)

ROLES = [("mitglied", "Mitglied"), ("admin", "Administrator")]
MIN_PASSWORD = 8
_failed: dict[str, list[float]] = {}   # Anmelde-Fehlversuche je IP+Benutzer
LOCK_AFTER, LOCK_SECONDS = 5, 300


# ------------------------------------------------------------------- Hilfen

def load_user() -> None:
    g.user = None
    uid = session.get("uid")
    if uid:
        row = get_db().execute("SELECT * FROM users WHERE id=? AND active=1", (uid,)).fetchone()
        if row:
            g.user = dict(row)
        else:
            session.clear()


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            nxt = request.full_path.rstrip("?") if request.method == "GET" else None
            return redirect(url_for("auth.login", next=nxt if nxt != "/" else None))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @functools.wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def csrf_protect() -> None:
    if request.method == "POST":
        sent = request.form.get("csrf", "")
        if not sent or not hmac.compare_digest(sent, session.get("csrf", "")):
            abort(400, "Sicherheitsprüfung fehlgeschlagen – Seite neu laden und erneut versuchen.")


def _valid_username(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._-]{2,40}", name))


def _check_password(pw: str) -> str | None:
    if len(pw) < MIN_PASSWORD:
        return f"Passwort muss mindestens {MIN_PASSWORD} Zeichen haben."
    return None


def create_user(db, username: str, display_name: str, password: str, role: str = "mitglied",
                email: str = "", phone: str = "") -> int:
    cur = db.execute(
        "INSERT INTO users(username, display_name, password_hash, role, email, phone, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (username.lower(), display_name, generate_password_hash(password), role, email, phone, now()),
    )
    return cur.lastrowid


def user_count(db) -> int:
    return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]


# ------------------------------------------------------------------- Routen

@bp.route("/login", methods=["GET", "POST"])
def login():
    if user_count(get_db()) == 0:
        return render_template("setup_hint.html")
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        throttle_key = f"{request.remote_addr}|{username}"
        recent = [t for t in _failed.get(throttle_key, []) if t > time.time() - LOCK_SECONDS]
        if len(recent) >= LOCK_AFTER:
            flash("Zu viele Fehlversuche – bitte in 5 Minuten erneut versuchen.", "error")
            return render_template("login.html"), 429
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            _failed.pop(throttle_key, None)
            session.clear()
            session.permanent = True
            session["uid"] = row["id"]
            db.execute("UPDATE users SET last_login=? WHERE id=?", (now(), row["id"]))
            db.commit()
            nxt = request.args.get("next") or ""
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("main.index"))
        _failed[throttle_key] = recent + [time.time()]
        flash("Benutzername oder Passwort falsch.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/einrichtung", methods=["GET", "POST"])
def setup():
    """Ersteinrichtung: erster Administrator. Nur mit dem Einrichtungs-Code aus der Konsole."""
    db = get_db()
    if user_count(db) > 0:
        return redirect(url_for("auth.login"))
    expected = current_app.config.get("SETUP_TOKEN", "")
    token = request.values.get("token", "")
    if not expected or not hmac.compare_digest(token, expected):
        return render_template("setup_hint.html"), 403
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        display = request.form.get("display_name", "").strip() or username
        pw, pw2 = request.form.get("password", ""), request.form.get("password2", "")
        err = None if _valid_username(username) else "Benutzername: 2–40 Zeichen (Buchstaben, Ziffern, . _ -)."
        err = err or _check_password(pw) or (None if pw == pw2 else "Passwörter stimmen nicht überein.")
        if err:
            flash(err, "error")
        else:
            uid = create_user(db, username, display, pw, role="admin", email=request.form.get("email", "").strip())
            log_activity(db, None, uid, "hat das Portal eingerichtet")
            db.commit()
            current_app.config["SETUP_TOKEN"] = ""
            session.clear()
            session.permanent = True
            session["uid"] = uid
            flash("Willkommen! Lege jetzt unter „Team“ die weiteren Benutzer an.", "ok")
            return redirect(url_for("main.index"))
    return render_template("setup.html", token=token)


@bp.route("/profil", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    if request.method == "POST":
        form = request.form
        if form.get("aktion") == "passwort":
            if not check_password_hash(g.user["password_hash"], form.get("old_password", "")):
                flash("Altes Passwort ist falsch.", "error")
            elif err := (_check_password(form.get("password", "")) or
                         (None if form.get("password") == form.get("password2") else "Passwörter stimmen nicht überein.")):
                flash(err, "error")
            else:
                db.execute("UPDATE users SET password_hash=? WHERE id=?",
                           (generate_password_hash(form["password"]), g.user["id"]))
                db.commit()
                flash("Passwort geändert.", "ok")
        else:
            db.execute(
                "UPDATE users SET display_name=?, email=?, phone=?, callmebot_apikey=?, notify_email=?, "
                "notify_whatsapp=? WHERE id=?",
                (form.get("display_name", "").strip() or g.user["username"], form.get("email", "").strip(),
                 form.get("phone", "").strip(), form.get("callmebot_apikey", "").strip(),
                 int(bool(form.get("notify_email"))), int(bool(form.get("notify_whatsapp"))), g.user["id"]),
            )
            db.commit()
            flash("Profil gespeichert.", "ok")
        return redirect(url_for("auth.profile"))
    return render_template("profile.html")


@bp.route("/team", methods=["GET", "POST"])
@admin_required
def users():
    db = get_db()
    if request.method == "POST":
        f = request.form
        username = f.get("username", "").strip().lower()
        err = None if _valid_username(username) else "Benutzername: 2–40 Zeichen (Buchstaben, Ziffern, . _ -)."
        err = err or _check_password(f.get("password", ""))
        if not err and db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            err = "Benutzername ist schon vergeben."
        if err:
            flash(err, "error")
        else:
            role = f.get("role") if f.get("role") in dict(ROLES) else "mitglied"
            create_user(db, username, f.get("display_name", "").strip() or username, f["password"], role,
                        f.get("email", "").strip(), f.get("phone", "").strip())
            log_activity(db, None, g.user["id"], f"hat {f.get('display_name') or username} ins Team aufgenommen")
            db.commit()
            flash(f"Benutzer „{username}“ angelegt. Zugangsdaten bitte persönlich weitergeben.", "ok")
            return redirect(url_for("auth.users"))
    rows = db.execute("SELECT * FROM users ORDER BY active DESC, display_name").fetchall()
    return render_template("users.html", users=rows, roles=ROLES)


@bp.route("/team/<int:uid>", methods=["GET", "POST"])
@admin_required
def user_edit(uid: int):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not user:
        abort(404)
    if request.method == "POST":
        f = request.form
        role = f.get("role") if f.get("role") in dict(ROLES) else user["role"]
        active = int(bool(f.get("active")))
        if uid == g.user["id"] and (role != "admin" or not active):
            flash("Du kannst dir selbst die Admin-Rechte nicht entziehen.", "error")
            return redirect(url_for("auth.user_edit", uid=uid))
        db.execute("UPDATE users SET display_name=?, email=?, phone=?, role=?, active=? WHERE id=?",
                   (f.get("display_name", "").strip() or user["username"], f.get("email", "").strip(),
                    f.get("phone", "").strip(), role, active, uid))
        if f.get("password"):
            if err := _check_password(f["password"]):
                flash(err, "error")
                db.rollback()
                return redirect(url_for("auth.user_edit", uid=uid))
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(f["password"]), uid))
        db.commit()
        flash("Gespeichert.", "ok")
        return redirect(url_for("auth.users"))
    return render_template("user_edit.html", u=user, roles=ROLES)
