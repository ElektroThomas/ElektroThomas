"""Abruf-Logik (robots.txt, Sperren) gegen einen lokalen Testserver + E-Mail-Auswertung."""
import re
import threading
import unittest
from datetime import date
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from suchbot.config import KNOWN_DETAIL_PATTERNS
from suchbot.extract import extract_listings
from suchbot.fetch import Fetcher, FetchError, FetchSettings
from suchbot.mailimport import _html_of


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        routes = {
            "/robots.txt": (200, "User-agent: *\nDisallow: /privat/\n"),
            "/liste": (200, "<html><body>ok</body></html>"),
            "/privat/liste": (200, "geheim"),
            "/gesperrt": (403, "Forbidden"),
            "/captcha": (200, "<html>Bitte bestätigen: captcha</html>"),
        }
        code, body = routes.get(self.path, (404, "nicht gefunden"))
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def fetcher(self):
        return Fetcher(FetchSettings(user_agent="test", delay_min=0, delay_max=0, retries=0), log=lambda *_: None)

    def test_ok_and_robots(self):
        f = self.fetcher()
        self.assertIn("ok", f.get(self.base + "/liste"))
        with self.assertRaises(FetchError) as ctx:
            f.get(self.base + "/privat/liste")
        self.assertEqual(ctx.exception.kind, "robots")

    def test_blocked_and_captcha(self):
        f = self.fetcher()
        with self.assertRaises(FetchError) as ctx:
            f.get(self.base + "/gesperrt")
        self.assertEqual(ctx.exception.kind, "blockiert")
        # nach einer Sperre wird der Host in diesem Lauf nicht mehr angefragt
        with self.assertRaises(FetchError):
            f.get(self.base + "/liste")
        with self.assertRaises(FetchError) as ctx:
            self.fetcher().get(self.base + "/captcha")
        self.assertEqual(ctx.exception.kind, "blockiert")


class MailTests(unittest.TestCase):
    def test_alert_mail(self):
        msg = EmailMessage()
        msg["From"] = "Kleinanzeigen <noreply@kleinanzeigen.de>"
        msg.set_content("Neue Anzeigen")
        msg.add_alternative(
            '<table><tr><td><a href="https://www.kleinanzeigen.de/s-anzeige/lf-10-man/123456789-276-1?utm_source=email">'
            "LF 10 MAN TGM EZ 2018</a><br>135.000 € VB<br>01067 Dresden</td></tr>"
            '<tr><td><a href="https://www.kleinanzeigen.de/m-einstellungen.html">Einstellungen</a></td></tr></table>',
            subtype="html",
        )
        html = _html_of(msg)
        detail_re = re.compile("|".join(f"(?:{p})" for p in KNOWN_DETAIL_PATTERNS), re.I)
        found = extract_listings(html, "", "E-Mail", detail_re=detail_re, today=date(2026, 11, 9))
        self.assertEqual(len(found), 1)
        x = found[0]
        self.assertEqual(x.key, "ka:123456789")
        self.assertEqual((x.year, x.price, x.location), (2018, 135000, "01067 Dresden"))

    def test_plain_text_mail(self):
        msg = EmailMessage()
        msg["From"] = "mobile.de <service@mobile.de>"
        msg.set_content("HLF 10 Atego, EZ 2019, 149.000 €\nhttps://suchen.mobile.de/fahrzeuge/details.html?id=987&ref=mail\n")
        html = _html_of(msg)
        self.assertIn('href="https://suchen.mobile.de/fahrzeuge/details.html?id=987&amp;ref=mail"', html)


if __name__ == "__main__":
    unittest.main()
