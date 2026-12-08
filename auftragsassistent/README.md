# Auftragsassistent

Ein KI-Anfrage-Assistent für Handwerksbetriebe, dazu die Verkaufs-Website.
Das Projekt ist vom AI Trader im selben Repo getrennt und hat eigene Abhängigkeiten.

**Was es tut:** Ein Betrieb bindet ein Anfrageformular auf seiner Website ein. Jede Anfrage wird
automatisch eingeordnet (Gewerk, Dringlichkeit, Einzugsgebiet). Der Assistent listet fehlende Infos
und schreibt einen Antwortentwurf mit den Preisspannen des Betriebs. Bei Notfällen bekommt der Betrieb
sofort eine Push-Nachricht.

## Starten

```bash
pip install -r auftragsassistent/requirements.txt
uvicorn auftragsassistent.app:app --reload
# http://localhost:8000  (Website)   http://localhost:8000/demo  (Live-Demo)
```

Ohne KI-Zugang läuft eine regelbasierte Auswertung, die nichts kostet. Für Claude:

```bash
ant auth login        # oder: export ANTHROPIC_API_KEY=...
export KI_AKTIV=1     # nur nötig, wenn du ant auth login statt eines API-Keys nutzt
```

| Variable | Zweck |
|---|---|
| `CLAUDE_MODEL` | Modell, Standard `claude-opus-5-5`. `claude-haiku-5-5` ist deutlich günstiger und reicht für diese Aufgabe oft aus. Vorher an echten Anfragen testen. |
| `ADMIN_TOKEN` | Schützt `GET /api/anfragen/{betrieb}?token=...` (Liste aller Anfragen) |
| `NTFY_TOPIC` | Push-Nachrichten über ntfy.sh für neue Interessenten und Anfragen |
| `LIMIT_PRO_STUNDE` | Anfragen pro IP und Stunde (Standard 20), begrenzt die KI-Kosten |
| `DB_PFAD` | SQLite-Datei (Standard `auftragsassistent/daten.sqlite3`) |

Tests: `python -m pytest auftragsassistent/tests -q`

## Neuen Kunden einrichten (etwa 1–2 Stunden)

1. `betriebe/demo.json` nach `betriebe/<kundenname>.json` kopieren. Leistungen, Stichworte,
   Preisspannen, Rückfragen, PLZ-Gebiet, Telefonnummer und Ton anpassen.
2. Auf der Website des Kunden einbinden:
   ```html
   <iframe src="https://DEINE-DOMAIN/formular/<kundenname>" style="width:100%;height:640px;border:0"></iframe>
   ```
3. ntfy-App auf dem Handy des Kunden installieren und das Topic abonnieren.
4. Mit 5 echten Beispielanfragen des Kunden testen.

## Geschäftsplan in Kürze

**Angebot:** Start 990 € Einrichtung + 149 €/Monat, Plus 1.490 € + 299 €/Monat (siehe Website).

**Rechnung zu 100.000 € im ersten Jahr (Ziel, keine Garantie):**
etwa 2 neue Kunden pro Monat, also 25 im Jahr. 25 × ~1.200 € Einrichtung = 30.000 €.
Monatsbeiträge im Schnitt bei 12 Kunden × ~250 € × 12 = 36.000 €. Zusammen also etwa 66.000 €.
Für 100.000 € braucht es zusätzlich Plus-/Individuell-Pakete oder schnelleres Wachstum.
Realistisch ist im ersten Jahr eher ein Bruchteil davon. Wichtig ist der wiederkehrende Umsatz,
der im zweiten Jahr weiterläuft.

**Laufende Kosten:** Hosting 5–20 €/Monat, KI pro Anfrage meist unter 1 Cent bis wenige Cent
(abhängig vom Modell), Domain ~15 €/Jahr.

**Erste Kunden gewinnen (30 Tage):**
1. Woche 1: 50 Handwerksbetriebe in deiner Region mit Website-Kontaktformular raussuchen (Google Maps).
2. Woche 1–2: Anrufen oder vorbeigehen und die Live-Demo zeigen. Kalte Werbe-E-Mails an Firmen sind
   in Deutschland ohne Einwilligung problematisch (§ 7 UWG), Anrufe bei Firmen nur bei mutmaßlichem Interesse.
3. Die ersten 3 Kunden günstiger einrichten, dafür Erfahrungsbericht und Empfehlung.
4. Nach jedem Kunden: Was hast du wiederholt von Hand gemacht? Das wird automatisiert.

## Livegang auf einem Server

```bash
curl -fsSL https://raw.githubusercontent.com/basiwo-glitch/Claude/main/auftragsassistent/deploy/install.sh -o install.sh
sudo DOMAIN=deine-domain.de bash install.sh
```

Das Skript läuft auch neben dem AI Trader. Es hängt nur einen Block an das Caddyfile an und nutzt Port 8091.
Danach in `/opt/auftragsassistent/.env` die Impressumsangaben und optional den API-Key eintragen und
`sudo systemctl restart auftragsassistent` ausführen. Impressum und Datenschutz werden aus der `.env` befüllt,
deshalb liegen keine persönlichen Daten im Repo. Ein erneuter Aufruf des Skripts aktualisiert die Installation.
Kunden-Konfigurationen liegen in `/opt/auftragsassistent/betriebe/`.

## Vor dem Livegang

- Gewerbe anmelden. Kleinunternehmerregelung prüfen (seit 2025: max. 25.000 € Vorjahr / 100.000 € laufendes Jahr).
- Impressumsangaben in der `.env` eintragen. Die Datenschutzerklärung ist ein Grundgerüst: am besten mit
  einem Generator oder anwaltlich prüfen lassen.
- Mit jedem Kunden einen Auftragsverarbeitungsvertrag (AVV) schließen, da du Daten seiner Kunden verarbeitest.
- AV-Vertrag mit dem Hoster abschließen (bei Hetzner im Kundenkonto per Klick).
