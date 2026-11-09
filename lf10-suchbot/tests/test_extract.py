import re
import unittest
from datetime import date

from suchbot.extract import (
    canonical_url,
    enrich_from_detail,
    extract_listings,
    listing_key,
    parse_km,
    parse_location,
    parse_price,
    parse_water_liters,
    parse_year,
)
from suchbot.models import Listing

TODAY = date(2026, 11, 9)


class PriceTests(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_price("139.000 €")[0], 139000)
        self.assertEqual(parse_price("€ 89.500,-")[0], 89500)
        self.assertEqual(parse_price("Preis: 120000 EUR")[0], 120000)
        self.assertEqual(parse_price("14.999 €")[0], 14999)

    def test_net_and_gross(self):
        price, net, _, _ = parse_price("125.000 € netto")
        self.assertEqual((price, net), (125000, True))
        price, net, _, _ = parse_price("119.000 € zzgl. 19 % MwSt.")
        self.assertTrue(net)
        # Brutto- und Nettopreis angegeben -> brutto bevorzugen
        price, net, _, _ = parse_price("125.966 € (Netto) 149.900 € (Brutto)")
        self.assertEqual((price, net), (149900, False))

    def test_year_not_glued_to_price(self):
        # "2018 149.900 €" darf nicht zu 2018149900 verschmelzen
        self.assertEqual(parse_price("EZ 2018 149.900 €")[0], 149900)

    def test_space_as_thousands_separator(self):
        self.assertEqual(parse_price("27 900 €")[0], 27900)
        self.assertEqual(parse_price("27 900,00 €")[0], 27900)
        self.assertEqual(parse_price("Preis: 139 000 EUR")[0], 139000)

    def test_preceding_numbers_do_not_stick_to_price(self):
        self.assertEqual(parse_price("Atego 1530 AF 4x4 139.000 €")[0], 139000)
        self.assertEqual(parse_price("HLF 10 159.000 €")[0], 159000)
        self.assertEqual(parse_price("MAN TGM 4x4 139 000 €")[0], 139000)
        self.assertEqual(parse_km("Allrad 4x4 18 500 km"), 18500)

    def test_on_request_and_vb(self):
        price, _, on_req, nego = parse_price("Preis auf Anfrage")
        self.assertIsNone(price)
        self.assertTrue(on_req)
        self.assertTrue(parse_price("6.900 € VB")[3])

    def test_ignores_small_amounts_and_rates(self):
        self.assertIsNone(parse_price("12 €")[0])
        self.assertEqual(parse_price("Leasing 1.299 € / Monat, Kaufpreis 99.000 €")[0], 99000)


class YearTests(unittest.TestCase):
    def test_labeled(self):
        self.assertEqual(parse_year("EZ 05/2018, 18.500 km", TODAY), (2018, False))
        self.assertEqual(parse_year("Erstzulassung: 2019", TODAY)[0], 2019)
        self.assertEqual(parse_year("Baujahr 1996", TODAY)[0], 1996)
        self.assertEqual(parse_year("Bj. 2020", TODAY)[0], 2020)
        self.assertEqual(parse_year("Year of construction 2017", TODAY)[0], 2017)

    def test_inspection_date_is_not_build_year(self):
        self.assertEqual(parse_year("HU 05/2026, top Zustand", TODAY), (None, False))
        self.assertEqual(parse_year("TÜV bis 10/2027, EZ 2018", TODAY)[0], 2018)

    def test_future_placeholder_rejected(self):
        # Platzhalter wie "EZ 12/2026" (liegt in der Zukunft) nicht übernehmen
        self.assertEqual(parse_year("EZ 12/2026", TODAY), (None, False))

    def test_bare_year_only_from_title(self):
        self.assertEqual(parse_year("kein Datum", TODAY, title="MAN TGM LF 10 2018"), (2018, True))
        self.assertEqual(parse_year("", TODAY, title="RLF-A 2000 Rosenbauer")[0], None)
        self.assertEqual(parse_year("", TODAY, title="Tank 1600 l")[0], None)


class MiscParserTests(unittest.TestCase):
    def test_km(self):
        self.assertEqual(parse_km("18.500 km"), 18500)
        self.assertEqual(parse_km("18 500 km"), 18500)
        self.assertEqual(parse_km("Kilometerstand: 20.500"), 20500)
        self.assertIsNone(parse_km("Höchstgeschwindigkeit 90 km/h"))

    def test_location(self):
        self.assertEqual(parse_location("DE-12345 Musterstadt"), "12345 Musterstadt")
        self.assertEqual(parse_location("86462 Langweid am Lech"), "86462 Langweid am Lech")
        self.assertEqual(parse_location("15000 Euro"), "")

    def test_water(self):
        self.assertEqual(parse_water_liters("Löschwasserbehälter 1.600 l, Pumpe 2000 l/min"), 1600)
        self.assertEqual(parse_water_liters("1000 Liter Tank"), 1000)
        self.assertIsNone(parse_water_liters("FPN 10-1000"))


class UrlTests(unittest.TestCase):
    def test_truckscout_and_maschinensucher_share_ids(self):
        a = listing_key("https://www.truckscout24.de/tsp/ts-223-89-012")
        b = listing_key("https://www.maschinensucher.de/iveco-ff140e25+hlf+10/i-22389012")
        self.assertEqual(a, b)

    def test_mobile_de_keeps_only_id(self):
        url = "https://suchen.mobile.de/fahrzeuge/details.html?id=123&utm_source=mail&action=x"
        self.assertEqual(canonical_url(url), "https://suchen.mobile.de/fahrzeuge/details.html?id=123")

    def test_tracking_removed(self):
        url = "https://www.kleinanzeigen.de/s-anzeige/lf-10/3109949845-276-7105?utm_source=email#top"
        self.assertEqual(canonical_url(url), "https://www.kleinanzeigen.de/s-anzeige/lf-10/3109949845-276-7105")
        self.assertEqual(listing_key(url), "ka:3109949845")


class CardExtractionTests(unittest.TestCase):
    HTML = """
    <html><body>
      <nav><a href="/tsp/ts-111-11-111">Merkliste</a></nav>
      <div class="list">
        <div class="card"><h3><a href="/tsp/ts-111-11-111">MAN TGM LF 10</a></h3>
          <span>EZ 04/2018</span><span>139.000 €</span><span>DE-12345 Musterstadt</span></div>
        <div class="card"><a href="/tsp/ts-222-22-222"><img alt="Atego HLF 10"></a>
          <p>Mercedes Atego HLF 10</p><span>Baujahr 2019</span><span>159.000 €</span></div>
        <a href="/impressum">Impressum</a>
      </div>
    </body></html>"""

    def test_cards(self):
        found = extract_listings(self.HTML, "https://www.truckscout24.de/x", "ts",
                                 detail_re=re.compile(r"/tsp/ts-"), today=TODAY)
        by_url = {x.url.rsplit("/", 1)[1]: x for x in found}
        self.assertEqual(set(by_url), {"ts-111-11-111", "ts-222-22-222"})
        lf = by_url["ts-111-11-111"]
        # Die Karte gewinnt gegen den Merklisten-Link in der Navigation
        self.assertEqual(lf.title, "MAN TGM LF 10")
        self.assertEqual((lf.year, lf.price, lf.location), (2018, 139000, "12345 Musterstadt"))
        hlf = by_url["ts-222-22-222"]
        self.assertEqual((hlf.year, hlf.price), (2019, 159000))

    def test_generic_mode_uses_keywords(self):
        html = '<ul><li><a href="/fz/1">LF 10 MAN 2018</a> 120.000 €</li><li><a href="/kontakt">Kontakt</a></li></ul>'
        found = extract_listings(html, "https://haendler.example/bestand", "h",
                                 keyword_re=re.compile(r"\bLF\b", re.I), today=TODAY)
        self.assertEqual([x.url for x in found], ["https://haendler.example/fz/1"])

    def test_detail_page_ignores_similar_offers(self):
        lst = Listing(url="https://x.example/1", source="x", title="Iveco LF 10")
        html = """<html><body><main><h1>Iveco LF 10</h1><p>Erstzulassung 03/2017</p><p>119.000 € netto</p>
                  <div class="similar-offers">Baujahr 1991 – 14.900 €</div></main></body></html>"""
        enrich_from_detail(lst, html, TODAY)
        self.assertEqual((lst.year, lst.price, lst.price_net), (2017, 119000, True))


if __name__ == "__main__":
    unittest.main()
