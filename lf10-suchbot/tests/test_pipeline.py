"""Ende-zu-Ende-Test mit den Beispielseiten (offline)."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from suchbot.cli import run
from suchbot.config import load_config

HERE = Path(__file__).resolve().parent


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(HERE / "fixtures", self.tmp / "fixtures")
        cfg = yaml.safe_load((HERE / "demo_config.yaml").read_text(encoding="utf-8"))
        cfg["ausgabe"]["ordner"] = "out"
        self.cfg_path = self.tmp / "config.yaml"
        self.cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self):
        cfg = load_config(self.cfg_path)
        with contextlib.redirect_stdout(io.StringIO()):
            run(cfg, notify_enabled=False)
        return cfg

    def _rows(self):
        import csv

        with open(self.tmp / "out" / "alle_inserate.csv", encoding="utf-8-sig") as f:
            return {r["titel"]: r for r in csv.DictReader(f, delimiter=";")}

    def test_end_to_end(self):
        self._run()
        rows = self._rows()
        def cat(prefix):
            hits = [r["kategorie"] for t, r in rows.items() if t.startswith("BEISPIEL " + prefix)]
            self.assertEqual(len(hits), 1, prefix)
            return hits[0]

        self.assertEqual(len(rows), 13)
        self.assertEqual(cat("MAN TGM 13.290"), "treffer")
        self.assertEqual(cat("Mercedes-Benz Atego 1530"), "knapp_ueber")
        self.assertEqual(cat("Fuso Canter"), "pruefen")
        self.assertEqual(cat("Iveco Eurocargo"), "treffer")  # Baujahr/Preis von der Detailseite
        self.assertEqual(cat("Scania P 280 HLF 20"), "treffer")  # JSON-LD
        self.assertEqual(cat("Feuerwehr Löschgruppenfahrzeug LF 10 MAN"), "treffer")  # netto -> brutto
        for prefix in ("Iveco Magirus", "Mercedes-Benz Sprinter", "MAN TGM 18.290", "Wiking",
                       "Feuerwehrschläuche", "Mercedes Atego 1326"):
            self.assertEqual(cat(prefix), "verworfen", prefix)
        html = (self.tmp / "out" / "bericht.html").read_text(encoding="utf-8")
        self.assertIn("DEMO-MODUS", html)
        self.assertIn("NEU", html)

    def test_second_run_detects_price_drop(self):
        self._run()
        page = self.tmp / "fixtures" / "portal_liste.html"
        page.write_text(page.read_text(encoding="utf-8").replace("139.000 €", "129.000 €"), encoding="utf-8")
        self._run()
        rows = self._rows()
        tgm = next(r for t, r in rows.items() if "TGM 13.290" in t)
        self.assertEqual(tgm["neu"], "")  # schon bekannt
        html = (self.tmp / "out" / "bericht.html").read_text(encoding="utf-8")
        self.assertIn("PREIS ↓", html)
        self.assertIn("vorher 139.000 €", html)


if __name__ == "__main__":
    unittest.main()
