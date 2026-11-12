"""LF10-Suchportal: Web-Oberfläche, in der mehrere Personen gemeinsam an den Treffern arbeiten."""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, g, has_request_context, request
from flask.sessions import SecureCookieSessionInterface

from suchbot import whatsapp
from suchbot.config import load_config
from suchbot.report import fmt_eur, fmt_int

from . import auth, inquiries, views
from .db import STATUS_LABEL, STATUSES, close_db, get_db, init_db
from .jobs import Jobs

HERE = Path(__file__).resolve().parent.parent


def _secret_key(output_dir: Path) -> str:
    if os.environ.get("LF10_PORTAL_SECRET"):
        return os.environ["LF10_PORTAL_SECRET"]
    path = output_dir / "portal_secret.key"
    if not path.exists():
        output_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text(encoding="utf-8").strip()


def _fmt_dt(value: str | None, with_time: bool = True) -> str:
    if not value:
        return ""
    try:
        d = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    return d.strftime("%d.%m.%Y %H:%M" if with_time else "%d.%m.%Y")


def _fmt_size(n: int | None) -> str:
    n = int(n or 0)
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 / 1024:.1f} MB".replace(".", ",")


class _RequestAwareSessions(SecureCookieSessionInterface):
    def get_cookie_secure(self, app) -> bool:
        return bool(has_request_context() and request.is_secure)


def create_app(config_path: str | Path | None = None, start_jobs: bool = True, log=print) -> Flask:
    config_path = Path(config_path or HERE / "config.yaml").resolve()
    cfg = load_config(config_path)
    db_path = cfg.output_dir / "suchbot.db"
    init_db(db_path)
    portal = cfg.portal or {}

    app = Flask(__name__)
    app.config.update(
        BOT_CONFIG=cfg,
        CONFIG_PATH=config_path,
        DB_PATH=db_path,
        SECRET_KEY=_secret_key(cfg.output_dir),
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        PORTAL_TITLE=portal.get("titel") or "LF10-Suchportal",
    )
    # Secure-Cookie nur, wenn die Anfrage wirklich über HTTPS kam: So klappt die Anmeldung sowohl über
    # die HTTPS-Adresse (Tailscale/Caddy) als auch per http://PC-Name:8080 im eigenen Netz.
    app.session_interface = _RequestAwareSessions()
    if portal.get("hinter_proxy"):
        # hinter Caddy/nginx: echte Client-IP und https-Schema aus den Proxy-Headern übernehmen
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.teardown_appcontext(close_db)
    app.before_request(auth.load_user)
    app.before_request(auth.csrf_protect)
    app.register_blueprint(auth.bp)
    app.register_blueprint(views.bp)
    app.register_blueprint(inquiries.bp)
    app.jinja_env.filters.update(eur=fmt_eur, num=fmt_int, dt=_fmt_dt, filesize=_fmt_size,
                                 date=lambda v: _fmt_dt(v, with_time=False))

    jobs = Jobs(config_path, db_path, log=log)
    app.extensions["jobs"] = jobs

    @app.context_processor
    def _globals():
        return {
            "csrf_token": auth.csrf_token,
            "user": g.get("user"),
            "portal_title": app.config["PORTAL_TITLE"],
            "status_label": STATUS_LABEL,
            "statuses": STATUSES,
            "jobs": jobs,
            "wa_share": whatsapp.share_url,
        }

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    with app.app_context():
        if auth.user_count(get_db()) == 0:
            token = secrets.token_urlsafe(16)
            app.config["SETUP_TOKEN"] = token
            base = str(portal.get("basis_url") or "http://localhost:8080").rstrip("/")
            hint = f"{base}/einrichtung?token={token}"
            (cfg.output_dir / "ersteinrichtung.txt").write_text(
                f"Ersteinrichtung des LF10-Suchportals (gilt bis zum Neustart):\n{hint}\n", encoding="utf-8")
            log("=" * 70)
            log("ERSTEINRICHTUNG: Noch kein Benutzer vorhanden. Administrator anlegen unter:")
            log(f"  {hint}")
            log(f"  (läuft das Portal unter einer anderen Adresse: dort /einrichtung?token={token} öffnen)")
            log("=" * 70)

    if start_jobs:
        jobs.start_scheduler()
    return app
