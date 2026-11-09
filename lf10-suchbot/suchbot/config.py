from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from .classify import DEFAULT_TYPE_SCORES, Criteria
from .fetch import FetchSettings

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)

# Feuerwehr-Begriffe für den generischen Modus (Händlerseiten, E-Mails ohne bekanntes URL-Muster)
FIRE_KEYWORDS = re.compile(
    r"\bH?LF\s*-?\s*\d|\bMLF\b|\bTSF|\bTLF|\bStLF|l(?:ö|oe)sch|feuerwehr|fire\s*truck|brandweer",
    re.I,
)

# Detailseiten-Muster aller bekannten Portale (für E-Mail-Suchaufträge)
KNOWN_DETAIL_PATTERNS = [
    r"truckscout24\.[a-z.]+/tsp/ts-\d{3}-\d{2}-\d{3}",
    r"(?:maschinensucher|machineseeker)\.[a-z.]+/[^?#]+/i-\d+",
    r"mobile\.de/.*details\.html\?.*id=\d+",
    r"kleinanzeigen\.de/s-anzeige/",
    r"ebay\.[a-z.]+/itm/",
    r"zoll-auktion\.de/auktion/produkt/",
    r"autoline\.[a-z.]+/-/Verkauf/",
]


@dataclass
class SourceUrl:
    url: str
    page_param: str | None = None     # ?page=N anhängen
    page_url: str | None = None       # Vorlage mit {seite} für Seite >= 2
    max_pages: int = 1


@dataclass
class Source:
    name: str
    urls: list[SourceUrl]
    detail_re: re.Pattern | None
    active: bool = True
    browser: bool = False
    note: str = ""


@dataclass
class Config:
    criteria: Criteria
    fetch: FetchSettings
    sources: list[Source]
    details_max: int = 30
    details_cache_days: int = 7
    details_for_equipment: bool = True
    debug_html: bool = False
    output_dir: Path = Path("ausgabe")
    notify: dict = field(default_factory=dict)
    mail_import: dict = field(default_factory=dict)
    mail_account: dict = field(default_factory=dict)   # gemeinsames Team-Postfach (SMTP + IMAP)
    whatsapp: dict = field(default_factory=dict)
    portal: dict = field(default_factory=dict)
    manual_links: list[dict] = field(default_factory=list)
    demo: bool = False
    path: Path | None = None


def _source_url(item) -> SourceUrl:
    if isinstance(item, str):
        return SourceUrl(url=item)
    return SourceUrl(
        url=item["url"],
        page_param=item.get("seiten_param"),
        page_url=item.get("seiten_url"),
        max_pages=int(item.get("max_seiten", 1)),
    )


def load_config(path: str | Path, today: date | None = None) -> Config:
    today = today or date.today()
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    base_dir = path.parent

    sp = raw.get("suchprofil", {}) or {}
    min_year = sp.get("min_baujahr") or today.year - int(sp.get("max_alter_jahre", 10))
    type_scores = dict(DEFAULT_TYPE_SCORES)
    type_scores.update({str(k): int(v) for k, v in (raw.get("typen") or {}).items()})
    criteria = Criteria(
        min_year=int(min_year),
        max_price=float(sp.get("max_preis", 150000)),
        price_basis=str(sp.get("preisbasis", "brutto")).lower(),
        vat=float(sp.get("mwst_satz", 0.19)),
        tolerance=float(sp.get("toleranz_prozent", 10)) / 100.0,
        min_score=int(sp.get("min_score", 35)),
        min_price=float(sp.get("min_preis", 10000)),
        only_germany=bool(sp.get("nur_deutschland", True)),
        show_unclear=bool(sp.get("unklare_anzeigen", True)),
        type_scores=type_scores,
    )

    ab = raw.get("abruf", {}) or {}
    fetch = FetchSettings(
        user_agent=ab.get("user_agent") or DEFAULT_UA,
        delay_min=float(ab.get("pause_min_sek", 4)),
        delay_max=float(ab.get("pause_max_sek", 8)),
        timeout=float(ab.get("timeout_sek", 30)),
        respect_robots=bool(ab.get("robots_beachten", True)),
    )

    sources = []
    for q in raw.get("quellen", []) or []:
        urls = []
        for item in q.get("urls", []) or []:
            su = _source_url(item)
            if su.url.startswith("./") or su.url.startswith("fixtures/"):
                su.url = (base_dir / su.url).resolve().as_uri()
            urls.append(su)
        pattern = q.get("detail_muster")
        sources.append(
            Source(
                name=q["name"],
                urls=urls,
                detail_re=re.compile(pattern, re.I) if pattern else None,
                active=bool(q.get("aktiv", True)),
                browser=str(q.get("modus", "")).lower() == "browser",
                note=q.get("hinweis", ""),
            )
        )

    out = ab.get("ausgabe_ordner") or (raw.get("ausgabe", {}) or {}).get("ordner", "ausgabe")
    out_dir = Path(out)
    if not out_dir.is_absolute():
        out_dir = (base_dir / out_dir).resolve()

    # Gemeinsames E-Mail-Konto: Einstellungen gelten für Benachrichtigungen, Suchaufträge und
    # Anfragen; einzelne Abschnitte dürfen sie überschreiben (ältere Konfigurationen bleiben gültig).
    account = dict(raw.get("email_konto") or {})
    notify = dict(raw.get("benachrichtigung") or {})
    notify["email"] = {**account, **(notify.get("email") or {})}
    mail_import = {**account, **(raw.get("email_suchauftraege") or {})}

    return Config(
        criteria=criteria,
        fetch=fetch,
        sources=sources,
        details_max=int(ab.get("details_max", 30)),
        details_cache_days=int(ab.get("details_cache_tage", 7)),
        details_for_equipment=bool(ab.get("details_fuer_ausstattung", True)),
        debug_html=bool(ab.get("debug_html_speichern", False)),
        output_dir=out_dir,
        notify=notify,
        mail_import=mail_import,
        mail_account=account,
        whatsapp=raw.get("whatsapp", {}) or {},
        portal=raw.get("portal", {}) or {},
        manual_links=raw.get("manuelle_links", []) or [],
        demo=bool(raw.get("demo", False)),
        path=path,
    )
