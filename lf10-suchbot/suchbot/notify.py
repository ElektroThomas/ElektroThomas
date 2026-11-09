"""Benachrichtigung über neue Treffer per E-Mail (SMTP) und/oder Telegram."""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from html import escape

import requests

from .models import Listing
from .report import fmt_eur


def _secret(cfg: dict, key_env: str, key_plain: str) -> str:
    env = cfg.get(key_env)
    if env and os.environ.get(env):
        return os.environ[env]
    return str(cfg.get(key_plain) or "")


def _line(x: Listing) -> str:
    price = fmt_eur(x.price) + (" netto" if x.price_net else "") if x.price else "Preis ?"
    drop = f" (vorher {fmt_eur(x.previous_price)})" if x.previous_price else ""
    return f"[{x.score}] {x.vtype} · Bj. {x.year or '?'} · {price}{drop} · {x.location or 'Ort ?'}"


def send_email(cfg: dict, items: list[Listing], log=print) -> None:
    password = _secret(cfg, "passwort_env", "passwort")
    recipients = cfg.get("empfaenger") or []
    if isinstance(recipients, str):
        recipients = [recipients]
    if not (cfg.get("smtp_server") and recipients):
        log("  E-Mail: smtp_server/empfaenger fehlen – übersprungen")
        return
    msg = EmailMessage()
    msg["Subject"] = f"LF10-Suchbot: {len(items)} neue/geänderte Treffer"
    msg["From"] = cfg.get("absender") or cfg.get("benutzer")
    msg["To"] = ", ".join(recipients)
    msg.set_content("\n\n".join(f"{x.title}\n{_line(x)}\n{x.url}" for x in items))
    rows = "".join(
        f'<li><a href="{escape(x.url)}">{escape(x.title)}</a><br>{escape(_line(x))}</li>' for x in items
    )
    msg.add_alternative(f"<h3>Neue Treffer</h3><ul>{rows}</ul>", subtype="html")
    port = int(cfg.get("smtp_port", 587))
    if port == 465:
        smtp = smtplib.SMTP_SSL(cfg["smtp_server"], port, timeout=30)
    else:
        smtp = smtplib.SMTP(cfg["smtp_server"], port, timeout=30)
        smtp.starttls()
    with smtp:
        if cfg.get("benutzer"):
            smtp.login(cfg["benutzer"], password)
        smtp.send_message(msg)
    log(f"  E-Mail an {', '.join(recipients)} gesendet")


def send_telegram(cfg: dict, items: list[Listing], log=print) -> None:
    token = _secret(cfg, "bot_token_env", "bot_token")
    chat_id = str(cfg.get("chat_id") or "")
    if not (token and chat_id):
        log("  Telegram: bot_token/chat_id fehlen – übersprungen")
        return
    chunks, cur = [], f"<b>LF10-Suchbot: {len(items)} neue/geänderte Treffer</b>\n"
    for x in items:
        entry = f'\n<a href="{escape(x.url)}">{escape(x.title[:90])}</a>\n{escape(_line(x))}\n'
        if len(cur) + len(entry) > 3800:
            chunks.append(cur)
            cur = ""
        cur += entry
    chunks.append(cur)
    for text in chunks:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"},
            timeout=30,
        )
        r.raise_for_status()
    log("  Telegram-Nachricht gesendet")


def notify(cfg: dict, items: list[Listing], log=print) -> bool:
    """-> True, wenn mindestens ein Kanal erfolgreich war."""
    sent = False
    for name, fn in (("email", send_email), ("telegram", send_telegram)):
        sub = cfg.get(name) or {}
        if not sub.get("aktiv"):
            continue
        try:
            fn(sub, items, log)
            sent = True
        except Exception as exc:  # Benachrichtigung darf den Lauf nie abbrechen
            log(f"  {name}: Versand fehlgeschlagen – {exc}")
    return sent
