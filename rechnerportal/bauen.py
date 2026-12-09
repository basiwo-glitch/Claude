"""Baut das Rechner-Portal als statische Website nach rechnerportal/public/.

    python -m rechnerportal.bauen            # bauen, Warnungen anzeigen
    python -m rechnerportal.bauen --streng   # bricht ab, wenn Impressum-Angaben fehlen (so läuft der Deploy)

Nur Standardbibliothek. Keine Cookies, kein Tracking, keine externen Skripte.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import shutil
import sys
from pathlib import Path

from rechnerportal.inhalte import GEWERKE, KATEGORIEN, RECHNER, erg, feld

HIER = Path(__file__).resolve().parent
ZIEL = HIER / "public"
e = html.escape


def stundensatz_rechner(slug, name=None, g=None):
    g = g or {"fahrzeug": 9000, "sonst": 13500, "quote": 70}
    wer = f"{name}" if name else "Handwerker"
    titel = (f"Stundensatz {name} berechnen: Was muss ein {name} pro Stunde verlangen?" if name
             else "Stundensatz berechnen im Handwerk: kostenloser Rechner")
    return {
        "slug": slug, "kategorie": "kalkulation", "js": "stundensatz",
        "titel": titel,
        "h1": f"Stundensatz {name} berechnen" if name else "Stundensatz berechnen",
        "beschreibung": (f"Kostenloser Stundensatz-Rechner für {g['plural']}: " if name else "Kostenloser Stundensatz-Rechner für Handwerker und Selbstständige: ")
        + "Kosten eintragen, verrechenbare Stunden schätzen, Mindest-Stundensatz sofort sehen.",
        "lead": f"Tragen Sie Ihre Kosten ein. Der Rechner zeigt, welchen Stundensatz {'ein ' + wer if name else 'Sie'} mindestens "
                f"{'braucht' if name else 'brauchen'}, damit Kosten und Gehalt gedeckt sind. Die Startwerte sind Beispiele, bitte durch eigene Zahlen ersetzen.",
        "felder": [feld("einkommen", "Gewünschtes Jahreseinkommen Inhaber/in (vor Steuern) €", 60000),
                   feld("loehne", "Löhne Mitarbeitende inkl. Nebenkosten €/Jahr", 0),
                   feld("raum", "Miete, Werkstatt, Lager €/Jahr", 6000),
                   feld("fahrzeug", "Fahrzeuge €/Jahr", g["fahrzeug"]),
                   feld("sonst", "Versicherung, Werkzeug, Büro, Werbung, Puffer €/Jahr", g["sonst"]),
                   feld("personen", "Produktive Personen (inkl. Ihnen)", 1, schritt="1", minimum=1),
                   feld("tage", "Arbeitstage pro Jahr", 205, schritt="1", minimum=1),
                   feld("stunden", "Stunden pro Tag", 8, minimum=1),
                   feld("quote", "Anteil verrechenbarer Stunden %", g["quote"], minimum=1),
                   feld("gewinn", "Gewinnaufschlag / Wagnis %", 10)],
        "ergebnisse": [erg("kosten", "Kostendeckend (netto)", "Darunter arbeiten Sie mit Verlust."),
                       erg("empf", "Empfohlen (netto)", "Inklusive Gewinnaufschlag.", haupt=True),
                       erg("brutto", "Brutto für Privatkunden", "Mit 19 % Umsatzsteuer.")],
        "abschnitte": ([(f"Besonderheiten bei {g['plural']}", g["text"])] if name else []) + [
            ("So rechnet der Rechner",
             "Alle Jahreskosten, inklusive Ihres eigenen Gehalts, werden durch die Stunden geteilt, die Sie tatsächlich abrechnen können. "
             "Fahrten, Angebote, Einkauf und Büro bezahlt niemand direkt. Deshalb sind meist nur 60 bis 75 % der Arbeitszeit verrechenbar. "
             "Wer mit 100 % rechnet, setzt den Stundensatz zu niedrig an."),
            ("Arbeitstage realistisch schätzen",
             "Von 365 Tagen bleiben nach Wochenenden, Feiertagen, Urlaub und Krankheit meist 200 bis 215 Arbeitstage. "
             "In wetterabhängigen Gewerken oft weniger."),
        ],
        "faq": [(f"Was verlangt ein {name} pro Stunde?" if name else "Was ist ein üblicher Stundensatz im Handwerk?",
                 "Das hängt von Region, Betriebsgröße und Kosten ab. Entscheidend ist nicht, was andere verlangen, sondern welcher Satz "
                 "Ihre eigenen Kosten deckt. Genau das rechnet dieser Rechner aus. Vergleichswerte nennt oft die Handwerkskammer."),
                ("Ist das eine Beratung?", "Nein, die Berechnung ist eine Orientierung und ersetzt keine betriebswirtschaftliche Beratung.")],
        "gewerk": g if name else None,
    }


def alle_seiten():
    seiten = [stundensatz_rechner("stundensatz-rechner")]
    seiten += [stundensatz_rechner(f"stundensatz-{g['slug']}", g["name"], g) for g in GEWERKE]
    seiten += RECHNER
    slugs = [s["slug"] for s in seiten]
    assert len(slugs) == len(set(slugs)), "Doppelte Seiten-Slugs"
    return seiten


# ---------------------------------------------------------------- HTML-Bausteine

def rahmen(cfg, titel, beschreibung, slug, inhalt, extra_head=""):
    url = f"{cfg['site_url'].rstrip('/')}/{slug + '.html' if slug != 'index' else ''}"
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(titel)}</title>
<meta name="description" content="{e(beschreibung)}">
<link rel="canonical" href="{e(url)}">
<meta property="og:title" content="{e(titel)}">
<meta property="og:description" content="{e(beschreibung)}">
<meta property="og:type" content="website">
<meta property="og:url" content="{e(url)}">
<link rel="stylesheet" href="style.css">
{extra_head}</head>
<body>
<header class="top"><div class="wrap">
  <a class="logo" href="index.html">{e(cfg['name'])}</a>
  <nav><a href="index.html#kalkulation">Kalkulation</a><a href="index.html#geld">Rechnung</a><a href="index.html#material">Material</a></nav>
</div></header>
<main>
{inhalt}
</main>
<footer><div class="wrap">
  <a href="index.html">Alle Rechner</a><a href="impressum.html">Impressum</a><a href="datenschutz.html">Datenschutz</a>
  <p class="note">Alle Rechner laufen in Ihrem Browser. Es werden keine Eingaben gespeichert oder übertragen. Angaben ohne Gewähr.</p>
</div></footer>
</body>
</html>
"""


def formularfeld(f):
    i = f"f_{f['name']}"
    if f["typ"] == "select":
        opts = "".join(f'<option value="{e(str(v))}"{" selected" if str(v) == str(f["wert"]) else ""}>{e(t)}</option>'
                       for v, t in f["optionen"])
        return f'<div><label for="{i}">{e(f["label"])}</label><select id="{i}" name="{f["name"]}">{opts}</select></div>'
    if f["typ"] == "checkbox":
        return (f'<div class="check"><label><input id="{i}" type="checkbox" name="{f["name"]}"'
                f'{" checked" if f["wert"] else ""}> {e(f["label"])}</label></div>')
    if f["typ"] == "date":
        return f'<div><label for="{i}">{e(f["label"])}</label><input id="{i}" type="date" name="{f["name"]}" value="{e(f["wert"])}"></div>'
    return (f'<div><label for="{i}">{e(f["label"])}</label><input id="{i}" type="number" inputmode="decimal" '
            f'name="{f["name"]}" value="{f["wert"]}" step="{f["schritt"]}" min="{f["min"]}"></div>')


def werbeboxen(cfg, seite):
    teile = []
    bk = cfg.get("buerokit", {})
    if bk.get("url"):
        teile.append(f"""<div class="card cta">
  <h2>Diesen Rechner gibt es auch als Excel, mit Angebots- und Mahnvorlagen</h2>
  <p>Das Büro-Kit Handwerk enthält Stundensatz- und Angebotskalkulation, Offene-Posten-Liste mit Verzugszinsen,
  12 Word-Vorlagen von Angebot bis Mahnung und 40 KI-Prompts. Sofort-Download.</p>
  <p><a class="btn" href="{e(bk['url'])}" rel="nofollow">Büro-Kit ansehen ({e(bk.get('preis', ''))})</a></p>
</div>""")
    if cfg.get("auftragsassistent_url") and (seite.get("gewerk") or seite["kategorie"] == "kalkulation"):
        teile.append(f"""<div class="card">
  <h3>Weniger Zeit am Telefon, mehr auf der Baustelle</h3>
  <p>Ein KI-Assistent auf Ihrer Website beantwortet Kundenanfragen rund um die Uhr, fragt Maße und Fotos ab und
  legt Ihnen fertige Anfragen in eine Übersicht.</p>
  <p><a href="{e(cfg['auftragsassistent_url'])}">Mehr zum Auftragsassistenten</a></p>
</div>""")
    for p in cfg.get("partnerlinks", []):
        if p.get("url") and seite["kategorie"] in p.get("kategorien", []):
            teile.append(f"""<div class="card partner"><span class="anzeige">Anzeige</span>
  <h3>{e(p['titel'])}</h3><p>{e(p['text'])}</p>
  <p><a href="{e(p['url'])}" rel="sponsored nofollow noopener" target="_blank">Zum Anbieter</a></p>
</div>""")
    return f'<section><div class="wrap stack">{"".join(teile)}</div></section>' if teile else ""


def faq_jsonld(faq):
    daten = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}
    return '<script type="application/ld+json">' + json.dumps(daten, ensure_ascii=False).replace("</", "<\\/") + "</script>\n"


def rechnerseite(cfg, s, alle):
    felder = "\n".join(formularfeld(f) for f in s["felder"])
    ergebnisse = "\n".join(
        f'<div class="card{" featured" if r["haupt"] else ""}"><h3>{e(r["label"])}</h3>'
        f'<div class="ergebnis" data-out="{r["key"]}">–</div>{"<p>" + e(r["text"]) + "</p>" if r["text"] else ""}</div>'
        for r in s["ergebnisse"])
    abschnitte = "\n".join(f"<h2>{e(h)}</h2>\n<p>{e(t)}</p>" for h, t in s["abschnitte"])
    faq = "\n".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in s["faq"])
    # interne Links: passende Rechner des Gewerks, sonst gleiche Kategorie
    nach_slug = {x["slug"]: x for x in alle}
    verwandt = [nach_slug[x] for x in (s.get("gewerk") or {}).get("material", []) if x in nach_slug]
    verwandt += [x for x in alle if x["kategorie"] == s["kategorie"] and x is not s and x not in verwandt
                 and not x["slug"].startswith("stundensatz-")]
    if not s["slug"].startswith("stundensatz"):
        verwandt.insert(0, nach_slug["stundensatz-rechner"])
    links = "".join(f'<li><a href="{x["slug"]}.html">{e(x["h1"])}</a></li>' for x in verwandt[:6])
    zinsdaten = (f'<script type="application/json" id="basiszins">{json.dumps(cfg["basiszins"])}</script>\n'
                 if s["js"] == "verzug" else "")
    inhalt = f"""<section class="hero"><div class="wrap">
  <p class="crumb"><a href="index.html">Alle Rechner</a> · {e(KATEGORIEN[s['kategorie']])}</p>
  <h1>{e(s['h1'])}</h1>
  <p class="lead">{e(s['lead'])}</p>
</div></section>
<section class="rechner"><div class="wrap">
  <form class="card" data-rechner="{s['js']}"><div class="row">
{felder}
  </div></form>
  <p class="meldung fehler" data-out="fehler" hidden></p>
  <div class="grid ergebnisse">
{ergebnisse}
  </div>
  <p class="note" data-out="info"></p>
</div></section>
{werbeboxen(cfg, s)}
<section><div class="wrap text">
{abschnitte}
<h2>Häufige Fragen</h2>
{faq}
<h2>Passende Rechner</h2>
<ul class="links">{links}</ul>
</div></section>
{zinsdaten}<script src="rechner.js" defer></script>"""
    return rahmen(cfg, s["titel"], s["beschreibung"], s["slug"], inhalt, faq_jsonld(s["faq"]))


def startseite(cfg, alle):
    bloecke = []
    for key, name in KATEGORIEN.items():
        karten = "".join(
            f'<a class="card kachel" href="{s["slug"]}.html"><h3>{e(s["h1"])}</h3><p>{e(s["lead"][:110].rsplit(" ", 1)[0])} …</p></a>'
            for s in alle if s["kategorie"] == key and not (s["slug"].startswith("stundensatz-") and s["slug"] != "stundensatz-rechner"))
        bloecke.append(f'<section id="{key}"><div class="wrap"><h2>{e(name)}</h2><div class="grid">{karten}</div></div></section>')
    gewerke = "".join(f'<li><a href="stundensatz-{g["slug"]}.html">Stundensatz {e(g["name"])}</a></li>' for g in GEWERKE)
    inhalt = f"""<section class="hero"><div class="wrap">
  <h1>Kostenlose Rechner für Handwerk und Selbstständige</h1>
  <p class="lead">Stundensatz, Angebot, Verzugszinsen und Materialbedarf: schnell ausrechnen, direkt im Browser, ohne Anmeldung.</p>
</div></section>
{''.join(bloecke)}
<section><div class="wrap"><h2>Stundensatz nach Gewerk</h2><ul class="links spalten">{gewerke}</ul></div></section>
{werbeboxen(cfg, {"kategorie": "start", "slug": "index"})}"""
    return rahmen(cfg, f"{cfg['name']}: kostenlose Rechner für Handwerker",
                  "Kostenlose Online-Rechner für Handwerker: Stundensatz, Angebot, Anfahrt, Skonto, Verzugszinsen, Farbe, Fliesen, Laminat, Estrich und mehr.",
                  "index", inhalt)


def rechtliches(cfg):
    b = cfg["betreiber"]
    adresse = "<br>".join(e(x) for x in (b["name"], b["strasse"], b["ort"]) if x) or "[Angaben fehlen]"
    impressum = f"""<section><div class="wrap text">
<h1>Impressum</h1>
<p>Angaben gemäß § 5 DDG</p>
<p>{adresse}</p>
<p>E-Mail: {e(b['email']) or '[fehlt]'}</p>
<h2>Haftung für Inhalte</h2>
<p>Die Rechner liefern Orientierungswerte. Für die Richtigkeit im Einzelfall wird keine Gewähr übernommen. Sie ersetzen keine Steuer-, Rechts- oder Fachberatung.</p>
<h2>Werbung</h2>
<p>Als „Anzeige“ markierte Links sind Partnerlinks. Kommt darüber ein Kauf zustande, erhalten wir eine Provision. Für Sie ändert sich der Preis nicht.</p>
</div></section>"""
    datenschutz = f"""<section><div class="wrap text">
<h1>Datenschutzerklärung</h1>
<h2>Verantwortlich</h2><p>{adresse}<br>{e(b['email'])}</p>
<h2>Keine Cookies, kein Tracking</h2>
<p>Diese Website setzt keine Cookies, verwendet keine Analyse- oder Werbedienste und lädt keine Inhalte von Dritten. Alle Berechnungen finden in Ihrem Browser statt. Ihre Eingaben werden nicht übertragen oder gespeichert.</p>
<h2>Hosting</h2>
<p>Die Seiten werden über GitHub Pages (GitHub Inc., USA) ausgeliefert. Dabei verarbeitet der Anbieter technisch notwendige Zugriffsdaten wie die IP-Adresse, um die Seite auszuliefern und vor Missbrauch zu schützen (Art. 6 Abs. 1 lit. f DSGVO). Details: docs.github.com/site-policy/privacy-policies.</p>
<h2>Partnerlinks</h2>
<p>Wenn Sie einen als Anzeige markierten Link anklicken, verlassen Sie diese Website. Ab dann gilt die Datenschutzerklärung des jeweiligen Anbieters.</p>
<h2>Ihre Rechte</h2>
<p>Sie haben das Recht auf Auskunft, Berichtigung, Löschung, Einschränkung der Verarbeitung, Widerspruch und Beschwerde bei einer Datenschutzaufsichtsbehörde.</p>
</div></section>"""
    return (rahmen(cfg, "Impressum", "Impressum", "impressum", impressum),
            rahmen(cfg, "Datenschutz", "Datenschutzerklärung", "datenschutz", datenschutz))


def pruefen(cfg, heute):
    warnungen = []
    b = cfg["betreiber"]
    if not (b.get("name") and b.get("strasse") and b.get("ort") and b.get("email")):
        warnungen.append("Impressum unvollständig: betreiber.name/strasse/ort/email in einstellungen.json ausfüllen.")
    letzter = dt.date.fromisoformat(cfg["basiszins"][-1][0])
    naechster = dt.date(letzter.year + (letzter.month >= 7), 1 if letzter.month >= 7 else 7, 1)
    if heute >= naechster:
        warnungen.append(f"Basiszinssatz ab {naechster} fehlt: Wert von bundesbank.de in einstellungen.json → basiszins ergänzen.")
    if not cfg.get("buerokit", {}).get("url"):
        warnungen.append("Hinweis: buerokit.url leer, die Seiten zeigen noch keinen Produkt-Link (keine Einnahmen).")
    return warnungen


def bauen(cfg=None, ziel=ZIEL, heute=None):
    cfg = cfg or json.loads((HIER / "einstellungen.json").read_text(encoding="utf-8"))
    heute = heute or dt.date.today()
    alle = alle_seiten()
    if ziel.exists():
        shutil.rmtree(ziel)
    ziel.mkdir(parents=True)
    for datei in ("style.css", "rechner.js"):
        shutil.copy(HIER / "vorlage" / datei, ziel / datei)
    (ziel / "index.html").write_text(startseite(cfg, alle), encoding="utf-8")
    for s in alle:
        (ziel / f"{s['slug']}.html").write_text(rechnerseite(cfg, s, alle), encoding="utf-8")
    imp, ds = rechtliches(cfg)
    (ziel / "impressum.html").write_text(imp, encoding="utf-8")
    (ziel / "datenschutz.html").write_text(ds, encoding="utf-8")
    basis = cfg["site_url"].rstrip("/")
    urls = [f"{basis}/"] + [f"{basis}/{s['slug']}.html" for s in alle]
    (ziel / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{e(u)}</loc><lastmod>{heute.isoformat()}</lastmod></url>\n" for u in urls)
        + "</urlset>\n", encoding="utf-8")
    (ziel / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {basis}/sitemap.xml\n", encoding="utf-8")
    (ziel / ".nojekyll").write_text("", encoding="utf-8")
    return alle, pruefen(cfg, heute)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--streng", action="store_true", help="Abbruch bei fehlendem Impressum")
    args = ap.parse_args()
    alle, warnungen = bauen()
    print(f"{len(alle) + 3} Seiten gebaut nach {ZIEL}")
    for w in warnungen:
        print("WARNUNG:", w)
    if args.streng and any(w.startswith("Impressum") for w in warnungen):
        sys.exit("Abbruch: ohne vollständiges Impressum wird nicht veröffentlicht.")


if __name__ == "__main__":
    main()
