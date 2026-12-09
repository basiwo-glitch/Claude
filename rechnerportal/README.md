# Rechner-Portal für Handwerker

Eine statische Website mit über 30 kostenlosen Rechnern (Stundensatz je Gewerk, Angebot, Anfahrt,
Skonto, Verzugszinsen, Farbe, Fliesen, Tapete, Laminat, Estrich, Beton, Pflaster). Ziel: Besucher
über Google-Suchen holen, die Handwerker sowieso eintippen, und sie automatisch zu Einnahmen führen.

**Wie Geld reinkommt (ohne laufende Arbeit pro Verkauf):**

1. **Büro-Kit Handwerk (39 €)**: auf jeder Rechnerseite ein Kasten mit Kauf-Link. Digistore24
   kassiert, stellt die Rechnung und liefert den Download aus.
2. **Partnerlinks** (als „Anzeige“ markiert), z. B. Rechnungs- und Buchhaltungssoftware. Provision pro
   vermitteltem Kunden, Konditionen im jeweiligen Partnerprogramm prüfen.
3. **Auftragsassistent**: Hinweis auf Kalkulations- und Gewerkseiten. Holt Handwerksbetriebe als
   Interessenten für das größere Produkt (990 € + Monatsgebühr).

Keine Cookies, kein Tracking, keine externen Skripte, deshalb auch kein Cookie-Banner nötig.

## Ehrliche Erwartung

Neue Websites brauchen bei Google meist 3 bis 9 Monate, bis nennenswert Besucher kommen. Als grobe
Rechnung: 10.000 Besucher im Monat × 1 % Klick auf das Büro-Kit × 3 % Kaufquote ≈ 3 Verkäufe, also
rund 100 € im Monat, plus Partnerprovisionen. Das Portal allein bringt also keine 100.000 € im Jahr.
Es ist eine Einnahmequelle, die nach dem Einrichten fast keine Arbeit macht und dauerhaft
Interessenten für die größeren Produkte liefert. Jeder neue Rechner ist eine weitere Chance auf Besucher.

## Start in 4 Schritten

1. `rechnerportal/einstellungen.json` ausfüllen: `betreiber` (Pflicht fürs Impressum),
   `buerokit.url` (Digistore24-Bestell-Link), optional `auftragsassistent_url` und Partnerlinks.
   Ohne vollständiges Impressum veröffentlicht der Workflow nichts.
2. Auf GitHub: **Settings → Pages → Source: „GitHub Actions“** wählen.
3. Änderung auf `main` bringen. Der Workflow `.github/workflows/rechnerportal.yml` testet, baut und
   veröffentlicht unter `https://basiwo-glitch.github.io/Claude/`. Eigene Domain optional unter
   Settings → Pages → Custom domain, dann `site_url` anpassen.
4. In der [Google Search Console](https://search.google.com/search-console) die Seite anmelden und
   `sitemap.xml` einreichen.

Danach läuft alles automatisch. Einzige Pflege: zweimal im Jahr (Anfang Januar und Juli) den neuen
Basiszinssatz von bundesbank.de in `einstellungen.json` → `basiszins` ergänzen. Der wöchentliche
Workflow-Lauf zeigt eine Warnung, wenn er fehlt.

## Erweitern

- Neuer Rechner: Eintrag in `inhalte.py` (`RECHNER`) plus Rechenfunktion in `vorlage/rechner.js`.
- Neues Gewerk: Eintrag in `GEWERKE`, daraus entsteht automatisch eine Seite „Stundensatz …“.

## Lokal

```bash
python -m rechnerportal.bauen              # -> rechnerportal/public/, im Browser öffnen
python -m pytest rechnerportal/tests -q    # Build-Tests und Rechenlogik (braucht node)
```
