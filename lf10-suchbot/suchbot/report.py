"""Ergebnisbericht als HTML (zum Öffnen im Browser), CSV (Excel) und JSON."""
from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path

from .classify import Criteria
from .models import KATEGORIE_TITEL, KNAPP_UEBER, PRUEFEN, TREFFER, VERWORFEN, Listing


def fmt_eur(v: float | None) -> str:
    return "" if v is None else f"{v:,.0f} €".replace(",", ".")


def fmt_int(v: int | None, unit: str = "") -> str:
    return "" if v is None else f"{v:,}".replace(",", ".") + unit


def _price_cell(lst: Listing) -> str:
    if lst.price is None:
        return "auf Anfrage" if lst.price_on_request else "–"
    s = fmt_eur(lst.price)
    if lst.price_net:
        s += " netto"
    if lst.negotiable:
        s += " VB"
    if lst.previous_price:
        s += f'<br><span class="drop">vorher {fmt_eur(lst.previous_price)}</span>'
    return s


_CSS = """
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2329;--muted:#5f6b76;--line:#dde2e7;--accent:#c62828;
--ok:#1b7f3b;--warn:#a15c00;--chip:#eef1f4}
@media (prefers-color-scheme:dark){:root{--bg:#14171a;--card:#1d2226;--fg:#e8ecef;--muted:#9aa6b1;
--line:#2f363c;--accent:#ff6b6b;--ok:#5fd68a;--warn:#ffb74d;--chip:#262c31}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1400px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 10px}
.sub{color:var(--muted);margin:0 0 16px}.chips span{display:inline-block;background:var(--chip);
border-radius:99px;padding:3px 10px;margin:0 6px 6px 0;font-size:13px}
.demo{background:#fff3cd;color:#5c4400;border:1px solid #e0c060;padding:10px 14px;border-radius:8px;margin:12px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:16px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.tile b{display:block;font-size:26px}.tile span{color:var(--muted);font-size:13px}
.wrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;min-width:900px}th,td{padding:8px 10px;border-bottom:1px solid var(--line);
text-align:left;vertical-align:top}th{font-size:12px;text-transform:uppercase;letter-spacing:.03em;color:var(--muted);
cursor:pointer;user-select:none;white-space:nowrap}tr:last-child td{border-bottom:0}
td.num{text-align:right;white-space:nowrap}a{color:inherit}td a{font-weight:600}
.score{font-weight:700;font-size:16px}.badge{display:inline-block;font-size:11px;font-weight:700;
padding:1px 6px;border-radius:4px;margin-left:6px;vertical-align:middle;background:var(--accent);color:#fff}
.small{font-size:12px;color:var(--muted)}.flag{color:var(--warn)}.plus{color:var(--ok)}
.drop{color:var(--ok);font-size:12px}input[type=search]{width:100%;max-width:420px;padding:8px 10px;
border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font-size:15px}
ul.links li{margin:4px 0}.st-ok{color:var(--ok)}.st-err{color:var(--warn)}
footer{margin-top:40px;color:var(--muted);font-size:13px}td.typ{white-space:nowrap}
@media (max-width:760px){table.res{min-width:0}table.res thead{display:none}
table.res tr{display:block;padding:10px 12px;border-bottom:1px solid var(--line)}
table.res tr:last-child{border-bottom:0}table.res td{display:flex;gap:10px;border:0;padding:2px 0;text-align:left}
table.res td::before{content:attr(data-label);flex:0 0 84px;color:var(--muted);font-size:12px;
text-transform:uppercase;letter-spacing:.03em;padding-top:2px}table.res td.num{white-space:normal}
table.res td.score{font-size:15px}table.status{min-width:0}}
"""

_JS = """
document.getElementById('q').addEventListener('input',e=>{const q=e.target.value.toLowerCase();
document.querySelectorAll('tbody tr.l').forEach(r=>{r.style.display=r.textContent.toLowerCase().includes(q)?'':'none'})});
document.querySelectorAll('th[data-k]').forEach(th=>th.addEventListener('click',()=>{const tb=th.closest('table').tBodies[0];
const i=[...th.parentNode.children].indexOf(th);const dir=th.dataset.dir==='1'?-1:1;th.dataset.dir=dir===1?'1':'-1';
[...tb.rows].sort((a,b)=>{const x=a.cells[i].dataset.v??a.cells[i].textContent,y=b.cells[i].dataset.v??b.cells[i].textContent;
const nx=parseFloat(x),ny=parseFloat(y);return (isNaN(nx)||isNaN(ny)?x.localeCompare(y,'de'):nx-ny)*dir}).forEach(r=>tb.appendChild(r))}));
"""


def _table(rows: list[Listing]) -> str:
    if not rows:
        return '<p class="small">Keine Inserate in dieser Kategorie.</p>'
    head = (
        '<tr><th data-k>Score</th><th data-k>Typ</th><th data-k>Fahrzeug</th><th data-k>Baujahr</th>'
        '<th data-k>Preis</th><th data-k>km</th><th data-k>Standort</th><th data-k>Quelle</th>'
        "<th>Ausstattung &amp; Hinweise</th></tr>"
    )
    body = []
    for x in rows:
        badges = ""
        if x.is_new:
            badges += '<span class="badge">NEU</span>'
        if x.previous_price:
            badges += '<span class="badge">PREIS ↓</span>'
        also = f'<div class="small">auch auf: {escape(", ".join(x.also_on))}</div>' if x.also_on else ""
        year = f"{x.year}{' ?' if x.year_estimated else ''}" if x.year else "–"
        plus = "".join(f'<span class="plus">{escape(r)}</span><br>' for r in x.reasons[1:])
        flags = "".join(f'<span class="flag">⚠ {escape(f)}</span><br>' for f in x.flags)
        body.append(
            f'<tr class="l"><td class="score num" data-label="Score" data-v="{x.score}">{x.score}</td>'
            f'<td class="typ" data-label="Typ">{escape(x.vtype)}</td>'
            f'<td data-label="Fahrzeug"><div><a href="{escape(x.url)}" target="_blank" rel="noopener">'
            f"{escape(x.title or x.url)}</a>{badges}{also}</div></td>"
            f'<td class="num" data-label="Baujahr" data-v="{x.year or 0}">{year}</td>'
            f'<td class="num" data-label="Preis" data-v="{x.price_gross or 0}"><div>{_price_cell(x)}</div></td>'
            f'<td class="num" data-label="km" data-v="{x.km or 0}">{fmt_int(x.km) or "–"}</td>'
            f'<td data-label="Standort">{escape(x.location) or "–"}</td>'
            f'<td data-label="Quelle">{escape(x.source)}</td>'
            f'<td class="small" data-label="Details"><div>{plus}{flags}</div></td></tr>'
        )
    return f'<div class="wrap"><table class="res"><thead>{head}</thead><tbody>{"".join(body)}</tbody></table></div>'


def write_html(
    path: Path,
    listings: list[Listing],
    crit: Criteria,
    source_status: list[dict],
    manual_links: list[dict],
    demo: bool = False,
) -> None:
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    by_cat = {c: sorted([x for x in listings if x.category == c], key=lambda x: (-x.score, x.price_gross or 9e9))
              for c in (TREFFER, KNAPP_UEBER, PRUEFEN)}
    rejected = Counter(x.reject_reason for x in listings if x.category == VERWORFEN)
    n_new = sum(1 for x in listings if x.is_new)
    basis = "brutto" if crit.price_basis == "brutto" else "netto"
    chips = [
        f"Baujahr/EZ ab {crit.min_year}",
        f"Budget bis {fmt_eur(crit.max_price)} {basis}",
        f"Toleranz +{crit.tolerance * 100:.0f} %" if crit.tolerance else "",
        "nur Deutschland" if crit.only_germany else "inkl. Ausland",
        f"Mindest-Score {crit.min_score}",
    ]
    parts = [
        "<!doctype html><html lang=de><head><meta charset=utf-8>",
        '<meta name=viewport content="width=device-width,initial-scale=1">',
        f"<title>LF10-Suchbot Bericht</title><style>{_CSS}</style></head><body><main>",
        "<h1>LF10-Suchbot – Gebrauchte Löschfahrzeuge</h1>",
        f'<p class="sub">Lauf vom {now}</p>',
        '<div class="chips">' + "".join(f"<span>{escape(c)}</span>" for c in chips if c) + "</div>",
    ]
    if demo:
        parts.append('<div class="demo"><b>DEMO-MODUS:</b> Dieser Bericht basiert auf mitgelieferten '
                     "Beispielseiten (tests/fixtures) – <b>keine echten Angebote</b>.</div>")
    parts.append('<div class="tiles">')
    for label, n in (("Treffer", len(by_cat[TREFFER])), ("Knapp über Budget", len(by_cat[KNAPP_UEBER])),
                     ("Prüfen (Angaben fehlen)", len(by_cat[PRUEFEN])), ("Neu seit letztem Lauf", n_new)):
        parts.append(f'<div class="tile"><b>{n}</b><span>{label}</span></div>')
    parts.append("</div>")
    parts.append('<input type="search" id="q" placeholder="Filtern, z. B. HLF, Atego, Bayern …">')
    for cat in (TREFFER, KNAPP_UEBER, PRUEFEN):
        parts.append(f"<h2>{escape(KATEGORIE_TITEL[cat])} ({len(by_cat[cat])})</h2>")
        parts.append(_table(by_cat[cat]))

    parts.append("<h2>Quellen-Status dieses Laufs</h2><div class=wrap><table class=status><thead><tr>"
                 "<th>Quelle</th><th>Seiten</th><th>Inserate</th><th>Status</th></tr></thead><tbody>")
    for st in source_status:
        cls = "st-ok" if st["ok"] else "st-err"
        parts.append(f"<tr><td>{escape(st['name'])}</td><td>{st['pages']}</td>"
                     f"<td>{st['found']}</td><td class={cls}>{escape(st['status'])}</td></tr>")
    parts.append("</tbody></table></div>")

    if rejected:
        parts.append("<h2>Aussortiert</h2><p class=small>"
                     + " · ".join(f"{escape(r)}: {n}" for r, n in rejected.most_common())
                     + " – Details in <code>alle_inserate.csv</code></p>")
    if manual_links:
        parts.append("<h2>Manuelle Suche / Suchaufträge anlegen</h2><ul class=links>")
        for ml in manual_links:
            hint = f' <span class="small">– {escape(ml.get("hinweis", ""))}</span>' if ml.get("hinweis") else ""
            parts.append(f'<li><a href="{escape(ml["url"])}" target="_blank" rel="noopener">'
                         f"{escape(ml['name'])}</a>{hint}</li>")
        parts.append("</ul>")
    parts.append("<footer>Alle Angaben wurden automatisch aus den Inseraten gelesen und können fehlerhaft sein "
                 "(z. B. Baujahr vs. Erstzulassung, netto/brutto). Vor einer Anfrage immer das Original-Inserat "
                 "prüfen. Score = Vergleichbarkeit mit einem LF 10 (Typ + Ausstattung + Alter).</footer>")
    parts.append(f"</main><script>{_JS}</script></body></html>")
    path.write_text("".join(parts), encoding="utf-8")


_CSV_COLS = ["kategorie", "score", "typ", "titel", "baujahr", "preis", "preis_netto", "preis_brutto_berechnet",
             "km", "standort", "quelle", "url", "neu", "erstmals_gesehen", "hinweise", "plus", "verworfen_weil"]


def _csv_row(x: Listing) -> list:
    return [x.category, x.score, x.vtype, x.title, x.year or "", x.price or "", "ja" if x.price_net else "",
            x.price_gross or "", x.km or "", x.location, x.source, x.url, "ja" if x.is_new else "",
            x.first_seen, " | ".join(x.flags), " | ".join(x.reasons), x.reject_reason]


def write_csv(path: Path, listings: list[Listing]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:  # BOM -> Excel erkennt UTF-8
        w = csv.writer(f, delimiter=";")
        w.writerow(_CSV_COLS)
        for x in sorted(listings, key=lambda x: (x.category == VERWORFEN, -x.score)):
            w.writerow(_csv_row(x))


def write_json(path: Path, listings: list[Listing], source_status: list[dict]) -> None:
    data = {
        "erstellt": datetime.now().isoformat(timespec="seconds"),
        "quellen": source_status,
        "inserate": [x.to_dict() for x in listings if x.category != VERWORFEN],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
