import unittest

from suchbot.classify import Criteria, classify, detect_type
from suchbot.models import KNAPP_UEBER, PRUEFEN, TREFFER, VERWORFEN, Listing


def make(title, text="", **kw):
    return Listing(url="https://x.example/" + title, source="test", title=title, text=text, **kw)


CRIT = Criteria(min_year=2016, max_price=150000)


class TypeTests(unittest.TestCase):
    def test_types(self):
        cases = {
            "MAN TGM 13.290 LF 10": "LF 10",
            "Atego LF10 Ziegler": "LF 10",
            "HLF 10 Rosenbauer": "HLF 10",
            "HLF10": "HLF 10",
            "HLF 20/16 Schlingmann": "HLF 20",
            "LF 20 KatS": "LF 20",
            "LF 10/6 Iveco": "LF 10/6 (alte Norm)",
            "LF 8/6": "LF 8",
            "Mittleres Löschfahrzeug": "MLF",
            "MLF Fuso Canter": "MLF",
            "TSF-W Sprinter": "TSF-W",
            "TLF 3000": "TLF",
            "Löschgruppenfahrzeug MAN": "LF (Typ unklar)",
            "DAF LF 55 Pritsche": None,
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(detect_type(title, "")[0], expected)


class ClassifyTests(unittest.TestCase):
    def test_hit(self):
        x = make("MAN TGM LF 10", "1.200 l, FPN 10-1000, mit Beladung", year=2018, price=139000)
        classify(x, CRIT)
        self.assertEqual(x.category, TREFFER)
        self.assertGreaterEqual(x.score, 85)

    def test_net_price_is_grossed_up(self):
        x = make("LF 10 MAN", year=2017, price=130000, price_net=True)  # 154.700 brutto
        classify(x, CRIT)
        self.assertEqual(x.category, KNAPP_UEBER)
        self.assertEqual(x.price_gross, 154700)

    def test_over_budget_rejected(self):
        x = make("HLF 20", year=2020, price=240000)
        classify(x, CRIT)
        self.assertEqual((x.category, x.reject_reason), (VERWORFEN, "über Budget"))

    def test_too_old(self):
        x = make("LF 10/6", year=2009, price=60000)
        classify(x, CRIT)
        self.assertEqual(x.reject_reason, "zu alt")

    def test_unknown_year_goes_to_check(self):
        x = make("LF 10 Atego", price=120000)
        classify(x, CRIT)
        self.assertEqual(x.category, PRUEFEN)
        self.assertIn("Baujahr unbekannt", x.flags)

    def test_toys_parts_and_other_vehicles(self):
        for title, reason in (
            ("Wiking LF 10 1:87", "Modell/Spielzeug"),
            ("Atego LF10 Rolläden", "Teile/Gesuch, kein Fahrzeugangebot"),
            ("Sprinter RTW", "anderer Fahrzeugtyp (RTW/ELW/DLK/GW …)"),
            ("Drehleiter DLK 23/12", "anderer Fahrzeugtyp (RTW/ELW/DLK/GW …)"),
        ):
            with self.subTest(title=title):
                x = make(title, year=2019, price=50000)
                classify(x, CRIT)
                self.assertEqual(x.reject_reason, reason)

    def test_foreign(self):
        x = make("LF 20", year=2018, price=100000, foreign=True)
        classify(x, CRIT)
        self.assertEqual(x.reject_reason, "Standort Ausland")

    def test_defect_penalty(self):
        good = make("LF 10", year=2018, price=100000)
        bad = make("LF 10", "Pumpe defekt", year=2018, price=100000)
        classify(good, CRIT)
        classify(bad, CRIT)
        self.assertLess(bad.score, good.score)

    def test_ranking_order(self):
        lf10 = make("LF 10", year=2018, price=100000)
        mlf = make("MLF", year=2018, price=100000)
        tsfw = make("TSF-W", year=2018, price=100000)
        for x in (lf10, mlf, tsfw):
            classify(x, CRIT)
        self.assertGreater(lf10.score, mlf.score)
        self.assertGreater(mlf.score, tsfw.score)


if __name__ == "__main__":
    unittest.main()
