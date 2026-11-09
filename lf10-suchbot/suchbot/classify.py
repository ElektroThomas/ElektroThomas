"""Fahrzeugtyp erkennen, Ausstattung bewerten und gegen das Suchprofil filtern."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .extract import parse_water_liters
from .models import KNAPP_UEBER, PRUEFEN, TREFFER, VERWORFEN, Listing

_I = re.I

# Reihenfolge wichtig: spezifische Muster zuerst
TYPE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("HLF 20", re.compile(r"\bH\s*LF\s*-?\s*20(?:\s*/\s*\d+)?\b", _I)),
    ("HLF 10", re.compile(r"\bH\s*LF\s*-?\s*10(?:\s*/\s*\d+)?\b", _I)),
    ("LF 10/6 (alte Norm)", re.compile(r"(?<!DAF )\bLF\s*-?\s*10\s*/\s*6\b", _I)),
    ("LF 10", re.compile(r"(?<!DAF )\bLF\s*-?\s*10\b", _I)),
    ("LF 20", re.compile(r"(?<!DAF )\bLF\s*-?\s*20(?:\s*/\s*\d+)?\b", _I)),
    ("LF 16", re.compile(r"(?<!DAF )\bLF\s*-?\s*16(?:\s*/\s*\d+)?\b", _I)),
    ("LF 8", re.compile(r"(?<!DAF )\bLF\s*-?\s*8(?:\s*/\s*\d+)?\b", _I)),
    ("MLF", re.compile(r"\bMLF\b|mittleres\s+l(?:ö|oe)schfahrzeug", _I)),
    ("StLF", re.compile(r"\bStLF\b|staffell(?:ö|oe)schfahrzeug", _I)),
    ("TSF-W", re.compile(r"\bTSF\s*-?\s*W\b", _I)),
    ("RLF-A", re.compile(r"\bRLF\b|r(?:ü|ue)stl(?:ö|oe)schfahrzeug", _I)),
    ("TLF", re.compile(r"\b[GS]?TLF\b|tankl(?:ö|oe)schfahrzeug", _I)),
    ("KLF", re.compile(r"\bKLF\b|kleinl(?:ö|oe)schfahrzeug", _I)),
    ("TSF", re.compile(r"\bTSF\b|tragkraftspritzenfahrzeug", _I)),
    ("LF (Typ unklar)", re.compile(r"l(?:ö|oe)schgruppenfahrzeug|gruppenl(?:ö|oe)schfahrzeug|(?<!DAF )\bLF\b", _I)),
    ("Löschfahrzeug (Typ unklar)", re.compile(r"l(?:ö|oe)schfahrzeug|fire\s*(?:truck|engine)|brandweer|pompier", _I)),
]
GENERIC_FIRE = "Feuerwehrfahrzeug (Typ unklar)"

DEFAULT_TYPE_SCORES = {
    "HLF 10": 75,
    "LF 10": 70,
    "HLF 20": 68,
    "LF 20": 65,
    "LF 10/6 (alte Norm)": 60,
    "MLF": 55,
    "RLF-A": 55,
    "LF (Typ unklar)": 45,
    "LF 16": 45,
    "StLF": 45,
    "Löschfahrzeug (Typ unklar)": 40,
    "LF 8": 35,
    "TSF-W": 35,
    "TLF": 30,
    GENERIC_FIRE: 30,
    "KLF": 25,
    "TSF": 20,
}

_TOY = re.compile(
    r"\b1\s*:\s*(?:87|43|50|24|18|72|160)\b|modellauto|modellbau|modellfahrzeug|spielzeug|\bsiku\b|"
    r"\bwiking\b|\bherpa\b|\brietze\b|\bbruder\b|playmobil|\blego\b|miniatur|bausatz|diecast|\bh0\b",
    _I,
)
_PARTS = re.compile(
    r"ersatzteil|teiletr(?:ä|ae)ger|ausschlachten|rolll?(?:ä|ae)den|rolltore?\b|mannschaftssitze|"
    r"\bsitzbank\b|\bwir\s+kaufen\b|\bankauf\b|\bsuche\b",
    _I,
)
_OTHER_VEHICLE = re.compile(
    r"\b(?:RTW|KTW|NEF|NAW|ITW|Rettungswagen|Krankenwagen|Krankentransport\w*|ELW\s*\d?|KdoW|"
    r"Kommandowagen|Einsatzleitwagen|MTW|MTF|MZF|Mannschaftstransport\w*|DLK|DLA|Drehleiter|"
    r"Hubrettung\w*|Teleskopmast|Gelenkmast|GW|GW-\w+|Ger(?:ä|ae)tewagen|R(?:ü|ue)stwagen|RW\s*\d?|"
    r"Schlauchwagen|WLF|Wechsellader\w*|Abrollbeh(?:ä|ae)lter|AB-\w+|Boot|Anh(?:ä|ae)nger|"
    r"Wohnmobil|Bus)\b",
    _I,
)
_FIRE = re.compile(r"feuerwehr|l(?:ö|oe)sch|brandschutz|fire\s*(?:truck|engine|fighting)|brandweer|pompier", _I)
_VEHICLE = re.compile(
    r"\b(?:MAN|Mercedes|Benz|Atego|Actros|Axor|Unimog|Sprinter|Iveco|Magirus|Eurocargo|Daily|Scania|"
    r"Volvo|Renault|DAF|Fuso|Canter|Ford|VW|Crafter|TGM|TGL|TGS|Rosenbauer|Ziegler|Schlingmann|"
    r"Lentner|Empl|Freytag|BTG|Furtw(?:ä|ae)ngler|Allrad|4x4|4x2|Doka|Doppelkabine|Fahrgestell|"
    r"Erstzulassung|EZ|LKW|Fahrzeug|Feuerwehrauto|Feuerwehrfahrzeug)\b|\bkm\b",
    _I,
)

EQUIPMENT: list[tuple[re.Pattern, int, str]] = [
    (re.compile(r"\bFPN\s*10\s*-?\s*(?:1000|2000)|feuerl(?:ö|oe)schkreiselpumpe|einbaupumpe|heckpumpe|"
                r"fahrzeugpumpe|normaldruckpumpe|\bFP\s*(?:8|16|24)\s*/\s*8\b", _I), 5, "feste Pumpe"),
    (re.compile(r"gruppenkabine|mannschaftskabine|\b1\s*[/+:]\s*8\b|\b9\s*(?:sitze|sitzpl(?:ä|ae)tze|personen)|"
                r"doppelkabine|\bdoka\b", _I), 3, "Gruppenbesatzung"),
    (re.compile(r"atemschutz|pressluftatmer|\bPA\b|\bPA-", _I), 3, "Atemschutz"),
    (re.compile(r"hydraulisch\w*\s+rettung|rettungssatz|rettungsschere|spreizer|schneidger(?:ä|ae)t|"
                r"rettungszylinder", _I), 4, "hydr. Rettungssatz"),
    (re.compile(r"lichtmast", _I), 2, "Lichtmast"),
    (re.compile(r"stromerzeuger|generator", _I), 2, "Stromerzeuger"),
    (re.compile(r"schnellangriff", _I), 2, "Schnellangriff"),
    (re.compile(r"steckleiter|schiebleiter|multifunktionsleiter", _I), 1, "Leitern"),
    (re.compile(r"allrad|\b4\s*x\s*4\b|\b\d{3,4}\s*AF\b", _I), 2, "Allrad"),
    (re.compile(r"automatik|automatic|allison", _I), 1, "Automatik"),
    (re.compile(r"DIN\s*14530|DIN\s*EN\s*1846", _I), 2, "DIN-Norm"),
    (re.compile(r"mit\s+(?:kompletter\s+|voller\s+|feuerwehrtechnischer\s+|der\s+)?beladung|"
                r"inkl\.?\s*(?:der\s+)?beladung|komplett\s+beladen|voll\s+beladen|"
                r"beladung\s+(?:ist\s+)?(?:vorhanden|komplett|vollst(?:ä|ae)ndig)", _I), 5, "mit Beladung"),
    (re.compile(r"w(?:ä|ae)rmebildkamera", _I), 1, "Wärmebildkamera"),
    (re.compile(r"umfeldbeleuchtung", _I), 1, "Umfeldbeleuchtung"),
    (re.compile(r"schaummittel|zumischer|druckzumischanlage", _I), 1, "Schaum"),
]
PENALTIES: list[tuple[re.Pattern, int, str]] = [
    (re.compile(r"ohne\s+(?:feuerwehrtechnische\s+|jegliche\s+)?beladung|beladung\s+nicht\s+(?:enthalten|im\s+preis)|"
                r"exkl\.?\s*beladung|ohne\s+ausr(?:ü|ue)stung", _I), -10, "ohne Beladung"),
    (re.compile(r"defekt|motorschaden|getriebeschaden|undicht|bastler|unfallfahrzeug|unfallschaden|"
                r"nicht\s+fahrbereit|reparaturbed(?:ü|ue)rftig", _I), -12, "Mangel/Defekt erwähnt"),
]


@dataclass
class Criteria:
    min_year: int
    max_price: float
    price_basis: str = "brutto"       # brutto | netto
    vat: float = 0.19
    tolerance: float = 0.10           # Anteil über Budget für "knapp über"
    min_score: int = 35
    min_price: float = 10_000         # darunter: Teile, Modelle, Schrott
    only_germany: bool = True
    show_unclear: bool = True
    type_scores: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_TYPE_SCORES))


def fmt_thousands(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


def detect_type(title: str, text: str) -> tuple[str | None, bool]:
    """-> (Typ, im_Titel_gefunden)"""
    for name, rx in TYPE_PATTERNS:
        if rx.search(title):
            return name, True
    for name, rx in TYPE_PATTERNS:
        if rx.search(text):
            return name, False
    return None, False


def _reject(lst: Listing, reason: str) -> None:
    lst.category = VERWORFEN
    lst.reject_reason = reason


def classify(lst: Listing, crit: Criteria) -> None:
    lst.reasons, lst.flags, lst.reject_reason = [], [], ""
    title = lst.title or ""
    text = f"{title} {lst.text}"

    if _TOY.search(title):
        return _reject(lst, "Modell/Spielzeug")
    if _PARTS.search(title):
        return _reject(lst, "Teile/Gesuch, kein Fahrzeugangebot")

    vtype, in_title = detect_type(title, lst.text)
    if not in_title and _OTHER_VEHICLE.search(title):
        return _reject(lst, "anderer Fahrzeugtyp (RTW/ELW/DLK/GW …)")
    if vtype is None:
        if _FIRE.search(text) and _VEHICLE.search(text):
            vtype = GENERIC_FIRE
        else:
            return _reject(lst, "kein Feuerwehr-Löschfahrzeug erkannt")
    lst.vtype = vtype
    base = crit.type_scores.get(vtype, 0)
    if base <= 0:
        return _reject(lst, f"Typ {vtype} ausgeschlossen")

    # --- Baujahr
    if lst.year is not None:
        if lst.year < crit.min_year:
            return _reject(lst, "zu alt")
        if lst.year_estimated:
            lst.flags.append("Baujahr nur aus Titel geschätzt")
    else:
        lst.flags.append("Baujahr unbekannt")

    # --- Preis
    lst.price_gross = None
    if lst.price is not None:
        gross = lst.price
        if lst.price_net and crit.price_basis == "brutto":
            gross = round(lst.price * (1 + crit.vat))
            lst.flags.append(f"Netto-Preis, brutto ≈ {fmt_thousands(gross)} €")
        lst.price_gross = gross
        if gross < crit.min_price:
            return _reject(lst, "Preis unplausibel niedrig (Teile/Modell/Schrott?)")
        if gross > crit.max_price * (1 + crit.tolerance):
            return _reject(lst, "über Budget")
    elif lst.price_on_request:
        lst.flags.append("Preis auf Anfrage")
    else:
        lst.flags.append("kein Preis gefunden")
    if lst.negotiable:
        lst.flags.append("VB")

    # --- Standort
    if lst.foreign and crit.only_germany:
        return _reject(lst, "Standort Ausland")
    if lst.maybe_foreign and not lst.foreign:
        lst.flags.append("Standort evtl. Ausland")

    # --- Score
    score = base
    lst.reasons.append(f"{vtype} ({base:+d})")
    bonus = 0
    water = parse_water_liters(text)
    if water:
        pts = 6 if water >= 1200 else 4 if water >= 1000 else 2 if water >= 600 else 0
        if pts:
            bonus += pts
            lst.reasons.append(f"Wasser {fmt_thousands(water)} l ({pts:+d})")
    for rx, pts, label in EQUIPMENT:
        if rx.search(text):
            bonus += pts
            lst.reasons.append(f"{label} ({pts:+d})")
    score += min(bonus, 30)
    if lst.year is not None:
        age_pts = max(0, min(5, lst.year - crit.min_year))
        if age_pts:
            score += age_pts
            lst.reasons.append(f"Baujahr {lst.year} ({age_pts:+d})")
    for rx, pts, label in PENALTIES:
        if rx.search(text):
            score += pts
            lst.flags.append(f"{label} ({pts:+d})")
    lst.score = max(0, min(100, score))

    if lst.score < crit.min_score:
        return _reject(lst, "Score zu niedrig")

    if lst.year is None or lst.price_gross is None:
        if not crit.show_unclear:
            return _reject(lst, "Baujahr/Preis unbekannt")
        lst.category = PRUEFEN
    elif lst.price_gross > crit.max_price:
        lst.category = KNAPP_UEBER
    else:
        lst.category = TREFFER


def missing_core_data(lst: Listing) -> bool:
    return lst.year is None or lst.year_estimated or lst.price is None


def needs_details(lst: Listing, for_equipment: bool = True) -> bool:
    """Lohnt es sich, die Detailseite zu laden? (fehlendes Baujahr/Preis, ggf. Ausstattung)"""
    if lst.details_loaded:
        return False
    if lst.category == VERWORFEN and lst.reject_reason != "Score zu niedrig":
        return False
    return missing_core_data(lst) or (for_equipment and len(lst.text) < 400)
