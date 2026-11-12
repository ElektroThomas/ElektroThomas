#!/usr/bin/env python3
"""LF10-Suchportal starten.

  python portal.py                       Portal starten (Standard: Port 8080, im ganzen Netzwerk erreichbar)
  python portal.py --port 9000           anderer Port
  python portal.py benutzer NAME --admin Benutzer anlegen bzw. Passwort zurücksetzen (fragt nach Passwort)
"""
import argparse
import getpass
import logging
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _log_to_file(path_arg: str) -> None:
    """Ausgaben in eine Datei umleiten (für den Start im Hintergrund per Aufgabenplanung)."""
    path = Path(path_arg)
    if not path.is_absolute():
        path = HERE / path
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 5 * 1024 * 1024:  # einfache Rotation ab 5 MB
        path.replace(path.with_suffix(path.suffix + ".1"))
    stream = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def log(msg: str) -> None:
    print(f"{datetime.now():%d.%m.%Y %H:%M:%S}  {msg}", flush=True)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass
    ap = argparse.ArgumentParser(description="LF10-Suchportal (Team-Weboberfläche)")
    ap.add_argument("--config", default=str(HERE / "config.yaml"))
    ap.add_argument("--host", default=None, help="Standard aus config.yaml (portal.host) oder 0.0.0.0")
    ap.add_argument("--port", type=int, default=None, help="Standard aus config.yaml (portal.port) oder 8080")
    ap.add_argument("--logdatei", default=None,
                    help="Ausgaben in diese Datei schreiben (relativ zum Programmordner), z. B. ausgabe/portal.log")
    sub = ap.add_subparsers(dest="cmd")
    u = sub.add_parser("benutzer", help="Benutzer anlegen oder Passwort zurücksetzen")
    u.add_argument("name")
    u.add_argument("--admin", action="store_true")
    u.add_argument("--anzeigename", default="")
    args = ap.parse_args()
    if args.logdatei:
        _log_to_file(args.logdatei)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s  %(name)s: %(message)s", datefmt="%d.%m.%Y %H:%M:%S")

    from suchportal import create_app
    from suchportal.auth import MIN_PASSWORD, create_user
    from suchportal.db import get_db

    if args.cmd == "benutzer":
        app = create_app(args.config, start_jobs=False, log=lambda *_: None)
        pw = getpass.getpass(f"Passwort für {args.name} (mind. {MIN_PASSWORD} Zeichen): ")
        if len(pw) < MIN_PASSWORD or pw != getpass.getpass("Wiederholen: "):
            print("Abbruch: Passwort zu kurz oder ungleich.")
            return 1
        from werkzeug.security import generate_password_hash
        with app.app_context():
            db = get_db()
            row = db.execute("SELECT id FROM users WHERE username=?", (args.name.lower(),)).fetchone()
            if row:
                db.execute("UPDATE users SET password_hash=?, active=1 WHERE id=?",
                           (generate_password_hash(pw), row["id"]))
                print(f"Passwort von {args.name} zurückgesetzt.")
            else:
                create_user(db, args.name, args.anzeigename or args.name, pw, "admin" if args.admin else "mitglied")
                print(f"Benutzer {args.name} angelegt{' (Administrator)' if args.admin else ''}.")
            db.commit()
        return 0

    app = create_app(args.config, log=log)
    portal = app.config["BOT_CONFIG"].portal or {}
    host = args.host or portal.get("host") or "0.0.0.0"
    port = args.port or int(portal.get("port") or 8080)
    log(f"LF10-Suchportal läuft auf http://{'localhost' if host in ('0.0.0.0', '::') else host}:{port}"
        f"{'' if args.logdatei else '  (Beenden mit Strg+C)'}")
    from waitress import serve
    serve(app, host=host, port=port, threads=8)
    return 0


if __name__ == "__main__":
    sys.exit(main())
