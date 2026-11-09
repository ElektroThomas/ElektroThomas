"""WhatsApp: Teilen-Links (ohne Einrichtung) und automatische Nachrichten.

Anbieter für automatische Nachrichten (whatsapp.anbieter in config.yaml):
  aus        – nur Teilen-Links im Portal (Standard)
  callmebot  – kostenloser Dienst, jede Person holt sich einmalig einen eigenen API-Key
               (laut Anbieter nur für private Nutzung; Nachrichten laufen über den Dienst)
  cloud_api  – offizielle WhatsApp Business Cloud API von Meta (Business-Konto, Telefonnummer,
               freigegebene Nachrichtenvorlage). Optional Versand in eine Gruppe (Groups API,
               muss von Meta freigeschaltet sein).
"""
from __future__ import annotations

import os
from urllib.parse import quote

import requests

from .report import fmt_eur

MAX_ITEMS = 5


def provider(cfg: dict) -> str:
    return str((cfg or {}).get("anbieter") or "aus").lower()


def share_url(text: str) -> str:
    """Link, der WhatsApp mit vorausgefülltem Text öffnet – Chat oder Gruppe wählt man selbst."""
    return "https://wa.me/?text=" + quote(text, safe="")


def _g(x, k):
    return x.get(k) if isinstance(x, dict) else getattr(x, k, None)


def listing_text(x, link: str | None = None, portal_link: str | None = None) -> str:
    price = _g(x, "price")
    price_s = (fmt_eur(price) + (" netto" if _g(x, "price_net") else "")) if price else "Preis auf Anfrage"
    lines = [
        f"🚒 *{_g(x, 'vtype') or 'Löschfahrzeug'}* – {_g(x, 'title')}",
        f"Bj. {_g(x, 'year') or '?'} · {price_s} · {_g(x, 'location') or 'Ort ?'} · Score {_g(x, 'score')}",
        link or _g(x, "url") or "",
    ]
    if portal_link:
        lines.append(f"Im Portal: {portal_link}")
    return "\n".join(line for line in lines if line)


def items_text(items: list, link_fn=None, header: str | None = None) -> str:
    link_fn = link_fn or (lambda x: _g(x, "url"))
    head = header or f"🚒 LF10-Suchbot: {len(items)} neue/geänderte Treffer"
    parts = [head]
    for x in items[:MAX_ITEMS]:
        price = _g(x, "price")
        price_s = fmt_eur(price) + (" netto" if _g(x, "price_net") else "") if price else "Preis ?"
        drop = f" (vorher {fmt_eur(_g(x, 'previous_price'))})" if _g(x, "previous_price") else ""
        parts.append(f"• {_g(x, 'vtype')} · Bj. {_g(x, 'year') or '?'} · {price_s}{drop} · "
                     f"{_g(x, 'location') or 'Ort ?'}\n  {str(_g(x, 'title'))[:70]}\n  {link_fn(x)}")
    if len(items) > MAX_ITEMS:
        parts.append(f"… und {len(items) - MAX_ITEMS} weitere")
    return "\n\n".join(parts)


def normalize_phone(phone: str) -> str:
    """'0170 1234567' -> '+491701234567' (deutsche Nummern), sonst nur Ziffern mit '+'."""
    digits = "".join(c for c in phone if c.isdigit() or c == "+")
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    elif digits.startswith("0"):
        digits = "+49" + digits[1:]
    elif digits and not digits.startswith("+"):
        digits = "+" + digits
    return digits


def send_callmebot(phone: str, apikey: str, text: str, timeout: float = 30) -> None:
    r = requests.get(
        "https://api.callmebot.com/whatsapp.php",
        params={"phone": normalize_phone(phone), "text": text[:1500], "apikey": apikey},
        timeout=timeout,
    )
    if r.status_code >= 400 or "error" in r.text[:300].lower():
        raise RuntimeError(f"CallMeBot HTTP {r.status_code}: {r.text[:200]}")


def send_cloud_api(cfg: dict, text: str, to: str | None = None) -> None:
    """Meta WhatsApp Cloud API. Mit gruppe_id: Textnachricht in die Gruppe.
    Sonst an eine Nummer per freigegebener Vorlage (Parameter 1 = Text, max. 1024 Zeichen)."""
    token = os.environ.get(cfg.get("token_env") or "", "") or str(cfg.get("token") or "")
    phone_id = str(cfg.get("phone_number_id") or "")
    if not (token and phone_id):
        raise RuntimeError("cloud_api: phone_number_id/token fehlen")
    url = f"https://graph.facebook.com/{cfg.get('api_version', 'v21.0')}/{phone_id}/messages"
    if cfg.get("gruppe_id"):
        payload = {"messaging_product": "whatsapp", "recipient_type": "group", "to": str(cfg["gruppe_id"]),
                   "type": "text", "text": {"body": text[:4000], "preview_url": False}}
    else:
        payload = {
            "messaging_product": "whatsapp", "to": normalize_phone(to or "").lstrip("+"), "type": "template",
            "template": {
                "name": cfg.get("vorlage", "lf10_treffer"),
                "language": {"code": cfg.get("sprache", "de")},
                "components": [{"type": "body", "parameters": [
                    {"type": "text", "text": text.replace("\n", " · ")[:1000]}]}],
            },
        }
    r = requests.post(url, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"Cloud API HTTP {r.status_code}: {r.text[:300]}")


def send(cfg: dict, recipients: list[dict], text: str, log=print) -> int:
    """recipients: [{'name', 'telefon', 'callmebot_apikey'}]. -> Anzahl erfolgreicher Nachrichten."""
    prov = provider(cfg)
    ok = 0
    if prov == "cloud_api":
        ccfg = cfg.get("cloud_api") or {}
        if ccfg.get("gruppe_id"):
            send_cloud_api(ccfg, text)
            log("  WhatsApp: Nachricht in die Gruppe gesendet")
            return 1
        targets = [r for r in recipients if r.get("telefon")]
        for r in targets:
            try:
                send_cloud_api(ccfg, text, to=r["telefon"])
                ok += 1
            except Exception as exc:
                log(f"  WhatsApp an {r.get('name') or r['telefon']}: {exc}")
    elif prov == "callmebot":
        targets = [r for r in recipients if r.get("telefon") and r.get("callmebot_apikey")]
        for r in targets:
            try:
                send_callmebot(r["telefon"], r["callmebot_apikey"], text)
                ok += 1
            except Exception as exc:
                log(f"  WhatsApp an {r.get('name') or r['telefon']}: {exc}")
    else:
        return 0
    if not targets:
        log("  WhatsApp: keine Empfänger mit Telefonnummer/API-Key – übersprungen")
    else:
        log(f"  WhatsApp: {ok}/{len(targets)} Nachrichten gesendet")
    if targets and ok == 0:
        raise RuntimeError("keine WhatsApp-Nachricht zugestellt")
    return ok
