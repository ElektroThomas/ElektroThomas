# LF10-Suchportal – Anleitung fürs Team

Das Portal ist die gemeinsame Web-Oberfläche für den Suchbot. Mehrere Personen melden sich mit eigenem Zugang an und arbeiten zusammen an den gefundenen Fahrzeugen. Es läuft im Browser, auf dem PC genauso wie auf dem Handy.

## Was das Portal kann

| Bereich | Funktion |
|---|---|
| **Fahrzeuge** | Alle Treffer des Bots mit Score, Baujahr, Preis und Standort. Markiert sind neue Inserate, Preissenkungen und Inserate, die beim letzten Lauf nicht mehr gefunden wurden. Filtern nach Kategorie, Status, Zuständigkeit oder Freitext. |
| **Zusammenarbeit** | Status je Fahrzeug (Neu → Interessant → Angefragt → Antwort erhalten → Besichtigung → Verhandlung → Gekauft/Abgelehnt), eine zuständige Person, Kommentare und ein Verlauf („wer hat wann was gemacht“). |
| **E-Mail-Anfragen** | Anfrage an den Verkäufer direkt aus dem Portal, über das gemeinsame Team-Postfach und mit fertiger Vorlage. **Antworten werden automatisch dem Fahrzeug zugeordnet**, Anhänge wie Fotos oder Beladeliste inklusive. |
| **Händler** | Händlerliste pflegen und eine **Suchanfrage an alle ausgewählten Händler** senden („Haben Sie ein LF 10 ab 2016 bis 150.000 €?“). Jeder Händler bekommt eine eigene E-Mail. |
| **WhatsApp** | „Per WhatsApp teilen“ bei jedem Fahrzeug und „Stand per WhatsApp teilen“ für die Übersicht: Der Text ist fertig, man wählt nur noch die Team-Gruppe. Optional automatische WhatsApp-Nachrichten bei neuen Treffern. |
| **Benachrichtigung** | Jede Person wählt unter „Profil“, ob sie über neue Treffer per E-Mail und/oder WhatsApp informiert wird. |
| **Fahrzeug erfassen** | Tipps, die der Bot nicht findet (Anruf, Messe, Nachbarwehr), von Hand eintragen. Das Portal berechnet Typ und Score selbst. |
| **Suchläufe** | Automatisch zu festen Uhrzeiten (Standard 7:40 und 17:40 Uhr) oder per Knopf „Jetzt suchen“, mit Quellen-Status und Protokoll. |
| **Team** | Administratoren legen Zugänge an. Es gibt zwei Rollen: Administrator und Mitglied. |

## 1. Starten (PC im Feuerwehrhaus oder Büro)

**Windows:** [Python](https://www.python.org/downloads/) (3.10 oder neuer) installieren, dabei „Add python.exe to PATH“ anhaken. Dann **`start_portal.bat`** doppelklicken.

**Linux/macOS:**

```bash
cd lf10-suchbot
python3 -m pip install -r requirements.txt
python3 portal.py
```

Beim ersten Start steht in der Konsole ein **Einrichtungs-Link**, er liegt auch in `ausgabe/ersteinrichtung.txt`, zum Beispiel:

```
ERSTEINRICHTUNG: Noch kein Benutzer vorhanden. Administrator anlegen unter:
  http://localhost:8080/einrichtung?token=…
```

Diesen Link öffnen und den ersten Administrator anlegen. Danach unter **Team** die weiteren Personen anlegen und die Zugangsdaten persönlich weitergeben, nicht in die WhatsApp-Gruppe posten.

Im eigenen Netzwerk erreicht das Team das Portal unter `http://<PC-Name oder IP>:8080`. Beim ersten Start fragt Windows eventuell nach einer Firewall-Freigabe, diese für „Private Netzwerke“ erlauben.

Damit das Portal dauerhaft läuft, `start_portal.bat` in den Autostart legen oder per Aufgabenplanung „Beim Start“ ausführen. Der PC muss dafür eingeschaltet bleiben.

## 2. Von unterwegs erreichbar machen (Handy)

| Variante | Aufwand | Hinweis |
|---|---|---|
| **A. Tailscale** (privates VPN, kostenlos für kleine Teams) | gering | Portal läuft auf dem PC im Feuerwehrhaus, jede Person installiert die Tailscale-App. Nichts ist öffentlich im Internet. Die Suche läuft über den normalen Internetanschluss, das wird von Portalen seltener blockiert. |
| **B. Eigener kleiner Server** (Mietserver, ca. 4–6 €/Monat) mit Docker | mittel | Läuft rund um die Uhr, HTTPS automatisch. Achtung: Viele Fahrzeugportale blockieren Rechenzentrums-IPs, dann hauptsächlich mit E-Mail-Suchaufträgen arbeiten. |
| Router-Portfreigabe | – | **nicht empfohlen** (ohne HTTPS gehen Passwörter unverschlüsselt durchs Netz) |

**Variante B mit Docker:**

1. Server mit Docker anlegen und eine Subdomain auf den Server zeigen lassen (z. B. `lf10.meine-feuerwehr.de`).
2. Ordner `lf10-suchbot` auf den Server kopieren.
3. `.env.example` nach `.env` kopieren und `PORTAL_DOMAIN`, `LF10_MAIL_PASSWORT` sowie `LF10_PORTAL_SECRET` (eine lange Zufallszeichenkette) eintragen.
4. In `config.yaml` setzen: `portal.basis_url: https://lf10.meine-feuerwehr.de` und `portal.hinter_proxy: true`.
5. `docker compose up -d --build` ausführen. Den Einrichtungs-Link zeigt `docker compose logs portal`.

**Datensicherung:** Alles Wichtige liegt im Ordner `ausgabe/`. Darin sind `suchbot.db` (Fahrzeuge, Kommentare, Anfragen, Benutzer) und `anhaenge/` (E-Mail-Anhänge). Den Ordner regelmäßig sichern.

## 3. Team-Postfach für Anfragen einrichten

Am besten ein eigenes Postfach anlegen, z. B. `fahrzeug@feuerwehr-musterstadt.de`. Dann in `config.yaml` eintragen:

```yaml
email_konto:
  smtp_server: smtp.ihr-anbieter.de
  smtp_port: 587
  imap_server: imap.ihr-anbieter.de
  imap_port: 993
  benutzer: fahrzeug@feuerwehr-musterstadt.de
  passwort_env: LF10_MAIL_PASSWORT
  absender: fahrzeug@feuerwehr-musterstadt.de
  absender_name: "Freiwillige Feuerwehr Musterstadt – Fahrzeugbeschaffung"
portal:
  organisation: "die Freiwillige Feuerwehr Musterstadt"
  anfragen:
    signatur: |
      Freiwillige Feuerwehr Musterstadt
      Musterstraße 1, 12345 Musterstadt
```

Das Passwort gehört **nicht** in die Datei, sondern in eine Umgebungsvariable. Unter Windows: `setx LF10_MAIL_PASSWORT "geheim"`, danach das Portal neu starten. Bei Docker steht es in `.env`.

**So laufen Anfragen ab:**

1. Beim Fahrzeug **„✉ Anfrage per E-Mail“** wählen. Der Text ist vorausgefüllt (Verfügbarkeit, Endpreis inkl. MwSt., Beladeliste, Prüfnachweise, Besichtigung) und lässt sich anpassen.
2. Das Portal sendet über das Team-Postfach. Der Betreff bekommt eine Kennung wie `[LF10-A12]`, und die Absenderin oder der Absender erhält eine Kopie.
3. Der Verkäufer antwortet auf das Team-Postfach. Das Portal holt Antworten alle 15 Minuten ab, sofort per „Postfach jetzt prüfen“. Die Antwort erscheint beim Fahrzeug, Anhänge zum Herunterladen, und der Status springt auf „Antwort erhalten“.
4. **Inserate ohne E-Mail-Adresse** (mobile.de, Kleinanzeigen und truckscout24 verbergen sie meist): „Text kopieren“, Original-Inserat öffnen und den Text ins Kontaktformular des Portals einfügen. Antworten kommen dann über das Portal-Postfach bzw. die App, also bitte als Kommentar festhalten. Die Kontaktformulare der Portale lassen sich nicht automatisch ausfüllen, weil Captchas und Login das verhindern und die Nutzungsbedingungen es untersagen.
5. **Händler-Suchanfrage:** Unter „Händler“ Fachhändler und Aufbauer mit E-Mail anlegen und dann „Suchanfrage an Händler senden“ wählen.

Bitte nur gezielte Kaufanfragen senden, keine Massen-Mails. Die Händlerliste ist bewusst eine handgepflegte Auswahl.

## 4. WhatsApp

**Ohne Einrichtung, empfohlen:** Bei jedem Fahrzeug gibt es **„Per WhatsApp teilen“** und in der Übersicht **„Stand per WhatsApp teilen“**. WhatsApp öffnet sich mit fertigem Text samt Link ins Portal. Man wählt die Team-Gruppe und sendet. Das funktioniert am Handy und mit WhatsApp Web/Desktop.

**Automatische Nachrichten bei neuen Treffern** (in `config.yaml` unter `whatsapp.anbieter`):

| Anbieter | Einrichtung | Hinweise |
|---|---|---|
| `callmebot` | Jede Person schickt dem CallMeBot-Dienst einmalig eine WhatsApp, bekommt einen API-Key zurück und trägt ihn mit Handynummer im Portal unter **Profil** ein. „per WhatsApp“ anhaken. | Kostenlos und schnell eingerichtet. Externer Dienst, laut Anbieter nur für private Nutzung, und die Treffer-Infos laufen über dessen Server. |
| `cloud_api` | Offizielle WhatsApp Business Cloud API von Meta: Meta-Business-Konto, eigene Telefonnummer für das Portal, Nachrichtenvorlage `lf10_treffer` mit einem Textparameter (z. B. „🚒 LF10-Suchportal: {{1}}“) anlegen und freigeben lassen. `phone_number_id` in config.yaml eintragen, Token als `LF10_WHATSAPP_TOKEN`. | Offiziell und zuverlässig, aber mit spürbarem Einrichtungsaufwand und Kosten pro Nachricht nach Meta-Preisliste. Mit `gruppe_id` geht die Nachricht in eine Gruppe, die über die Groups API angelegt wurde. Die muss Meta freischalten, und das Portal hat sie bisher nicht gegen den echten Dienst getestet. |

**In eine bestehende, normale WhatsApp-Gruppe automatisch posten** geht mit offiziellen Mitteln nicht. Inoffizielle Werkzeuge, die WhatsApp Web fernsteuern, verstoßen gegen die WhatsApp-Bedingungen und können zur Sperrung der Nummer führen. Sie sind deshalb bewusst nicht eingebaut. Der Teilen-Knopf ist der verlässliche Weg in die Gruppe.

Telegram als Alternative für automatische Gruppen-Nachrichten: siehe `benachrichtigung.telegram` in config.yaml.

## 5. Sicherheit und Datenschutz

- Jede Person hat einen eigenen Zugang. Passwörter haben mindestens 8 Zeichen und werden nur verschlüsselt (gehasht) gespeichert. Nach 5 Fehlversuchen ist der Zugang für 5 Minuten gesperrt.
- Von außen nur über HTTPS (Variante B) oder VPN (Variante A) zugreifen.
- Im Portal liegen personenbezogene Daten: Namen, E-Mail-Adressen und Handynummern des Teams sowie Kontaktdaten und E-Mails von Verkäufern. Deshalb auf eigenem Rechner oder Server betreiben, Zugänge ausgeschiedener Personen unter „Team“ deaktivieren und Datensicherungen schützen. Bei einem Mietserver auf einen Anbieter mit Auftragsverarbeitungsvertrag (AVV) achten.
- `ausgabe/portal_secret.key` (bzw. `LF10_PORTAL_SECRET`) nicht weitergeben. Damit werden die Anmelde-Sitzungen signiert.

## 6. Häufige Fragen

- **Passwort vergessen?** Ein Administrator setzt es unter „Team“ neu. Notfalls auf dem Server: `python portal.py benutzer NAME` (fragt nach einem neuen Passwort).
- **Änderungen an config.yaml** greifen für Suchläufe sofort. Für Portal-Einstellungen wie Titel, Adresse oder Vorlagen das Portal neu starten.
- **Suchbot ohne Portal** funktioniert weiter wie bisher: `python suchbot.py` bzw. `start_suchbot.bat`. Beide nutzen dieselbe Datenbank.
