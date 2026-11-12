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

## 1. Starten – kostenlos auf einem eigenen PC

Das Portal braucht keinen gemieteten Server. Ein Windows-PC, der eingeschaltet bleibt, reicht, zum Beispiel im Feuerwehrhaus, im Büro oder zu Hause. Kosten entstehen nur für den Strom.

**Einmalig einrichten (ca. 15 Minuten):**

1. [Python](https://www.python.org/downloads/) (3.10 oder neuer) von python.org installieren und dabei **„Add python.exe to PATH“** anhaken. Die Version aus dem Microsoft Store bitte nicht verwenden.
2. Den Programmordner an einen kurzen Pfad legen, z. B. `C:\LF10\lf10-suchbot`. Dazu auf GitHub „Code → Download ZIP“ wählen und entpacken.
3. **`windows\autostart_einrichten.bat`** per Rechtsklick → **„Als Administrator ausführen“**. Das Skript
   - installiert die nötigen Pakete,
   - startet das Portal automatisch im Hintergrund, wahlweise bei der Windows-Anmeldung oder beim Hochfahren,
   - gibt Port 8080 in der Firewall **nur** für das eigene Netz und für Tailscale frei,
   - schaltet auf Wunsch Standby und Ruhezustand ab,
   - öffnet zum Schluss den **Einrichtungs-Link**.
4. Den Einrichtungs-Link im Browser öffnen und den ersten Administrator anlegen, also dich selbst. Weitere Personen kommen später unter **Team** dazu.

Danach läuft das Portal unter `http://localhost:8080` und im eigenen Netz unter `http://<PC-Name>:8080`.

| Datei im Ordner `windows` | wofür |
|---|---|
| `autostart_einrichten.bat` | einmalig einrichten (als Administrator) |
| `portal_neustart.bat` | nach Änderungen an `config.yaml` neu starten |
| `autostart_entfernen.bat` | Autostart und Firewall-Freigabe wieder entfernen |

Das Protokoll steht in `ausgabe\portal.log`. Zum Ausprobieren ohne Autostart genügt `start_portal.bat` (Fenster offen lassen).

Die Skripte sind nicht auf einem echten Windows-PC getestet. Falls etwas hakt, die Meldung im Fenster bzw. `ausgabe\portal.log` schicken.

## 2. Von unterwegs zugreifen – kostenlos per VPN

Das Portal bleibt dabei **unsichtbar fürs Internet**. Nur Geräte im eigenen VPN kommen dran.

### Empfohlen: Tailscale (kostenloser Tarif)

Der kostenlose Personal-Tarif reicht: laut Tailscale bis zu 6 Personen und unbegrenzt viele eigene Geräte. Er ist für nicht-kommerzielle Nutzung gedacht.

1. Auf [tailscale.com](https://tailscale.com/) ein kostenloses Konto anlegen, z. B. mit einem Google-, Microsoft- oder Apple-Konto.
2. **Tailscale auf dem Portal-PC** installieren und anmelden. Im Tailscale-Menü (Taskleiste) **„Run unattended“** einschalten, damit die Verbindung auch ohne angemeldeten Windows-Benutzer steht.
3. **Tailscale-App aufs Handy** (App Store / Google Play), mit demselben Konto anmelden und die Verbindung einschalten.
4. Im Handy-Browser `http://<PC-Name>:8080` öffnen. Den PC-Namen zeigt die Tailscale-App.

**HTTPS-Adresse (optional, empfehlenswert):** Auf dem Portal-PC einmalig eine Eingabeaufforderung als Administrator öffnen und

```
tailscale serve --bg 8080
```

ausführen. Danach ist das Portal unter `https://<pc-name>.<dein-tailnet>.ts.net` erreichbar, verschlüsselt und weiterhin nur im VPN. Diese Adresse in `config.yaml` als `portal.basis_url` eintragen, damit Links in E-Mails und WhatsApp-Nachrichten direkt ins Portal führen. Danach `windows\portal_neustart.bat` ausführen.

**Weitere Teammitglieder:** Im Tailscale-Adminbereich bis zu 6 Personen einladen. Oder unter „Machines“ nur den Portal-PC mit ihnen **teilen** („Share“): Dann sehen sie ausschließlich den Portal-PC und nicht deine anderen Geräte. Jede Person braucht ein eigenes kostenloses Tailscale-Konto.

### Alternative ohne Zusatzdienst: VPN der FRITZ!Box

Steht am Standort eine FRITZ!Box mit aktuellem FRITZ!OS, kann sie selbst kostenlos ein WireGuard-VPN bereitstellen:

1. In der FRITZ!Box unter „Internet → MyFRITZ!-Konto“ ein kostenloses MyFRITZ!-Konto einrichten.
2. Unter „Internet → Freigaben → VPN (WireGuard)“ ein Gerät hinzufügen und den QR-Code mit der WireGuard-App auf dem Handy scannen.
3. Mit eingeschaltetem VPN `http://<IP-Adresse des PCs>:8080` öffnen.

Voraussetzung ist eine öffentliche IPv4- oder IPv6-Adresse. Bei manchen Anschlüssen (z. B. DS-Lite) klappt das nicht ohne Weiteres. Ältere Kabel-Modelle wie die FRITZ!Box 6490/6590 Cable können kein WireGuard. Menüpfade können je nach FRITZ!OS-Version abweichen.

### Später: Link fürs ganze Team ohne VPN-App

Wenn alle das Portal ohne App erreichen sollen, sind ebenfalls kostenlos möglich: **Cloudflare Tunnel** (braucht eine eigene Domain, deren DNS bei Cloudflare liegt; Zugangsschutz für bis zu 50 Personen im Gratis-Tarif) oder **Tailscale Funnel** (öffentliche `ts.net`-Adresse). Dann ist das Portal aber **öffentlich im Internet** erreichbar, geschützt nur durch die Anmeldung. Deshalb erst mit VPN starten.

### Nur falls doch gewünscht: gemieteter Server (kostenpflichtig)

Für einen Mietserver (ca. 4–6 €/Monat) liegen `Dockerfile`, `docker-compose.yml` und `deploy/Caddyfile` bei:

1. `.env.example` nach `.env` kopieren und ausfüllen.
2. In `config.yaml` `portal.basis_url` und `portal.hinter_proxy: true` setzen.
3. `docker compose up -d --build` ausführen.

Viele Fahrzeugportale sperren Server-Adressen, deshalb ist der eigene PC meist die bessere Wahl.

**Datensicherung:** Alles Wichtige liegt im Ordner `ausgabe/`. Darin sind `suchbot.db` (Fahrzeuge, Kommentare, Anfragen, Benutzer) und `anhaenge/` (E-Mail-Anhänge). Den Ordner regelmäßig sichern, z. B. auf einen USB-Stick oder ein NAS.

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
- Von unterwegs nur über VPN (Tailscale oder FRITZ!Box) zugreifen. Die Firewall-Regel aus `autostart_einrichten.bat` lässt nur das eigene Netz und Tailscale durch.
- Im Portal liegen personenbezogene Daten: Namen, E-Mail-Adressen und Handynummern des Teams sowie Kontaktdaten und E-Mails von Verkäufern. Deshalb auf eigenem Rechner oder Server betreiben, Zugänge ausgeschiedener Personen unter „Team“ deaktivieren und Datensicherungen schützen. Bei einem Mietserver auf einen Anbieter mit Auftragsverarbeitungsvertrag (AVV) achten.
- `ausgabe/portal_secret.key` (bzw. `LF10_PORTAL_SECRET`) nicht weitergeben. Damit werden die Anmelde-Sitzungen signiert.

## 6. Häufige Fragen

- **Passwort vergessen?** Ein Administrator setzt es unter „Team“ neu. Notfalls auf dem Server: `python portal.py benutzer NAME` (fragt nach einem neuen Passwort).
- **Änderungen an config.yaml** greifen für Suchläufe sofort. Für Portal-Einstellungen wie Titel, Adresse oder Vorlagen das Portal neu starten.
- **Suchbot ohne Portal** funktioniert weiter wie bisher: `python suchbot.py` bzw. `start_suchbot.bat`. Beide nutzen dieselbe Datenbank.
