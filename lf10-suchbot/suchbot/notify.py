"""Versand: E-Mail (SMTP), Telegram und WhatsApp – für Benachrichtigungen und Anfragen."""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from html import escape

import requests

from . import whatsapp
from .models import Listing
from .report import fmt_eur


def secret(cfg: dict, key_env: str, key_plain: str) -> str:
    env = cfg.get(key_env)
    if env and os.environ.get(env):
        return os.environ[env]
    return str(cfg.get(key_plain) or "")


# ------------------------------------------------------------------------ E-Mail

class MailNotConfigured(Exception):
    pass


def sender_address(account: dict) -> str:
    return str(account.get("absender") or account.get("benutzer") or "")


def build_mail(account: dict, to: list[str], subject: str, text: str, html: str | None = None,
               reply_to: str | None = None, cc: list[str] | None = None) -> EmailMessage:
    sender = sender_address(account)
    if not sender:
        raise MailNotConfigured("Kein Absender (email_konto.absender) konfiguriert")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((account.get("absender_name") or "", sender)) if account.get("absender_name") else sender
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if reply_to:
        msg["Reply-To"] = reply_to
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or None)
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    return msg


def smtp_send(account: dict, msg: EmailMessage) -> str:
    """Versendet die Nachricht, gibt die Message-ID zurück."""
    if not account.get("smtp_server"):
        raise MailNotConfigured("Kein SMTP-Server (email_konto.smtp_server) konfiguriert")
    password = secret(account, "passwort_env", "passwort")
    port = int(account.get("smtp_port", 587))
    if port == 465:
        smtp = smtplib.SMTP_SSL(account["smtp_server"], port, timeout=30)
    else:
        smtp = smtplib.SMTP(account["smtp_server"], port, timeout=30)
        smtp.starttls()
    with smtp:
        if account.get("benutzer"):
            smtp.login(account["benutzer"], password)
        smtp.send_message(msg)
    return str(msg["Message-ID"])


# ------------------------------------------------------------- Benachrichtigung

def item_line(x: Listing | dict) -> str:
    g = (lambda k: x.get(k)) if isinstance(x, dict) else (lambda k: getattr(x, k))
    price = g("price")
    price_s = (fmt_eur(price) + (" netto" if g("price_net") else "")) if price else "Preis ?"
    drop = f" (vorher {fmt_eur(g('previous_price'))})" if g("previous_price") else ""
    return f"[{g('score')}] {g('vtype')} · Bj. {g('year') or '?'} · {price_s}{drop} · {g('location') or 'Ort ?'}"


def send_email(cfg: dict, items: list, log=print, recipients: list[str] | None = None,
               link_fn=None) -> None:
    recipients = recipients if recipients is not None else (cfg.get("empfaenger") or [])
    if isinstance(recipients, str):
        recipients = [recipients]
    if not recipients:
        log("  E-Mail: keine Empfänger – übersprungen")
        return
    link = link_fn or (lambda x: x["url"] if isinstance(x, dict) else x.url)
    title = (lambda x: x["title"] if isinstance(x, dict) else x.title)
    text = "\n\n".join(f"{title(x)}\n{item_line(x)}\n{link(x)}" for x in items)
    rows = "".join(f'<li><a href="{escape(link(x))}">{escape(title(x))}</a><br>{escape(item_line(x))}</li>'
                   for x in items)
    for rcpt in recipients:  # einzeln senden, damit keine Adressen offengelegt werden
        msg = build_mail(cfg, [rcpt], f"LF10-Suchbot: {len(items)} neue/geänderte Treffer", text,
                         html=f"<h3>Neue Treffer</h3><ul>{rows}</ul>")
        smtp_send(cfg, msg)
    log(f"  E-Mail an {len(recipients)} Empfänger gesendet")


def send_telegram(cfg: dict, items: list, log=print) -> None:
    token = secret(cfg, "bot_token_env", "bot_token")
    chat_id = str(cfg.get("chat_id") or "")
    if not (token and chat_id):
        log("  Telegram: bot_token/chat_id fehlen – übersprungen")
        return
    title = (lambda x: x["title"] if isinstance(x, dict) else x.title)
    url = (lambda x: x["url"] if isinstance(x, dict) else x.url)
    chunks, cur = [], f"<b>LF10-Suchbot: {len(items)} neue/geänderte Treffer</b>\n"
    for x in items:
        entry = f'\n<a href="{escape(url(x))}">{escape(title(x)[:90])}</a>\n{escape(item_line(x))}\n'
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


def notify(cfg: dict, items: list, log=print, whatsapp_cfg: dict | None = None,
           extra_email: list[str] | None = None, whatsapp_recipients: list[dict] | None = None,
           link_fn=None) -> bool:
    """Benachrichtigt über alle aktiven Kanäle. -> True, wenn mindestens ein Kanal erfolgreich war.

    extra_email / whatsapp_recipients: zusätzliche Empfänger (z. B. Portal-Benutzer)."""
    sent = False
    email_cfg = cfg.get("email") or {}
    email_rcpts = list(email_cfg.get("empfaenger") or []) if email_cfg.get("aktiv") else []
    email_rcpts += [e for e in (extra_email or []) if e and e not in email_rcpts]
    jobs = []
    if email_rcpts:
        jobs.append(("E-Mail", lambda: send_email(email_cfg, items, log, recipients=email_rcpts, link_fn=link_fn)))
    if (cfg.get("telegram") or {}).get("aktiv"):
        jobs.append(("Telegram", lambda: send_telegram(cfg["telegram"], items, log)))
    wcfg = whatsapp_cfg or {}
    if whatsapp.provider(wcfg) != "aus":
        recipients = list(whatsapp_recipients or []) + list(wcfg.get("empfaenger") or [])
        text = whatsapp.items_text(items, link_fn=link_fn)
        jobs.append(("WhatsApp", lambda: whatsapp.send(wcfg, recipients, text, log)))
    for name, job in jobs:
        try:
            job()
            sent = True
        except Exception as exc:  # Benachrichtigung darf den Lauf nie abbrechen
            log(f"  {name}: Versand fehlgeschlagen – {exc}")
    return sent
