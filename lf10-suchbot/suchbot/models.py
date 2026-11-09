from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Kategorien, in die ein Inserat nach der Bewertung einsortiert wird
TREFFER = "treffer"            # erfüllt Baujahr + Budget
KNAPP_UEBER = "knapp_ueber"    # bis zur Toleranz über Budget
PRUEFEN = "pruefen"            # Baujahr oder Preis unbekannt
VERWORFEN = "verworfen"

KATEGORIE_TITEL = {
    TREFFER: "Treffer (Baujahr und Budget passen)",
    KNAPP_UEBER: "Knapp über Budget (Verhandlungsspielraum?)",
    PRUEFEN: "Prüfen – Baujahr oder Preis fehlt im Inserat",
    VERWORFEN: "Verworfen",
}


@dataclass
class Listing:
    url: str
    source: str
    title: str = ""
    text: str = ""                    # Text der Ergebniskarte (+ ggf. Detailseite)
    price: float | None = None        # Preis wie im Inserat angegeben
    price_net: bool = False           # Preis als netto / zzgl. MwSt. gekennzeichnet
    price_on_request: bool = False
    negotiable: bool = False
    year: int | None = None
    year_estimated: bool = False      # Baujahr nur aus dem Titel geschätzt
    km: int | None = None
    location: str = ""
    foreign: bool = False             # eindeutig ausländischer Standort
    maybe_foreign: bool = False
    details_loaded: bool = False
    contact_email: str = ""           # E-Mail des Anbieters, falls auf der Detailseite angegeben
    manual: bool = False              # vom Team im Portal manuell erfasst

    # Ergebnis der Bewertung
    key: str = ""
    vtype: str = ""
    score: int = 0
    reasons: list[str] = field(default_factory=list)   # Pluspunkte
    flags: list[str] = field(default_factory=list)     # Hinweise / Warnungen
    category: str = ""
    reject_reason: str = ""
    price_gross: float | None = None

    # aus der Datenbank
    first_seen: str = ""
    is_new: bool = False
    previous_price: float | None = None
    also_on: list[str] = field(default_factory=list)  # gleiche Anzeige auf anderen Portalen

    def to_dict(self) -> dict:
        d = asdict(self)
        d["text"] = self.text[:500]
        return d

    def info_richness(self) -> int:
        return sum(
            x is not None and x != ""
            for x in (self.price, self.year, self.km, self.location, self.title)
        ) + min(len(self.text) // 200, 5)
