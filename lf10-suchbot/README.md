# LF10-Suchbot

Der Bot durchsucht deutsche Gebrauchtfahrzeug-Portale nach **Löschfahrzeugen, die mit einem LF 10 vergleichbar sind**. Voreingestellt sind: **höchstens 10 Jahre alt** (Baujahr/EZ ab 2016), **Budget bis 150.000 € brutto**, **ganz Deutschland**. Jedes Inserat bekommt einen Score für die Vergleichbarkeit mit dem LF 10. Das Ergebnis ist ein übersichtlicher Bericht im Browser. Optional meldet der Bot neue Treffer per E-Mail, Telegram oder WhatsApp.

Welche Fahrzeugtypen als Alternative in Frage kommen, steht in **[LF10-Alternativen.md](LF10-Alternativen.md)**.

> **Team-Portal:** Wenn mehrere Personen zusammenarbeiten, `start_portal.bat` bzw. `python portal.py` starten. Das ist eine Web-Oberfläche mit eigenem Zugang je Person, Status und Zuständigkeit pro Fahrzeug, Kommentaren, E-Mail-Anfragen an Verkäufer und Händler (Antworten werden automatisch zugeordnet) und WhatsApp-Teilen. Anleitung: **[PORTAL.md](PORTAL.md)**. Das Portal läuft kostenlos auf einem eigenen Windows-PC (`windows\autostart_einrichten.bat`), von unterwegs per VPN (Tailscale oder FRITZ!Box) erreichbar.

## Schnellstart

**Windows:** [Python](https://www.python.org/downloads/) (Version 3.10 oder neuer) installieren und dabei den Haken bei „Add python.exe to PATH“ setzen. Dann **`start_suchbot.bat`** doppelklicken. Die Skript-Datei installiert die Pakete, startet die Suche und öffnet den Bericht.

**Linux/macOS/Windows-Konsole:**

```bash
cd lf10-suchbot
python -m pip install -r requirements.txt
python suchbot.py --demo     # Offline-Demo mit Beispielseiten (keine echten Angebote)
python suchbot.py            # echte Suche
```

Ergebnisse im Ordner `ausgabe/`:

| Datei | Inhalt |
|---|---|
| `bericht.html` | Bericht zum Öffnen im Browser: Treffer, „knapp über Budget“, „Prüfen“ (Baujahr/Preis fehlt), Quellen-Status, Links für die manuelle Suche |
| `treffer.csv` | Treffer für Excel (Semikolon-getrennt) |
| `alle_inserate.csv` | alle gelesenen Inserate, inkl. Grund fürs Aussortieren |
| `treffer.json` | Treffer maschinenlesbar |
| `suchbot.db` | Gedächtnis zwischen den Läufen, erkennt **neue** Inserate und **Preissenkungen** |

Ein Lauf dauert einige Minuten, weil der Bot pro Portal 4–8 Sekunden Pause zwischen den Abrufen macht.

## Was der Bot durchsucht

| Quelle | Art | Hinweis |
|---|---|---|
| truckscout24 | Kategorie „Feuerwehr & Rettung“, bis 15 Seiten | größter Feuerwehr-Bestand |
| Maschinensucher | Kategorie „Feuerwehrfahrzeuge & Rettungswagen“ | gleicher Bestand wie truckscout24, Dubletten werden zusammengeführt |
| autoline | Feuerwehrautos in Deutschland | |
| mobile.de | Feuerwehr-LKW (Mercedes-Benz, MAN) | sperrt Bots häufig → **E-Mail-Suchauftrag** |
| Kleinanzeigen | „Feuerwehr“ in Nutzfahrzeuge, „LF 10“, „HLF 10“, „MLF“, „Löschfahrzeug“ | sperrt Bots häufig → **E-Mail-Suchauftrag** |
| eBay | „Feuerwehr Löschfahrzeug“, „Feuerwehr LF 10“ | |
| Zoll-Auktion | Startseite (eigene Such-URL ergänzen) | Kommunen versteigern hier |
| Händler | Feuerwehrtechnik-Berlin, MERKEL Feuerwehrfahrzeuge | eigene Händler einfach ergänzen |
| E-Mail-Suchaufträge | Benachrichtigungs-Mails der Portale per IMAP | regelkonform, zuverlässig |

Jede Quelle bekommt im Bericht eine Statuszeile: Wie viele Seiten wurden gelesen, wie viele Inserate gefunden, gab es Probleme wie Sperre, robots.txt oder Netzwerk?

## Wie bewertet wird

1. **Aussortieren:** Modelle/Spielzeug (Wiking, 1:87 …), Teile/Gesuche, andere Fahrzeugtypen (RTW, ELW, DLK, GW …), Baujahr vor 2016, Preis über Budget + Toleranz oder unter 10.000 € sowie Standort im Ausland.
2. **Netto → brutto:** Steht „netto“ oder „zzgl. MwSt.“ beim Preis, wird mit 19 % hochgerechnet. Grund: Kommunen können in der Regel keine Vorsteuer abziehen. Mit `preisbasis: netto` in der Konfiguration lässt sich das abschalten.
3. **Score 0–100:**
   - Fahrzeugtyp: HLF 10 75, LF 10 70, HLF 20 68, LF 20 65, MLF 55, TSF-W 35 … (in `config.yaml` änderbar)
   - Ausstattung bis +30: Wasser ≥ 1.200 l, feste Pumpe (FPN), mit Beladung, Gruppenkabine, Atemschutz, Rettungssatz, Lichtmast, Stromerzeuger, Allrad, DIN-Norm …
   - Baujahr bis +5
   - Abzug für „ohne Beladung“ und „defekt/undicht/Motorschaden“
4. **Kategorien:** *Treffer*, *Knapp über Budget* (bis +10 %, Verhandlungsspielraum?) und *Prüfen* (Baujahr oder Preis steht nicht im Inserat). Bei fehlenden Angaben lädt der Bot zuerst die Detailseite nach.

## E-Mail-Suchaufträge einrichten (empfohlen für mobile.de und Kleinanzeigen)

mobile.de und Kleinanzeigen blockieren automatisierte Abrufe meist. Regelkonform und zuverlässig sind ihre eigenen Suchaufträge:

1. **mobile.de:** Suche öffnen (Link steht im Bericht unter „Manuelle Suche“). Erstzulassung ab 2016 und Preis bis 150.000 € setzen, dann „Suche speichern“ und E-Mail-Benachrichtigung aktivieren.
2. **Kleinanzeigen:** Suche „Feuerwehr“ in „Nutzfahrzeuge & Anhänger“, dann „Suche speichern“ mit E-Mail-Benachrichtigung. Dasselbe für „LF 10“, „HLF 10“ und „MLF“.
3. Optional dasselbe bei truckscout24, autoline und eBay.
4. In `config.yaml` unter `email_konto` das Team-Postfach eintragen (SMTP/IMAP-Server, Benutzer) und unter `email_suchauftraege` `aktiv: true` setzen. Das Passwort als Umgebungsvariable setzen:
   - Windows: `setx LF10_MAIL_PASSWORT "geheim"` (danach neue Konsole öffnen)
   - Linux/macOS: `export LF10_MAIL_PASSWORT=geheim`

Der Bot liest die Mails nur. Er markiert sie nicht als gelesen und löscht nichts. Er wertet die Inserate darin genauso aus wie die direkt abgerufenen. Tipp: Die Portal-Mails per Mailregel in einen eigenen Ordner sortieren und diesen als `ordner` eintragen.

## Benachrichtigung über neue Treffer

In `config.yaml` unter `benachrichtigung`:

- **E-Mail:** Team-Postfach unter `email_konto` eintragen, unter `benachrichtigung.email` Empfänger eintragen und `aktiv: true` setzen. Passwort als Umgebungsvariable `LF10_MAIL_PASSWORT`. Im Portal stellt jede Person unter „Profil“ selbst ein, ob sie benachrichtigt werden will.
- **Telegram:** Bot bei @BotFather anlegen, Token als `LF10_TELEGRAM_TOKEN` setzen, `chat_id` eintragen und `aktiv: true` setzen.
- **WhatsApp:** `whatsapp.anbieter` auf `callmebot` oder `cloud_api` stellen. Details und Vor- und Nachteile stehen in [PORTAL.md](PORTAL.md#4-whatsapp).

Gemeldet werden nur **neue** Inserate und **Preissenkungen** mit Mindest-Score (Standard 50) aus den Kategorien Treffer und Knapp über Budget. Jedes Inserat wird nur einmal gemeldet.

## Täglich automatisch laufen lassen

**Windows (Aufgabenplanung), täglich 7:40 Uhr:**

```bat
schtasks /Create /SC DAILY /ST 07:40 /TN "LF10-Suchbot" /TR "cmd /c cd /d C:\Pfad\zu\lf10-suchbot && python suchbot.py >> ausgabe\log.txt 2>&1"
```

**Linux/macOS (crontab -e):**

```cron
40 7 * * * cd /pfad/zu/lf10-suchbot && python3 suchbot.py >> ausgabe/log.txt 2>&1
```

**GitHub Actions (optional):** Der Workflow `.github/workflows/lf10-suchbot.yml` lässt sich unter *Actions → LF10-Suchbot → Run workflow* starten. Den Bericht gibt es als Download-Artefakt. Für den täglichen Lauf die `schedule`-Zeilen im Workflow einkommentieren. Passwörter und Tokens als *Repository Secrets* anlegen. Achtung: Viele Portale sperren Rechenzentrums-IPs, deshalb läuft der Bot am zuverlässigsten auf dem eigenen PC.

## Suche anpassen

Alles steht in **`config.yaml`** (mit Kommentaren):

- `suchprofil`: Alter, Budget, Toleranz, Mindest-Score, nur Deutschland
- `typen`: Gewichtung der Fahrzeugtypen. `0` schließt einen Typ aus, z. B. `"TSF-W": 0`.
- `quellen`: eigene Such-URLs ergänzen. Am einfachsten die Suche im Browser zusammenklicken und die Adresse kopieren. `detail_muster` ist ein Regex für die Links auf Inserats-Detailseiten. Ohne `detail_muster` nimmt der Bot alle Links, deren Text nach Feuerwehr/LF/HLF/MLF klingt. Das passt für beliebige Händlerseiten.
- `modus: browser` lädt eine Quelle mit echtem Browser, für Seiten, die Inserate erst per JavaScript nachladen. Voraussetzung: `pip install playwright` und `playwright install chromium`.

Weitere Optionen: `python suchbot.py --help`. Zum Beispiel sucht `--quellen truckscout24,autoline` nur in ausgewählten Quellen, `--ohne-details` lädt keine Detailseiten nach und `--debug-html` speichert die geladenen Seiten.

## Fehlerbehebung

| Status im Bericht | Bedeutung / Lösung |
|---|---|
| `blockiert …` | Das Portal sperrt automatisierte Abrufe. → E-Mail-Suchauftrag nutzen. Der Bot versucht nicht, Captchas oder Sperren zu umgehen. |
| `robots.txt des Portals untersagt diesen Abruf` | Das Portal wünscht keine automatischen Abrufe dieser Seite. → E-Mail-Suchauftrag nutzen. |
| `Seite geladen, aber keine Inserate erkannt` | Das Portal hat sein Layout bzw. seine Link-Struktur geändert. → `python suchbot.py --debug-html --quellen NAME` ausführen, `ausgabe/debug/` ansehen und `detail_muster` bzw. URL anpassen. |
| `Portal nicht erreichbar` | Netzwerkproblem oder Seite down. Beim nächsten Lauf erneut. |
| `HTTP 404` | Such-URL hat sich geändert. → neue URL im Browser ermitteln und eintragen. |

## Wichtige Hinweise

- **Ungetestet gegen die echten Portale:** Die Portal-Adressen stammen aus einer Recherche im November 2026. Der Bot wurde in einer Umgebung ohne Zugriff auf die Portale entwickelt und nur offline mit Beispielseiten getestet. Er ist bewusst portal-unabhängig gebaut: Er nutzt strukturierte Daten, Link-Muster und Textmuster statt fester Seitenlayouts. Trotzdem kann beim ersten echten Lauf eine Quelle Anpassungen brauchen. Der Quellen-Status im Bericht zeigt das direkt an.
- **Fair und regelkonform:** Der Bot beachtet robots.txt (`robots_beachten: true`), fragt jedes Portal nur nacheinander mit 4–8 Sekunden Pause ab und umgeht keine Sperren. Er ist für die eigene, gelegentliche Suche gedacht (z. B. einmal täglich). Die Nutzungsbedingungen der Portale gelten weiterhin. Wer `robots_beachten` abschaltet, tut das in eigener Verantwortung.
- **Angaben ohne Gewähr:** Alle Werte werden automatisch aus Inseraten gelesen. Vor einer Anfrage immer das Original-Inserat prüfen, etwa Baujahr vs. Erstzulassung, netto/brutto und Umfang der Beladung.

## Tests

```bash
python -m unittest discover -s tests -v
```

Die Tests laufen offline. Sie prüfen Preis-, Baujahr- und Ortserkennung, die Typerkennung und Bewertung, robots.txt- und Sperr-Erkennung (mit lokalem Testserver), die Auswertung von Suchauftrags-Mails sowie einen kompletten Lauf über die Beispielseiten, inklusive Erkennung von Preissenkungen.
