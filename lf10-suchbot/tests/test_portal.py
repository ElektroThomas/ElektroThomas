"""Tests für das Team-Portal (Flask-Testclient, offline, SMTP/WhatsApp gemockt)."""
import importlib.util
import re
import shutil
import tempfile
import unittest
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import yaml

HAVE_FLASK = importlib.util.find_spec("flask") is not None

HERE = Path(__file__).resolve().parent


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=30):
        self.host = host

    def starttls(self):
        pass

    def login(self, user, pw):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@unittest.skipUnless(HAVE_FLASK, "Flask nicht installiert")
class PortalTests(unittest.TestCase):
    def setUp(self):
        from suchportal import create_app

        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(HERE / "fixtures", self.tmp / "fixtures")
        cfg = yaml.safe_load((HERE / "demo_config.yaml").read_text(encoding="utf-8"))
        cfg["ausgabe"]["ordner"] = "out"
        cfg["email_konto"] = {"smtp_server": "smtp.test", "smtp_port": 587, "benutzer": "team@feuerwehr.test",
                              "passwort": "x", "absender": "team@feuerwehr.test",
                              "absender_name": "FF Musterstadt"}
        cfg["benachrichtigung"] = {"nur_kategorien": ["treffer", "knapp_ueber"], "min_score": 50}
        cfg["portal"] = {"titel": "Testportal", "organisation": "FF Musterstadt",
                         "basis_url": "https://portal.test", "anfragen": {"pause_sek": 0}}
        self.cfg_path = self.tmp / "config.yaml"
        self.cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
        self.app = create_app(self.cfg_path, start_jobs=False, log=lambda *_: None)
        self.app.config["TESTING"] = True
        self.c = self.app.test_client()
        FakeSMTP.sent = []
        self.smtp_patch = mock.patch("suchbot.notify.smtplib.SMTP", FakeSMTP)
        self.smtp_patch.start()

    def tearDown(self):
        self.smtp_patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- Hilfen
    def csrf(self, path="/"):
        html = self.c.get(path).get_data(as_text=True)
        m = re.search(r'name="csrf" value="([^"]+)"', html)
        return m.group(1) if m else ""

    def setup_admin(self):
        token = self.app.config["SETUP_TOKEN"]
        csrf = self.csrf(f"/einrichtung?token={token}")
        r = self.c.post("/einrichtung", data={"csrf": csrf, "token": token, "username": "admin",
                                              "display_name": "Anna Admin", "password": "geheim123",
                                              "password2": "geheim123", "email": "anna@test.de"})
        self.assertEqual(r.status_code, 302)

    def demo_run(self):
        self.app.extensions["jobs"].start_run("test", wait=True)

    def listing_url(self, title_part):
        html = self.c.get("/?ansicht=alle").get_data(as_text=True)
        for href, title in re.findall(r'href="(/inserat/[^"/]+)">([^<]+)</a>', html):
            if title_part in title:
                return href
        self.fail(f"{title_part} nicht in der Übersicht")

    # ----------------------------------------------------------------- Tests
    def test_setup_requires_token_and_login_works(self):
        self.assertEqual(self.c.get("/einrichtung?token=falsch").status_code, 403)
        self.setup_admin()
        self.assertEqual(self.c.get("/einrichtung").status_code, 302)  # nur einmal möglich
        csrf = self.csrf("/")
        self.c.post("/logout", data={"csrf": csrf})
        self.assertEqual(self.c.get("/").status_code, 302)
        csrf = self.csrf("/login")
        r = self.c.post("/login", data={"csrf": csrf, "username": "admin", "password": "falsch!!"})
        self.assertIn("falsch", r.get_data(as_text=True))
        r = self.c.post("/login", data={"csrf": csrf, "username": "Admin", "password": "geheim123"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.get("/").status_code, 200)

    def test_session_cookie_secure_only_over_https(self):
        path = f"/einrichtung?token={self.app.config['SETUP_TOKEN']}"  # Seite mit Formular -> Sitzung wird angelegt
        r = self.c.get(path, base_url="https://feuerwehr-pc.tail1234.ts.net")
        self.assertIn("Secure", r.headers.get("Set-Cookie", ""))
        r = self.app.test_client().get(path, base_url="http://192.168.178.20:8080")
        cookie = r.headers.get("Set-Cookie", "")
        self.assertTrue(cookie)
        self.assertNotIn("Secure", cookie)  # im eigenen Netz per http muss die Anmeldung auch klappen

    def test_csrf_and_roles(self):
        self.setup_admin()
        self.assertEqual(self.c.post("/haendler", data={"name": "X"}).status_code, 400)  # ohne CSRF-Token
        csrf = self.csrf("/team")
        self.c.post("/team", data={"csrf": csrf, "username": "max", "display_name": "Max", "password": "passwort1",
                                   "role": "mitglied"})
        member = self.app.test_client()
        csrf = re.search(r'name="csrf" value="([^"]+)"', member.get("/login").get_data(as_text=True)).group(1)
        member.post("/login", data={"csrf": csrf, "username": "max", "password": "passwort1"})
        self.assertEqual(member.get("/").status_code, 200)
        self.assertEqual(member.get("/team").status_code, 403)

    def test_workflow_status_assignee_comment(self):
        self.setup_admin()
        self.demo_run()
        url = self.listing_url("MAN TGM 13.290")
        csrf = self.csrf(url)
        self.c.post(url + "/status", data={"csrf": csrf, "status": "interessant", "assignee": "1",
                                           "comment": "Sieht gut aus"})
        self.c.post(url + "/kommentar", data={"csrf": csrf, "text": "Halle ist hoch genug"})
        html = self.c.get(url).get_data(as_text=True)
        self.assertIn("Status: Neu → Interessant", html)
        self.assertIn("Zuständig: Anna Admin", html)
        self.assertIn("Halle ist hoch genug", html)
        self.assertIn("Sieht gut aus", html)
        overview = self.c.get("/?zustaendig=ich").get_data(as_text=True)
        self.assertIn("MAN TGM 13.290", overview)
        self.assertNotIn("Scania P 280", overview)

    def test_listing_inquiry_and_reply_with_attachment(self):
        from suchportal.inquiries import process_reply
        from suchbot.store import connect

        self.setup_admin()
        self.demo_run()
        url = self.listing_url("Iveco Eurocargo")
        form = self.c.get(url + "/anfrage").get_data(as_text=True)
        self.assertIn("FF Musterstadt", form)  # Platzhalter {organisation} ersetzt
        csrf = self.csrf(url + "/anfrage")
        r = self.c.post(url + "/anfrage", data={"csrf": csrf, "to": "verkauf@haendler.test",
                                                "subject": "Anfrage zu Ihrem LF 10", "body": "Ist es noch da?"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(FakeSMTP.sent), 1)
        msg = FakeSMTP.sent[0]
        self.assertIn("[LF10-A1]", msg["Subject"])
        self.assertEqual(msg["Reply-To"], "team@feuerwehr.test")
        self.assertEqual(msg["Cc"], "anna@test.de")
        self.assertIn("Angefragt", self.c.get(url).get_data(as_text=True))

        reply = EmailMessage()
        reply["From"] = "Händler Müller <verkauf@haendler.test>"
        reply["Subject"] = "Re: " + msg["Subject"]
        reply["Message-ID"] = "<antwort-1@haendler.test>"
        reply.set_content("Ja, ist noch da. Preis 115.000 € inkl. Beladung.\n\nAm 9.11. schrieb FF:\n> Ist es noch da?")
        reply.add_attachment(b"%PDF-1.4 test", maintype="application", subtype="pdf", filename="Beladeliste.pdf")
        db = connect(self.app.config["DB_PATH"])
        self.assertTrue(process_reply(db, reply.as_bytes(), self.tmp / "out" / "anhaenge"))
        self.assertFalse(process_reply(db, reply.as_bytes(), self.tmp / "out" / "anhaenge"))  # kein Duplikat
        db.close()
        html = self.c.get(url).get_data(as_text=True)
        self.assertIn("Preis 115.000 € inkl. Beladung", html)
        self.assertNotIn("&gt; Ist es noch da?", html)  # Zitat abgeschnitten
        self.assertIn("Antwort erhalten", html)
        att = re.search(r'href="(/anhang/\d+)">Beladeliste.pdf', html).group(1)
        r = self.c.get(att)
        self.assertEqual((r.status_code, r.data), (200, b"%PDF-1.4 test"))
        r.close()
        self.assertEqual(self.app.test_client().get(att).status_code, 302)  # ohne Login kein Zugriff

    def test_dealers_and_bulk_inquiry(self):
        self.setup_admin()
        csrf = self.csrf("/haendler")
        for name, mail in (("Händler A", "a@haendler.test"), ("Händler B", "b@haendler.test"), ("Ohne Mail", "")):
            self.c.post("/haendler", data={"csrf": csrf, "name": name, "email": mail})
        compose = self.c.get("/haendler/anfrage").get_data(as_text=True)
        self.assertIn("ab Baujahr 2016", compose)
        self.assertNotIn('name="dealer" value="3"', compose)  # ohne E-Mail nicht wählbar
        r = self.c.post("/haendler/anfrage", data={"csrf": csrf, "dealer": ["1", "2"], "subject": "Suche LF 10",
                                                   "body": "Haben Sie etwas?"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(sorted(m["To"] for m in FakeSMTP.sent), ["a@haendler.test", "b@haendler.test"])
        self.assertTrue(all(m["Subject"].startswith("Suche LF 10 [LF10-A") for m in FakeSMTP.sent))
        self.assertIn("a@haendler.test", self.c.get("/anfragen").get_data(as_text=True))

    def test_inquiry_without_mail_config_shows_hint(self):
        self.setup_admin()
        self.demo_run()
        self.app.config["BOT_CONFIG"].mail_account = {}
        url = self.listing_url("Iveco Eurocargo")
        csrf = self.csrf(url + "/anfrage")
        r = self.c.post(url + "/anfrage", data={"csrf": csrf, "to": "x@y.de", "subject": "S", "body": "B"})
        self.assertIn("email_konto", r.get_data(as_text=True))
        self.assertIn("mailto:", r.get_data(as_text=True))

    def test_whatsapp_share_links(self):
        self.setup_admin()
        self.demo_run()
        html = self.c.get("/").get_data(as_text=True)
        self.assertIn("https://wa.me/?text=", html)
        url = self.listing_url("MAN TGM 13.290")
        detail = self.c.get(url).get_data(as_text=True)
        share = re.search(r'href="(https://wa\.me/\?text=[^"]+)"', detail).group(1)
        self.assertIn("portal.test%2Finserat%2F", share)  # Link ins Portal ist enthalten

    def test_team_notification_after_run(self):
        self.setup_admin()
        csrf = self.csrf("/profil")
        self.c.post("/profil", data={"csrf": csrf, "display_name": "Anna Admin", "email": "anna@test.de",
                                     "phone": "0170 1234567", "notify_email": "1"})
        self.demo_run()
        mails = [m for m in FakeSMTP.sent if "neue/geänderte Treffer" in m["Subject"]]
        self.assertEqual(len(mails), 1)
        body = mails[0].get_body(preferencelist=("plain",)).get_content()
        self.assertIn("https://portal.test/inserat/", body)
        FakeSMTP.sent = []
        self.demo_run()  # zweiter Lauf: nichts Neues -> keine erneute Mail
        self.assertEqual([m for m in FakeSMTP.sent if "Treffer" in m["Subject"]], [])

    def test_manual_listing(self):
        self.setup_admin()
        csrf = self.csrf("/erfassen")
        r = self.c.post("/erfassen", data={"csrf": csrf, "title": "MAN TGM LF 10 Werkfeuerwehr", "price": "120.000",
                                           "year": "2019", "notes": "1.200 l Wasser, mit Beladung"})
        self.assertEqual(r.status_code, 302)
        html = self.c.get(r.headers["Location"]).get_data(as_text=True)
        self.assertIn("manuell erfasst", html)
        self.assertIn("LF 10", html)
        self.assertIn("MAN TGM LF 10 Werkfeuerwehr", self.c.get("/").get_data(as_text=True))

    def test_scheduler_tick_starts_run_once(self):
        jobs = self.app.extensions["jobs"]
        cfg = yaml.safe_load(self.cfg_path.read_text(encoding="utf-8"))
        cfg["portal"]["suchzeiten"] = ["07:40"]
        cfg["portal"]["antworten_abrufen_minuten"] = 0
        self.cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
        with mock.patch.object(jobs, "start_run", return_value=True) as start:
            jobs._tick(datetime(2026, 11, 10, 7, 39))
            jobs._tick(datetime(2026, 11, 10, 7, 40))
            jobs._tick(datetime(2026, 11, 10, 7, 40))
        self.assertEqual(start.call_count, 1)


class WhatsAppTests(unittest.TestCase):
    def test_share_and_phone(self):
        from suchbot import whatsapp

        self.assertTrue(whatsapp.share_url("Hallo Welt & Co").startswith("https://wa.me/?text=Hallo%20Welt%20%26%20Co"))
        self.assertEqual(whatsapp.normalize_phone("0170 123 45 67"), "+491701234567")
        self.assertEqual(whatsapp.normalize_phone("0049 170 1234567"), "+491701234567")

    def test_callmebot_and_cloud_api(self):
        from suchbot import whatsapp

        ok = mock.Mock(status_code=200, text="Message queued")
        with mock.patch("suchbot.whatsapp.requests.get", return_value=ok) as get:
            n = whatsapp.send({"anbieter": "callmebot"},
                              [{"telefon": "0170 1234567", "callmebot_apikey": "123"}, {"telefon": "0171"}],
                              "Test", log=lambda *_: None)
        self.assertEqual(n, 1)
        self.assertEqual(get.call_args.kwargs["params"]["phone"], "+491701234567")
        with mock.patch("suchbot.whatsapp.requests.post", return_value=mock.Mock(status_code=200)) as post:
            whatsapp.send({"anbieter": "cloud_api", "cloud_api": {"phone_number_id": "99", "token": "t",
                                                                  "gruppe_id": "G1"}}, [], "Hallo", log=lambda *_: None)
            payload = post.call_args.kwargs["json"]
            self.assertEqual((payload["recipient_type"], payload["to"], payload["type"]), ("group", "G1", "text"))
            whatsapp.send({"anbieter": "cloud_api", "cloud_api": {"phone_number_id": "99", "token": "t"}},
                          [{"telefon": "0170 1234567"}], "Hallo", log=lambda *_: None)
            payload = post.call_args.kwargs["json"]
            self.assertEqual((payload["type"], payload["to"]), ("template", "491701234567"))


if __name__ == "__main__":
    unittest.main()
