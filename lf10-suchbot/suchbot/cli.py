"""Kommandozeile: python suchbot.py [--config config.yaml] [--demo] …"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date, datetime
from typing import Callable
from pathlib import Path
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

from .classify import classify, missing_core_data, needs_details
from .config import Config, Source, SourceUrl, load_config
from .extract import enrich_from_detail, extract_listings
from .fetch import Fetcher, FetchError
from .mailimport import import_mails
from .models import KNAPP_UEBER, PRUEFEN, TREFFER, VERWORFEN, Listing
from .notify import notify
from .report import fmt_eur, write_csv, write_html, write_json
from .store import Store

HERE = Path(__file__).resolve().parent.parent


def log(msg: str) -> None:
    print(msg, flush=True)


LogFn = Callable[[str], None]


def page_url(su: SourceUrl, page: int) -> str:
    if page == 1:
        return su.url
    if su.page_url:
        return su.page_url.replace("{seite}", str(page))
    p = urlparse(su.url)
    q = [(k, v) for k, v in parse_qsl(p.query) if k != su.page_param]
    q.append((su.page_param, str(page)))
    return urlunparse(p._replace(query=urlencode(q)))


def crawl_source(src: Source, fetcher: Fetcher, cfg: Config, today: date,
                 log: LogFn = log) -> tuple[list[Listing], dict]:
    st = {"name": src.name, "pages": 0, "found": 0, "ok": True, "status": "ok"}
    found: dict[str, Listing] = {}
    problems: list[str] = []
    for su in src.urls:
        pages = su.max_pages if (su.page_param or su.page_url) else 1
        for page in range(1, pages + 1):
            url = page_url(su, page)
            try:
                html = fetcher.get(url, browser=src.browser)
            except FetchError as exc:
                problems.append(f"{exc.kind}: {exc}")
                log(f"  ! {src.name}: {exc} ({url})")
                break
            st["pages"] += 1
            if cfg.debug_html:
                dbg = cfg.output_dir / "debug"
                dbg.mkdir(parents=True, exist_ok=True)
                safe = re.sub(r"[^\w.-]+", "_", f"{src.name}_{page}_{url[-60:]}")
                (dbg / f"{safe}.html").write_text(html, encoding="utf-8")
            listings = extract_listings(html, url, src.name, detail_re=src.detail_re,
                                        keyword_re=None if src.detail_re else _fire_kw(), today=today)
            new = [x for x in listings if x.key not in found]
            for x in new:
                found[x.key] = x
            log(f"  {src.name} S.{page}: {len(listings)} Inserate ({len(new)} neu)")
            if not new:
                break  # Seite ohne neue Inserate -> Ende der Liste erreicht
    st["found"] = len(found)
    if problems:
        st["ok"] = st["pages"] > 0
        st["status"] = "; ".join(dict.fromkeys(problems))
        if any(p.startswith(("blockiert", "robots")) for p in problems):
            st["status"] += " → E-Mail-Suchauftrag nutzen (siehe README)"
    elif st["pages"] and not found:
        st["ok"] = False
        st["status"] = "Seite geladen, aber keine Inserate erkannt – URL/Muster prüfen (debug_html_speichern)"
    return list(found.values()), st


def _fire_kw():
    from .config import FIRE_KEYWORDS
    return FIRE_KEYWORDS


def merge_duplicates(listings: list[Listing]) -> list[Listing]:
    merged: dict[str, Listing] = {}
    for x in listings:
        cur = merged.get(x.key)
        if cur is None:
            merged[x.key] = x
            continue
        best, other = (x, cur) if x.info_richness() > cur.info_richness() else (cur, x)
        for attr in ("price", "year", "km", "location"):
            if getattr(best, attr) in (None, "") and getattr(other, attr) not in (None, ""):
                setattr(best, attr, getattr(other, attr))
        if other.price is not None and best.price == other.price:
            best.price_net = best.price_net or other.price_net
        if other.source != best.source and other.source not in best.also_on:
            best.also_on.append(other.source)
        best.also_on.extend(s for s in other.also_on if s not in best.also_on and s != best.source)
        merged[x.key] = best
    return list(merged.values())


def apply_cached_details(x: Listing, d: dict) -> None:
    """Zwischengespeicherte Detailangaben nur für fehlende Felder übernehmen –
    aktuelle Werte der Ergebnisseite (z. B. ein gesenkter Preis) haben Vorrang."""
    if x.price is None and d.get("price") is not None:
        x.price, x.price_net = d["price"], d.get("price_net", False)
    x.price_on_request = x.price is None and (x.price_on_request or d.get("price_on_request", False))
    x.negotiable = x.negotiable or d.get("negotiable", False)
    if (x.year is None or x.year_estimated) and d.get("year") is not None:
        x.year, x.year_estimated = d["year"], d.get("year_estimated", False)
    if x.km is None:
        x.km = d.get("km")
    if not x.location:
        x.location = d.get("location", "")
    if len(x.title) < 10 and d.get("title"):
        x.title = d["title"]
    x.foreign = x.foreign or d.get("foreign", False)
    x.maybe_foreign = x.maybe_foreign or d.get("maybe_foreign", False)
    if d.get("text") and d["text"][:200] not in x.text:
        x.text = f"{x.text} {d['text']}"
    x.details_loaded = True


def load_details(listings: list[Listing], fetcher: Fetcher, store: Store, cfg: Config,
                 browser_hosts: set[str], today: date, log: LogFn = log) -> int:
    todo = sorted((x for x in listings if needs_details(x, cfg.details_for_equipment)),
                  key=lambda x: (not missing_core_data(x), -x.score))
    loaded = 0
    for x in todo:
        if loaded >= cfg.details_max:
            break
        cached = store.cached_details(x.url, cfg.details_cache_days)
        if cached:
            apply_cached_details(x, cached)
        else:
            try:
                html = fetcher.get(x.url, browser=urlparse(x.url).netloc in browser_hosts)
            except FetchError as exc:
                log(f"  ! Detailseite {x.url}: {exc}")
                continue
            enrich_from_detail(x, html, today)
            store.save_details(x)
            loaded += 1
        classify(x, cfg.criteria)
    return loaded


def notification_candidates(store: Store, listings: list[Listing], ncfg: dict) -> list[Listing]:
    """Neue (noch nicht gemeldete) Treffer und Preissenkungen gemäß Benachrichtigungs-Einstellungen."""
    cats = set(ncfg.get("nur_kategorien") or [TREFFER, KNAPP_UEBER])
    min_score = int(ncfg.get("min_score", 0))
    candidates = [x for x in listings if x.category in cats and x.score >= min_score]
    fresh = store.unnotified([x.key for x in candidates])
    return [x for x in candidates if x.key in fresh or x.previous_price]


def summary_item(x: Listing) -> dict:
    return {k: getattr(x, k) for k in ("key", "title", "url", "vtype", "year", "price", "price_net",
                                       "price_gross", "previous_price", "location", "score", "category",
                                       "is_new")}


def run(cfg: Config, only: set[str] | None = None, skip_details: bool = False,
        notify_enabled: bool = True, log: LogFn = log) -> dict:
    """Ein kompletter Suchlauf. Gibt eine Zusammenfassung zurück (für Portal/Protokoll)."""
    today = date.today()
    started = datetime.now().isoformat(timespec="seconds")
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    crit = cfg.criteria
    log(f"LF10-Suchbot – Baujahr ab {crit.min_year}, max. {fmt_eur(crit.max_price)} {crit.price_basis}")
    fetcher = Fetcher(cfg.fetch, log=log)
    store = Store(cfg.output_dir / "suchbot.db")
    all_listings: list[Listing] = []
    status: list[dict] = []
    t0 = time.monotonic()
    try:
        for src in cfg.sources:
            if not src.active or (only and src.name not in only):
                continue
            log(f"→ {src.name}")
            found, st = crawl_source(src, fetcher, cfg, today, log=log)
            all_listings.extend(found)
            status.append(st)

        if cfg.mail_import.get("aktiv") and (not only or "email" in only):
            log("→ E-Mail-Suchaufträge")
            found, st = import_mails(cfg.mail_import, today, log=log)
            all_listings.extend(found)
            status.append(st)

        listings = merge_duplicates(all_listings)
        for x in listings:
            classify(x, crit)

        if not skip_details and cfg.details_max > 0:
            browser_hosts = {urlparse(u.url).netloc for s in cfg.sources if s.browser for u in s.urls}
            log(f"→ Detailseiten für Inserate mit fehlenden Angaben (max. {cfg.details_max})")
            n = load_details(listings, fetcher, store, cfg, browser_hosts, today, log=log)
            log(f"  {n} Detailseiten geladen")
    finally:
        fetcher.close()

    store.update(listings)
    out = cfg.output_dir
    write_html(out / "bericht.html", listings, crit, status, cfg.manual_links, demo=cfg.demo)
    write_csv(out / "treffer.csv", [x for x in listings if x.category != VERWORFEN])
    write_csv(out / "alle_inserate.csv", listings)
    write_json(out / "treffer.json", listings, status)

    counts = {c: sum(1 for x in listings if x.category == c) for c in (TREFFER, KNAPP_UEBER, PRUEFEN)}
    n_new = sum(1 for x in listings if x.is_new)
    log("")
    log(f"Fertig in {time.monotonic() - t0:.0f} s: {len(listings)} Inserate gelesen – "
        f"{counts[TREFFER]} Treffer, {counts[KNAPP_UEBER]} knapp über Budget, "
        f"{counts[PRUEFEN]} zu prüfen, {n_new} neu")
    for x in sorted((x for x in listings if x.category == TREFFER), key=lambda x: -x.score)[:10]:
        log(f"  [{x.score:3d}] {x.vtype:<12} {x.year or '?':<5} {fmt_eur(x.price_gross) or 'Preis ?':>12}  {x.title[:60]}")
    log(f"Bericht: {out / 'bericht.html'}")

    ncfg = cfg.notify or {}
    pending = notification_candidates(store, listings, ncfg)
    if notify_enabled and pending:
        log(f"→ Benachrichtigung über {len(pending)} Inserate")
        if notify(ncfg, pending, log=log, whatsapp_cfg=cfg.whatsapp):
            store.mark_notified([x.key for x in pending])
            pending = []
    elif notify_enabled:
        log("Keine neuen Treffer für Benachrichtigungen.")
    store.close()
    return {
        "started": started,
        "finished": datetime.now().isoformat(timespec="seconds"),
        "counts": {"gelesen": len(listings), **counts, "neu": n_new},
        "sources": status,
        "notify": [summary_item(x) for x in pending],
        "report": str(out / "bericht.html"),
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")  # Umlaute in der Windows-Konsole
        except (ValueError, OSError):
            pass
    ap = argparse.ArgumentParser(description="Sucht gebrauchte LF 10 und vergleichbare Löschfahrzeuge.")
    ap.add_argument("--config", default=str(HERE / "config.yaml"), help="Pfad zur Konfiguration")
    ap.add_argument("--demo", action="store_true", help="Offline-Demo mit Beispielseiten (keine echten Angebote)")
    ap.add_argument("--quellen", help="nur diese Quellen (Komma-getrennt, z. B. truckscout24,autoline)")
    ap.add_argument("--ohne-details", action="store_true", help="keine Detailseiten nachladen")
    ap.add_argument("--ohne-benachrichtigung", action="store_true", help="keine E-Mail/Telegram/WhatsApp senden")
    ap.add_argument("--debug-html", action="store_true", help="abgerufene Seiten in ausgabe/debug speichern")
    ap.add_argument("--links", action="store_true", help="nur die manuellen Suchlinks ausgeben")
    args = ap.parse_args(argv)

    cfg_path = HERE / "tests" / "demo_config.yaml" if args.demo else Path(args.config)
    if not cfg_path.exists():
        log(f"Konfiguration nicht gefunden: {cfg_path}")
        return 2
    cfg = load_config(cfg_path)
    if args.links:
        for ml in cfg.manual_links:
            log(f"{ml['name']}: {ml['url']}")
        return 0
    if args.debug_html:
        cfg.debug_html = True
    only = {s.strip() for s in args.quellen.split(",")} if args.quellen else None
    run(cfg, only=only, skip_details=args.ohne_details,
        notify_enabled=not (args.ohne_benachrichtigung or args.demo))
    return 0
