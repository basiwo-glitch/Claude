# Büro-Kit Handwerk – digitales Produkt, rein online

Ein Download-Produkt für Handwerksbetriebe und kleine Selbstständige: 12 Word-Vorlagen,
eine Excel-Kalkulation (Stundensatz, Angebot, Offene Posten mit Verzugszinsen) und 40 KI-Prompts.
Verkauf läuft über einen Zahlungsanbieter, der Rechnung, Umsatzsteuer und Auslieferung übernimmt.
Nach dem Start fällt keine Arbeit pro Verkauf an.

Der Rest des Repos (AI Trader, Auftragsassistent) bleibt unberührt.

## Inhalt

| Pfad | Zweck |
|---|---|
| `produkt.py` | baut das Produkt `dist/Buero-Kit-Handwerk.zip` |
| `site/index.html` | Verkaufsseite |
| `site/stundensatz-rechner.html` | kostenloser Rechner, holt Besucher über Google (Suchbegriff „Stundensatz berechnen Handwerk“) |
| `site/config.js` | **einzige Datei zum Anpassen**: Kauf-Link, Preis, Kontakt |
| `site/impressum.html`, `site/datenschutz.html` | Vorlagen, vor dem Start ausfüllen |

## Produkt bauen

```bash
pip install -r vorlagenshop/requirements.txt
python -m vorlagenshop.produkt          # -> vorlagenshop/dist/Buero-Kit-Handwerk.zip
python -m pytest vorlagenshop/tests -q
```

## Start in 5 Schritten (Kosten: 0 € bis ca. 15 €/Jahr für eine Domain)

1. **Gewerbe anmelden** (falls nicht vorhanden), Kleinunternehmerregelung prüfen.
2. **Digistore24-Konto** anlegen, Produkt „Büro-Kit Handwerk“ anlegen, ZIP hochladen, Preis 39 €.
   Digistore24 ist Wiederverkäufer: es stellt die Rechnung, führt die Umsatzsteuer ab und schickt
   den Download-Link. Gebühr laut Preisliste vor dem Start prüfen (digistore24.com/de/preise).
   Alternativen: Lemon Squeezy, Gumroad, Stripe Payment Link (dann Rechnung/USt selbst).
3. Bestell-Link in `site/config.js` bei `KAUFLINK` eintragen, Impressum und Datenschutz ausfüllen.
4. **Website hochladen**: Ordner `site/` ist rein statisch. Kostenlos z. B. über GitHub Pages,
   Cloudflare Pages oder Netlify, oder auf dem vorhandenen Server hinter Caddy.
5. **Besucher holen** (siehe unten). Bei Digistore24 Partnerprogramm aktivieren (z. B. 30–40 %
   Provision), damit andere das Produkt für Sie bewerben.

## Besucher holen, ohne Kaltakquise

- Weitere kostenlose Rechner als eigene Seiten ergänzen: Verzugszinsen, Aufmaß, Mahnfristen.
- Etsy und eBay Kleinanzeigen als zusätzliche Verkaufskanäle für dieselbe ZIP.
- Facebook-Gruppen und Foren für Handwerker: hilfreiche Antworten, Link zum Rechner.
- Käufer/innen sind Handwerksbetriebe, also passende Kunden für den Auftragsassistenten (Upsell).
