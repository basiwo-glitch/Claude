# LIFE//OS – eigene App

Persönliche Kommandozentrale (Schule, Training, Kalender, Finanzen, Projekte, Gewohnheiten, Ziele) als
Homescreen-App für iPhone und iPad. Läuft auf dem eigenen Server, nur Python-Standardbibliothek.

## Installieren / aktualisieren
```
cd /opt/ai-trader && git pull --ff-only && sudo bash lifeos/install.sh
```
Fragt beim ersten Mal nach einem Passwort und zeigt am Ende App-Adresse und ntfy-Thema.
Danach reicht für Updates `bash deploy/update_native.sh` (startet LIFE//OS mit neu).

## Was der Server macht
* **App & Login** – `static/index.html` hinter Passwort (Cookie 1 Jahr), PWA mit Icon und Offline-Hülle.
* **Sync** – `/api/state` (pro Bereich, letzte Änderung gewinnt), Daten in `/var/lib/lifeos/data.json`,
  tägliche Sicherung in `/var/lib/lifeos/backup/` (30 Tage).
* **Live-Daten** – `/api/live/trader|quoten` über den lokalen Connector des AI Traders.
* **Erinnerungen (ntfy)** – vor Terminen (Standard 30 Min., pro Termin einstellbar), Aufgaben mit Uhrzeit,
  Morgen-Briefing (7 Uhr) und Vorschau auf morgen (20 Uhr); einstellbar in der App unter System.
* **Kalender-Abo** – `/cal/<CAL_TOKEN>.ics` mit Terminen, Prüfungen, Aufgaben und Meilensteinen.
* **Claude** – `/api/internal/overview` (nur mit INTERNAL_TOKEN, nur lokal genutzt) für das Connector-Werkzeug
  `lifeos_overview`, damit Claude im Chat deine echten Daten kennt.

Konfiguration: `/etc/lifeos.env` (PORT, LIFEOS_PASSWORD, NTFY_TOPIC, CAL_TOKEN, INTERNAL_TOKEN, TRADER_MCP_URL, SITE_URL).
Die Oberfläche wird im LIFE//OS-Projekt gebaut und als eine Datei nach `static/index.html` kopiert.
