"""Portal-unabhängige Extraktion von Inseraten aus HTML.

Strategie (robust gegen Layout-Änderungen der Portale):
 1. strukturierte Daten (JSON-LD / schema.org) auswerten, falls vorhanden
 2. alle Links auf Detailseiten finden (per URL-Muster der Quelle) und für jeden
    Link den umschließenden "Karten"-Container ermitteln
 3. Preis, Baujahr, km, Standort per Regex aus dem Kartentext lesen
"""
from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

from .models import Listing

try:  # lxml ist schneller, aber optional
    import lxml  # noqa: F401

    _PARSER = "lxml"
except ImportError:  # pragma: no cover
    _PARSER = "html.parser"


def make_soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, _PARSER)


def norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("­", "")).strip()


# --------------------------------------------------------------------------- Zahlen

# Zahlen mit Tausendertrennern; Trennzeichen werden nicht gemischt, damit z. B. "4x4 139.000 €"
# nicht als "4 139.000" gelesen wird.
_SEPARATORS = [r"\.", r"[\u00a0\u202f]", r" ", r"'"]
_NUM = r"(?<![\d.,])(" + "|".join(
    [rf"\d{{1,3}}(?:{sep}\d{{3}})+(?!\d)(?!\.\d)(?!,\d{{3}})" for sep in _SEPARATORS] + [r"\d{1,7}(?!\d)"]
) + ")"
_MONEY_RE = re.compile(
    rf"(?:(?:€|EUR)\s*{_NUM}(?:,(?:\d{{2}}|-{{1,2}}))?(?!\d)"
    rf"|{_NUM}(?:,(?:\d{{2}}|-{{1,2}}))?\s*(?:€|EUR\b|Euro\b))",
    re.IGNORECASE,
)
_NET_HINT = re.compile(r"netto|zzgl|zuzügl|exkl|excl|ohne\s+mwst|o\.\s*mwst|\bnet\b|ex\.?\s*vat", re.I)
_GROSS_HINT = re.compile(r"brutto|inkl\.?\s*(?:\d+\s*%\s*)?mwst|incl\.?\s*vat|mwst\.?\s*ausweisbar|\bgross\b", re.I)
_RATE_HINT = re.compile(r"monat|mtl|/\s*mon|rate|leasing|anzahlung|versand|miete", re.I)
_ON_REQUEST = re.compile(r"preis\s*(?:auf|a\.)\s*anfrage|auf\s+anfrage|price\s+on\s+request|preis\s+am\s+tel", re.I)
_NEGOTIABLE = re.compile(r"\bVB\b|verhandlungsbasis|verhandelbar|\bVHB\b", re.I)


def _to_int(num: str) -> int:
    return int(re.sub(r"\D", "", num))


def _plausible_int(num: str, upper: int) -> int:
    """Bei Leerzeichen-Trennern kann eine Vorgänger-Zahl "kleben" ("4x4 139 000 €" -> "4 139 000").
    Dann führende Gruppen verwerfen, bis der Wert plausibel ist."""
    value = _to_int(num)
    if " " in num:
        parts = num.split(" ")
        while value > upper and len(parts) > 2:
            parts = parts[1:]
            value = _to_int("".join(parts))
    return value


def _vat_marker(segment: str) -> str | None:
    """'netto'/'brutto' je nachdem, welcher Hinweis im Abschnitt zuerst steht."""
    n, g = _NET_HINT.search(segment), _GROSS_HINT.search(segment)
    if n and (not g or n.start() < g.start()):
        return "netto"
    if g:
        return "brutto"
    return None


def parse_price(text: str) -> tuple[float | None, bool, bool, bool]:
    """-> (preis, ist_netto, auf_anfrage, verhandelbar)"""
    matches = list(_MONEY_RE.finditer(text))
    candidates: list[tuple[float, str | None]] = []  # (wert, 'netto'/'brutto'/None)
    for i, m in enumerate(matches):
        num = m.group(1) or m.group(2)
        value = _plausible_int(num, 1_200_000)
        if not 300 <= value <= 3_000_000:
            continue
        prev_end = matches[i - 1].end() if i else 0
        next_start = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        before = text[max(prev_end, m.start() - 25): m.start()]
        after = text[m.end(): min(next_start, m.end() + 30)]
        if _RATE_HINT.search(after[:15]) or _RATE_HINT.search(before[-15:]):
            continue
        # Hinweis direkt hinter dem Preis hat Vorrang ("125.000 € netto"), sonst davor ("Netto: 125.000 €")
        marker = _vat_marker(after) or _vat_marker(before[-12:])
        candidates.append((float(value), marker))
    on_request = bool(_ON_REQUEST.search(text))
    negotiable = bool(_NEGOTIABLE.search(text))
    if not candidates:
        return None, False, on_request, negotiable
    gross = [c for c in candidates if c[1] == "brutto"]
    chosen = gross[0] if gross else candidates[0]
    return chosen[0], chosen[1] == "netto", False, negotiable


_YEAR_LABELED = re.compile(
    r"\b(?:EZ|Erstzulassung|Erstzul\.?|Baujahr|Bj\.?|Modelljahr|Year of construction|"
    r"Year of manufacture|Jahr|Year|Zulassung)\s*[:.]?\s*"
    r"(?:(0?[1-9]|1[0-2])\s*[/.\-]\s*)?((?:19|20)\d{2})\b",
    re.I,
)
_INSPECTION = re.compile(r"\b(?:HU|AU|TÜV|TUEV|SP|Prüfung|Pruefung|Sicherheitsprüfung|Inspektion|Wartung|"
                         r"Service|gültig|fällig|bis)\b[^0-9]{0,12}$", re.I)
_YEAR_MONTH = re.compile(r"(?<![\d/.])(0[1-9]|1[0-2])\s*/\s*((?:19|20)\d{2})\b")
_YEAR_BARE = re.compile(
    r"(?<![\d.,/\-])(19[89]\d|20[0-3]\d)(?![\d.,])(?!\s*(?:l\b|ltr|liter|kg|km|kw|ps|mm|cm|bar|h\b|std|€|eur|u/min))",
    re.I,
)


def _valid_year(year: int, month: int | None, today: date) -> bool:
    if year < 1950 or year > today.year:
        return False
    if month and (year, month) > (today.year, today.month):
        return False  # z.B. Platzhalter "EZ 12/2026" in der Zukunft
    return True


def parse_year(text: str, today: date | None = None, title: str = "") -> tuple[int | None, bool]:
    """-> (jahr, geschätzt). Beschriftete Angaben (EZ/Baujahr) haben Vorrang."""
    today = today or date.today()
    for m in _YEAR_LABELED.finditer(text):
        month = int(m.group(1)) if m.group(1) else None
        year = int(m.group(2))
        if _valid_year(year, month, today):
            return year, False
    for m in _YEAR_MONTH.finditer(text):
        year, month = int(m.group(2)), int(m.group(1))
        if _INSPECTION.search(text[max(0, m.start() - 25): m.start()]):
            continue  # "HU 05/2026", "TÜV bis 10/2027" ist kein Baujahr
        if _valid_year(year, month, today):
            return year, False
    if title:
        found = {int(y) for y in _YEAR_BARE.findall(title)} - {2000}
        found = {y for y in found if _valid_year(y, None, today)}
        if len(found) == 1:
            return found.pop(), True
    return None, False


_KM_RE = re.compile(
    rf"(?:Kilometerstand|Laufleistung|km-Stand|Mileage)\s*:?\s*{_NUM}|{_NUM}\s?km\b(?!\s*/\s*h)",
    re.I,
)


def parse_km(text: str) -> int | None:
    for m in _KM_RE.finditer(text):
        num = m.group(1) or m.group(2)
        value = _plausible_int(num, 1_000_000)
        if 0 <= value <= 2_000_000:
            return value
    return None


_CITY_WORD = r"[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜa-zäöüß][a-zäöüß]+)*\.?"
_CITY_PREFIX = (r"(?:Bad|Sankt|St\.|Hann\.|Königs|Bergisch|Schwäbisch|Neu|Alt|Groß|Klein|Ober|Unter|"
                r"Nieder|Hohen|Lutherstadt|Hansestadt)")
_CITY_LINK = r"(?:am|an\s+der|an|im|in\s+der|in|bei|ob\s+der|ob|a\.\s?d\.|v\.\s?d\.\s?H\.|i\.)"
_LOC_RE = re.compile(
    rf"(?<![\d.,])(?:D-|DE-|DE\s)?(\d{{5}})\s+"
    rf"((?:{_CITY_PREFIX}\s+)?{_CITY_WORD}(?:\s+{_CITY_LINK}\s+{_CITY_WORD})?(?:\s*\([A-ZÄÖÜ][a-zäöüß]+\))?)"
)
_NOT_CITY = {"Euro", "Eur", "Liter", "Km", "Kilometer", "Stunden", "Kg", "Tonnen", "Netto", "Brutto"}
_FOREIGN_CODE = re.compile(r"\b(?:NL|BE|AT|A|CH|PL|FR|F|IT|I|CZ|DK|LU|L|ES|E|HU|H|LT|SK|SI|HR|SE|S)-\s?\d{4,5}\b")
_FOREIGN_NAME = re.compile(
    r"\b(Niederlande|Netherlands|Nederland|Belgien|Belgium|Schweiz|Switzerland|Österreich|Austria|"
    r"Polen|Poland|Frankreich|France|Italien|Italy|Tschechien|Czech|Dänemark|Denmark|Luxemburg|"
    r"Luxembourg|Spanien|Spain|Ungarn|Hungary|Litauen|Lithuania|Slowakei|Slowenien|Kroatien|"
    r"Schweden|Sweden)\b"
)


def parse_location(text: str) -> str:
    for m in _LOC_RE.finditer(text):
        city = m.group(2).strip()
        if city.split()[0] in _NOT_CITY:
            continue
        return f"{m.group(1)} {city}"
    return ""


def detect_foreign(text: str, location: str) -> tuple[bool, bool]:
    """-> (sicher_ausland, evtl_ausland)"""
    if _FOREIGN_CODE.search(text):
        return True, True
    if _FOREIGN_NAME.search(text) and not location:
        return False, True
    return False, False


_LITER_RE = re.compile(r"(?<![\d.,\-])(\d{1,2}[. ]\d{3}|\d{3,4})\s*(?:l|L|Ltr\.?|Liter|liter)\b(?!\s*/\s*min)")


def parse_water_liters(text: str) -> int | None:
    values = [_to_int(v) for v in _LITER_RE.findall(text)]
    values = [v for v in values if 300 <= v <= 6000]
    return max(values) if values else None


# ------------------------------------------------------------------------------ URLs

_TRACKING_PARAMS = re.compile(
    r"^(utm_.*|ref|referrer|fbclid|gclid|wt_.*|mc_.*|campaign|source|medium|"
    r"pk_.*|_ga|trk.*|cid|sid|sessionid|ticket)$",
    re.I,
)
_REDIRECT_PARAMS = ("url", "u", "target", "redirect", "redirect_url", "dest", "destination", "link")


def resolve_redirect(url: str) -> str:
    """Tracking-Links aus E-Mails (…?url=https://…) auf das eigentliche Ziel auflösen."""
    q = parse_qs(urlparse(url).query)
    for p in _REDIRECT_PARAMS:
        for v in q.get(p, []):
            v = unquote(v)
            if v.startswith("http"):
                return v
    return url


def canonical_url(url: str) -> str:
    p = urlparse(url)
    if p.scheme == "file":
        return urlunparse(p._replace(fragment=""))
    query = parse_qs(p.query, keep_blank_values=False)
    if "mobile.de" in p.netloc and "id" in query:
        query = {"id": query["id"][:1]}
    else:
        query = {k: v for k, v in query.items() if not _TRACKING_PARAMS.match(k)}
    return urlunparse(p._replace(query=urlencode(query, doseq=True), fragment=""))


_KEY_PATTERNS = [
    # truckscout24 und maschinensucher teilen sich die Inserats-IDs
    (re.compile(r"truckscout24\.[a-z.]+/tsp/ts-(\d{3})-(\d{2})-(\d{3})"), "msg"),
    (re.compile(r"(?:maschinensucher|machineseeker)\.[a-z.]+/.*/i-(\d+)"), "msg"),
    (re.compile(r"mobile\.de/.*[?&]id=(\d+)"), "mobilede"),
    (re.compile(r"kleinanzeigen\.de/s-anzeige/[^/]+/(\d+)"), "ka"),
    (re.compile(r"ebay\.[a-z.]+/itm/(?:[^/]+/)?(\d+)"), "ebay"),
    (re.compile(r"zoll-auktion\.de/auktion/produkt/[^/]+/(\d+)"), "zoll"),
    (re.compile(r"autoline\.[a-z.]+/.*--(\d{10,})"), "autoline"),
]


def listing_key(url: str) -> str:
    for rx, prefix in _KEY_PATTERNS:
        m = rx.search(url)
        if m:
            return f"{prefix}:{''.join(m.groups())}"
    return canonical_url(url)


# --------------------------------------------------------------------------- JSON-LD

_LD_TYPES = {"vehicle", "car", "product", "offer", "busorcoach", "motorizedbicycle", "individualproduct"}


def _ld_walk(node, out: list):
    if isinstance(node, list):
        for n in node:
            _ld_walk(n, out)
    elif isinstance(node, dict):
        t = node.get("@type")
        types = {str(x).lower() for x in (t if isinstance(t, list) else [t]) if x}
        if types & _LD_TYPES:
            out.append(node)
        for key in ("@graph", "itemListElement", "item", "mainEntity"):
            if key in node:
                _ld_walk(node[key], out)


def _ld_first(d: dict, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def _ld_listing(node: dict, base_url: str, source: str, today: date) -> Listing | None:
    url = _ld_first(node, "url", "@id")
    offers = node.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    if not url and isinstance(offers, dict):
        url = offers.get("url")
    if not url or not isinstance(url, str):
        return None
    url = urljoin(base_url, url)
    item = node.get("itemOffered") if isinstance(node.get("itemOffered"), dict) else node
    title = norm_ws(str(_ld_first(item, "name", "model") or _ld_first(node, "name") or ""))
    desc = norm_ws(str(_ld_first(item, "description") or ""))
    lst = Listing(url=url, source=source, title=title, text=norm_ws(f"{title} {desc}"))
    price_src = offers if isinstance(offers, dict) else node
    price = _ld_first(price_src, "price", "lowPrice")
    if price is None and isinstance(price_src.get("priceSpecification"), dict):
        price = price_src["priceSpecification"].get("price")
    try:
        if price is not None and float(price) >= 300:
            lst.price = float(price)
    except (TypeError, ValueError):
        pass
    for k in ("vehicleModelDate", "productionDate", "dateVehicleFirstRegistered", "modelDate", "releaseDate"):
        v = item.get(k)
        if v:
            m = re.search(r"(19|20)\d{2}", str(v))
            if m and _valid_year(int(m.group(0)), None, today):
                lst.year = int(m.group(0))
                break
    odo = item.get("mileageFromOdometer")
    if isinstance(odo, dict) and odo.get("value") not in (None, ""):
        try:
            lst.km = int(float(odo["value"]))
        except (TypeError, ValueError):
            pass
    addr = None
    for holder in (price_src.get("availableAtOrFrom"), price_src.get("seller"), node.get("seller")):
        if isinstance(holder, dict):
            addr = holder.get("address") or holder
            break
    if isinstance(addr, dict):
        lst.location = norm_ws(f"{addr.get('postalCode', '')} {addr.get('addressLocality', '')}")
        country = str(addr.get("addressCountry", "") or "")
        if isinstance(addr.get("addressCountry"), dict):
            country = str(addr["addressCountry"].get("name", ""))
        if country and country.upper() not in ("DE", "DEU", "GERMANY", "DEUTSCHLAND"):
            lst.foreign = True
    return lst


def extract_jsonld(soup: BeautifulSoup, base_url: str, source: str, today: date) -> list[Listing]:
    nodes: list = []
    for s in soup.find_all("script", type=re.compile("ld\\+json", re.I)):
        try:
            _ld_walk(json.loads(s.string or s.get_text() or ""), nodes)
        except (ValueError, TypeError):
            continue
    out = []
    for n in nodes:
        lst = _ld_listing(n, base_url, source, today)
        if lst:
            out.append(lst)
    return out


# ----------------------------------------------------------------------- Kartentexte

_NOISE_TAGS = ["script", "style", "noscript", "svg", "template", "iframe"]


def fill_from_text(lst: Listing, text: str, today: date, overwrite: bool = False) -> None:
    """Preis/Baujahr/km/Standort aus einem Freitext übernehmen (nur fehlende Felder)."""
    if overwrite or lst.price is None:
        price, net, on_req, nego = parse_price(text)
        if price is not None:
            lst.price, lst.price_net = price, net
        lst.price_on_request = lst.price_on_request or (on_req and lst.price is None)
        lst.negotiable = lst.negotiable or nego
    if overwrite or lst.year is None or lst.year_estimated:
        year, est = parse_year(text, today, title=lst.title)
        if year is not None and not (est and lst.year is not None):
            lst.year, lst.year_estimated = year, est
    if overwrite or lst.km is None:
        lst.km = parse_km(text)
    if overwrite or not lst.location:
        lst.location = parse_location(text)
    foreign, maybe = detect_foreign(text, lst.location)
    lst.foreign = lst.foreign or foreign
    lst.maybe_foreign = lst.maybe_foreign or maybe


def _card_title(card, url_anchors) -> str:
    for h in card.find_all(["h1", "h2", "h3", "h4", "h5"]):
        t = norm_ws(h.get_text(" ", strip=True))
        if len(t) >= 4:
            return t
    texts = [norm_ws(a.get_text(" ", strip=True)) for a in url_anchors]
    texts += [norm_ws(a.get("title", "")) for a in url_anchors]
    texts += [norm_ws(img.get("alt", "")) for img in card.find_all("img")]
    texts = [t for t in texts if len(t) >= 4]
    if texts:
        return max(texts, key=len)[:200]
    return norm_ws(card.get_text(" ", strip=True))[:120]


def extract_listings(
    html: str,
    base_url: str,
    source: str,
    detail_re: re.Pattern | None = None,
    keyword_re: re.Pattern | None = None,
    today: date | None = None,
) -> list[Listing]:
    """Alle Inserate einer Ergebnis-/Händler-/E-Mail-Seite extrahieren."""
    today = today or date.today()
    soup = make_soup(html)
    by_key: dict[str, Listing] = {}
    for lst in extract_jsonld(soup, base_url, source, today):
        if detail_re and not detail_re.search(lst.url):
            continue
        by_key.setdefault(listing_key(lst.url), lst)

    for t in soup(_NOISE_TAGS):
        t.decompose()
    base_host = urlparse(base_url).netloc

    anchor_url: dict[int, str] = {}
    anchors_by_url: dict[str, list] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        url = canonical_url(resolve_redirect(urljoin(base_url, href)))
        if detail_re is not None:
            if not detail_re.search(url):
                continue
        else:
            # generischer Modus (Händlerseiten, E-Mails): Link-Text muss nach Feuerwehr klingen
            if base_host and urlparse(url).netloc not in ("", base_host) and not base_url.startswith("file:"):
                continue
            label = norm_ws(a.get_text(" ", strip=True) + " " + a.get("title", ""))
            if not keyword_re or not keyword_re.search(label):
                continue
        anchor_url[id(a)] = url
        anchors_by_url.setdefault(url, []).append(a)

    def urls_below(el) -> set[str]:
        return {anchor_url[id(x)] for x in el.find_all("a", href=True) if id(x) in anchor_url}

    def card_of(a):
        card = node = a
        for _ in range(12):
            parent = node.parent
            if parent is None or parent.name in ("body", "html", "[document]"):
                break
            if len(urls_below(parent)) > 1 or len(parent.get_text(" ", strip=True)) > 3000:
                break
            card = node = parent
        return card

    for url, occurrences in anchors_by_url.items():
        # derselbe Link kann mehrfach vorkommen (Merkliste, "zuletzt angesehen" …):
        # die Karte mit dem meisten Inhalt gewinnt
        cards = {id(c): c for c in (card_of(a) for a in occurrences)}.values()
        card = max(cards, key=lambda c: len(c.get_text(" ", strip=True)))
        anchors = [x for x in card.find_all("a", href=True) if anchor_url.get(id(x)) == url]
        anchors = anchors or ([card] if card.name == "a" else occurrences[:1])
        text = norm_ws(card.get_text(" ", strip=True))
        key = listing_key(url)
        lst = by_key.get(key) or Listing(url=url, source=source)
        if not lst.title:
            lst.title = _card_title(card, anchors)
        lst.text = norm_ws(f"{lst.text} {text}") if lst.text and text not in lst.text else (lst.text or text)
        fill_from_text(lst, text, today)
        by_key[key] = lst

    for lst in by_key.values():
        lst.key = listing_key(lst.url)
        if lst.text and (lst.price is None or lst.year is None):
            fill_from_text(lst, lst.text, today)
    return list(by_key.values())


# ------------------------------------------------------------------------ Detailseite

_NOISE_BLOCK = re.compile(
    r"similar|related|recommend|aehnlich|ähnlich|carousel|footer|navbar|"
    r"cookie|consent|newsletter|breadcrumb|advert",
    re.I,
)


_EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.([a-z]{2,24})\b", re.I)
_NO_CONTACT = re.compile(
    r"(?:^|[@.])(?:mobile\.de|kleinanzeigen\.de|ebay\.[a-z.]+|truckscout24\.[a-z.]+|maschinensucher\.[a-z.]+|"
    r"machineseeker\.[a-z.]+|autoline\.[a-z.]+|zoll-auktion\.de|vebeg\.de|example\.(?:com|org|net|de)|"
    r"sentry[\w.-]*|wixpress\.com)$|^(?:no-?reply|do-?not-?reply|datenschutz|privacy|abuse|webmaster)@",
    re.I,
)
_FILE_TLDS = {"png", "jpg", "jpeg", "gif", "webp", "svg", "css", "js", "ico", "avif"}


def extract_contact_email(soup: BeautifulSoup) -> str:
    """Erste plausible Anbieter-E-Mail (mailto-Links zuerst), ohne Portal-/Systemadressen."""
    candidates = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            candidates.append(unquote(href[7:].split("?")[0]))
    candidates += [m.group(0) for m in _EMAIL_RE.finditer(soup.get_text(" ", strip=True))]
    for c in candidates:
        c = c.strip().strip(".,;:").lower()
        m = _EMAIL_RE.fullmatch(c)
        if not m or m.group(1).lower() in _FILE_TLDS or _NO_CONTACT.search(c):
            continue
        return c
    return ""


def enrich_from_detail(lst: Listing, html: str, today: date | None = None) -> None:
    """Fehlende Angaben aus der Detailseite eines Inserats ergänzen."""
    today = today or date.today()
    soup = make_soup(html)
    if not lst.contact_email:
        lst.contact_email = extract_contact_email(soup)
    for ld in extract_jsonld(soup, lst.url, lst.source, today):
        if lst.price is None and ld.price is not None:
            lst.price = ld.price
        if (lst.year is None or lst.year_estimated) and ld.year is not None:
            lst.year, lst.year_estimated = ld.year, False
        if lst.km is None and ld.km is not None:
            lst.km = ld.km
        if not lst.location and ld.location:
            lst.location = ld.location
        lst.foreign = lst.foreign or ld.foreign
        if ld.text and ld.text not in lst.text:
            lst.text = norm_ws(f"{lst.text} {ld.text}")
        break
    for t in soup(_NOISE_TAGS + ["nav", "footer", "aside", "form"]):
        t.decompose()
    for el in soup.find_all(True):
        if getattr(el, "decomposed", False) or el.attrs is None:  # Elternelement schon entfernt
            continue
        marker = " ".join(el.get("class", []) or []) + " " + str(el.get("id", ""))
        if marker.strip() and _NOISE_BLOCK.search(marker):
            el.decompose()
    main = soup.find("main") or soup.find(attrs={"role": "main"}) or soup.body or soup
    if not lst.title or len(lst.title) < 10:
        h1 = soup.find("h1")
        if h1:
            lst.title = norm_ws(h1.get_text(" ", strip=True))[:200]
    text = norm_ws(main.get_text(" ", strip=True))[:8000]
    fill_from_text(lst, text, today)
    if text and text[:200] not in lst.text:
        lst.text = norm_ws(f"{lst.text} {text}")[:12000]
    lst.details_loaded = True
