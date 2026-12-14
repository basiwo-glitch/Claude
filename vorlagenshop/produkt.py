"""Baut das digitale Produkt "Büro-Kit Handwerk" als ZIP.

Aufruf:  python -m vorlagenshop.produkt  [ZIELORDNER]

Ergebnis: dist/Buero-Kit-Handwerk.zip mit Word-Vorlagen, einer Excel-Kalkulation
und einer KI-Prompt-Sammlung. Die ZIP-Datei lädt man einmal bei Digistore24
(oder einem anderen Zahlungsanbieter) hoch, die Auslieferung läuft danach automatisch.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

PRODUKTNAME = "Büro-Kit Handwerk"
VERSION = "1.0"
ZIPNAME = "Buero-Kit-Handwerk.zip"
AKZENT = RGBColor(0xC2, 0x41, 0x0C)

HINWEIS = (
    "Diese Vorlagen sind sorgfältig erstellt, ersetzen aber keine Rechts- oder "
    "Steuerberatung. Prüfen Sie Angaben wie Steuersätze, Fristen und Zinssätze vor "
    "dem Versand für Ihren Fall. Felder in [ECKIGEN KLAMMERN] ersetzen."
)

ABSENDER = [
    "[FIRMENNAME] · [Inhaber/in]",
    "[Straße Nr.] · [PLZ Ort]",
    "Tel. [Telefon] · [E-Mail] · [Website]",
]
EMPFAENGER = ["[Name Kunde/Kundin]", "[Straße Nr.]", "[PLZ Ort]"]
FUSS = (
    "[FIRMENNAME] · [Anschrift] · Steuernr./USt-IdNr. [Nummer] · "
    "Bank [Bankname] · IBAN [IBAN] · BIC [BIC] · Handwerkskammer [Kammer], Reg.-Nr. [Nr.]"
)


# ---------------------------------------------------------------- Word-Helfer

def _neues_dokument() -> Document:
    doc = Document()
    stil = doc.styles["Normal"]
    stil.font.name = "Arial"
    stil.font.size = Pt(10.5)
    for abschnitt in doc.sections:
        fuss = abschnitt.footer.paragraphs[0]
        fuss.text = FUSS
        fuss.runs[0].font.size = Pt(7.5)
        fuss.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return doc


def _brief(titel: str, betreff_zeilen: list[str], absaetze: list[str],
           tabelle: list[list[str]] | None = None, nach_tabelle: list[str] | None = None,
           gruss: bool = True) -> Document:
    doc = _neues_dokument()
    kopf = doc.add_paragraph()
    lauf = kopf.add_run(ABSENDER[0])
    lauf.bold = True
    lauf.font.color.rgb = AKZENT
    for zeile in ABSENDER[1:]:
        kopf.add_run("\n" + zeile).font.size = Pt(9)
    doc.add_paragraph()
    doc.add_paragraph("\n".join(EMPFAENGER))
    datum = doc.add_paragraph("[Ort], [Datum]")
    datum.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    h = doc.add_paragraph()
    r = h.add_run(titel)
    r.bold = True
    r.font.size = Pt(14)
    if betreff_zeilen:
        doc.add_paragraph("\n".join(betreff_zeilen))
    for absatz in absaetze:
        doc.add_paragraph(absatz)
    if tabelle:
        t = doc.add_table(rows=len(tabelle), cols=len(tabelle[0]))
        t.style = "Table Grid"
        for i, zeile in enumerate(tabelle):
            for j, wert in enumerate(zeile):
                zelle = t.cell(i, j)
                zelle.text = wert
                if i == 0:
                    zelle.paragraphs[0].runs[0].bold = True
        doc.add_paragraph()
    for absatz in nach_tabelle or []:
        doc.add_paragraph(absatz)
    if gruss:
        doc.add_paragraph("Mit freundlichen Grüßen")
        doc.add_paragraph("\n[Name]\n[FIRMENNAME]")
    return doc


POSITIONEN = [
    ["Pos.", "Beschreibung", "Menge", "Einheit", "Einzelpreis €", "Gesamt €"],
    ["1", "[Leistung, z. B. Demontage Altanlage]", "[1]", "[pauschal]", "[0,00]", "[0,00]"],
    ["2", "[Material, z. B. Fliesen 60×60, Farbe ...]", "[12]", "[m²]", "[0,00]", "[0,00]"],
    ["3", "[Arbeitszeit Geselle/Gesellin]", "[8]", "[Std.]", "[0,00]", "[0,00]"],
    ["4", "[Anfahrt]", "[1]", "[pauschal]", "[0,00]", "[0,00]"],
    ["", "Summe netto", "", "", "", "[0,00]"],
    ["", "zzgl. 19 % USt.", "", "", "", "[0,00]"],
    ["", "Gesamtbetrag brutto", "", "", "", "[0,00]"],
]

POSITIONEN_KU = [z[:] for z in POSITIONEN[:5]] + [["", "Gesamtbetrag", "", "", "", "[0,00]"]]


def _woerter() -> dict[str, Document]:
    d: dict[str, Document] = {}

    d["01_Angebot.docx"] = _brief(
        "Angebot Nr. [A-2027-001]",
        ["Bauvorhaben: [Adresse/Objekt]", "Ihre Anfrage vom [Datum]"],
        ["Guten Tag [Anrede Name],",
         "vielen Dank für Ihre Anfrage. Gerne bieten wir Ihnen die folgenden Leistungen an:"],
        POSITIONEN,
        ["Ausführungszeitraum: voraussichtlich [KW xx] bis [KW yy], nach Absprache.",
         "Dieses Angebot ist gültig bis [Datum, z. B. 4 Wochen].",
         "Zahlungsbedingungen: [z. B. 30 % bei Auftragserteilung, Rest nach Abnahme, zahlbar "
         "innerhalb von 14 Tagen ohne Abzug].",
         "Nicht enthalten: [z. B. Entsorgung von Sondermüll, Gerüst, Elektroarbeiten].",
         "Privatkunden: Der Lohnanteil von ca. [0,00] € inkl. USt. kann nach § 35a EStG "
         "steuerlich geltend gemacht werden.",
         "Wir freuen uns auf Ihren Auftrag. Zur Beauftragung genügt eine kurze Antwort per E-Mail "
         "oder Ihre Unterschrift unten.",
         "\n\n______________________________\nDatum, Unterschrift Auftraggeber/in"],
    )

    d["02_Auftragsbestaetigung.docx"] = _brief(
        "Auftragsbestätigung zu Angebot Nr. [A-2027-001]",
        ["Bauvorhaben: [Adresse/Objekt]"],
        ["Guten Tag [Anrede Name],",
         "vielen Dank für Ihren Auftrag vom [Datum]. Hiermit bestätigen wir die Ausführung der "
         "Leistungen gemäß unserem Angebot Nr. [A-2027-001] vom [Datum] zum Gesamtbetrag von "
         "[0,00] € brutto.",
         "Geplanter Beginn: [Datum, Uhrzeit]. Voraussichtliches Ende: [Datum].",
         "Bitte sorgen Sie dafür, dass [z. B. der Raum frei zugänglich ist, Strom und Wasser "
         "vorhanden sind]. Ansprechpartner/in vor Ort ist [Name, Telefon].",
         "Sollte sich an Ihrem Termin etwas ändern, melden Sie sich bitte bis spätestens "
         "[2 Werktage] vorher unter [Telefon]."],
    )

    d["03_Rechnung_mit_USt.docx"] = _brief(
        "Rechnung Nr. [R-2027-001]",
        ["Rechnungsdatum: [Datum] · Leistungszeitraum: [von] bis [bis]",
         "Bauvorhaben: [Adresse/Objekt] · Kundennummer: [K-001]"],
        ["Guten Tag [Anrede Name],",
         "für die ausgeführten Arbeiten berechnen wir Ihnen:"],
        POSITIONEN,
        ["Davon Arbeits-, Fahrt- und Maschinenkosten (§ 35a EStG, Privatkunden): [0,00] € inkl. USt.",
         "Bitte überweisen Sie den Betrag von [0,00] € bis zum [Datum, z. B. 14 Tage] ohne Abzug "
         "auf das unten genannte Konto. Verwendungszweck: [R-2027-001].",
         "Bei Leistungen an Privatpersonen im Zusammenhang mit einem Grundstück: Bitte bewahren Sie "
         "diese Rechnung zwei Jahre auf (§ 14b UStG).",
         "Hinweis Geschäftskunden: Ab 2027/2028 müssen Rechnungen zwischen Unternehmen schrittweise "
         "als E-Rechnung (XRechnung/ZUGFeRD) gestellt werden. Siehe LIES_MICH."],
    )

    d["04_Rechnung_Kleinunternehmer.docx"] = _brief(
        "Rechnung Nr. [R-2027-001]",
        ["Rechnungsdatum: [Datum] · Leistungszeitraum: [von] bis [bis]",
         "Bauvorhaben: [Adresse/Objekt]"],
        ["Guten Tag [Anrede Name],",
         "für die ausgeführten Arbeiten berechne ich Ihnen:"],
        POSITIONEN_KU,
        ["Gemäß § 19 UStG wird keine Umsatzsteuer berechnet (Kleinunternehmerregelung).",
         "Davon Arbeits- und Fahrtkosten (§ 35a EStG, Privatkunden): [0,00] €.",
         "Bitte überweisen Sie den Betrag bis zum [Datum] auf das unten genannte Konto. "
         "Verwendungszweck: [R-2027-001]."],
    )

    d["05_Abschlagsrechnung.docx"] = _brief(
        "Abschlagsrechnung Nr. [AR-2027-001] (Abschlag [1] von [3])",
        ["Bauvorhaben: [Adresse/Objekt] · Auftrag vom [Datum]"],
        ["Guten Tag [Anrede Name],",
         "entsprechend dem vereinbarten Zahlungsplan bzw. dem erreichten Leistungsstand "
         "(§ 632a BGB) stellen wir folgenden Abschlag in Rechnung:"],
        [["Position", "Betrag €"],
         ["Auftragssumme netto", "[0,00]"],
         ["Abschlag [30] % netto", "[0,00]"],
         ["zzgl. 19 % USt.", "[0,00]"],
         ["Abschlag brutto", "[0,00]"]],
        ["Bitte überweisen Sie den Betrag bis zum [Datum]. Der Abschlag wird in der Schlussrechnung "
         "verrechnet."],
    )

    d["06_Zahlungserinnerung.docx"] = _brief(
        "Zahlungserinnerung",
        ["Rechnung Nr. [R-2027-001] vom [Datum] über [0,00] €"],
        ["Guten Tag [Anrede Name],",
         "im Alltag geht so etwas schnell unter: Für unsere Rechnung Nr. [R-2027-001] konnten wir "
         "bisher keinen Zahlungseingang feststellen. Die Zahlung war fällig am [Datum].",
         "Bitte überweisen Sie den offenen Betrag von [0,00] € bis zum [Datum, z. B. +7 Tage] auf "
         "das unten genannte Konto.",
         "Falls Sie bereits bezahlt haben, betrachten Sie dieses Schreiben bitte als gegenstandslos. "
         "Bei Rückfragen erreichen Sie uns unter [Telefon]."],
    )

    d["07_Mahnung_1.docx"] = _brief(
        "1. Mahnung",
        ["Rechnung Nr. [R-2027-001] vom [Datum] über [0,00] €"],
        ["Guten Tag [Anrede Name],",
         "leider ist der Betrag aus unserer Rechnung Nr. [R-2027-001] trotz unserer Zahlungs"
         "erinnerung vom [Datum] noch nicht bei uns eingegangen.",
         "Wir bitten Sie, den offenen Betrag von [0,00] € bis spätestens [Datum] zu überweisen.",
         "Sollte es Probleme mit der Rechnung oder der Leistung geben, rufen Sie uns bitte an. "
         "Wir finden gemeinsam eine Lösung."],
    )

    d["08_Mahnung_2_letzte.docx"] = _brief(
        "Letzte Mahnung",
        ["Rechnung Nr. [R-2027-001] vom [Datum]"],
        ["Guten Tag [Anrede Name],",
         "trotz Zahlungserinnerung und Mahnung ist unsere Forderung weiterhin offen. Sie befinden "
         "sich seit dem [Datum] im Zahlungsverzug."],
        [["Position", "Betrag €"],
         ["Rechnungsbetrag", "[0,00]"],
         ["Verzugszinsen ([Tage] Tage, siehe Excel-Rechner)", "[0,00]"],
         ["Verzugspauschale (nur Geschäftskunden, § 288 Abs. 5 BGB)", "[40,00]"],
         ["Offener Gesamtbetrag", "[0,00]"]],
        ["Bitte überweisen Sie den Gesamtbetrag bis spätestens [Datum, z. B. +7 Tage]. Nach Ablauf "
         "dieser Frist werden wir ohne weitere Ankündigung das gerichtliche Mahnverfahren einleiten "
         "bzw. ein Inkassounternehmen beauftragen. Die dadurch entstehenden Kosten gehen zu Ihren "
         "Lasten.",
         "Verzugszinsen: Privatkunden 5 Prozentpunkte, Geschäftskunden 9 Prozentpunkte über dem "
         "Basiszinssatz (§ 288 BGB). Den aktuellen Basiszinssatz veröffentlicht die Deutsche "
         "Bundesbank."],
    )

    d["09_Nachtragsangebot.docx"] = _brief(
        "Nachtragsangebot Nr. [N-2027-001] zu Auftrag [A-2027-001]",
        ["Bauvorhaben: [Adresse/Objekt]"],
        ["Guten Tag [Anrede Name],",
         "bei der Ausführung hat sich gezeigt, dass [Grund, z. B. der Untergrund nicht tragfähig "
         "ist / Sie zusätzlich ... wünschen]. Dafür sind folgende zusätzliche Leistungen nötig, "
         "die nicht im ursprünglichen Auftrag enthalten sind:"],
        POSITIONEN,
        ["Wir führen diese Arbeiten erst nach Ihrer schriftlichen Freigabe aus. Bitte bestätigen "
         "Sie bis [Datum], da sich sonst der Bauablauf verzögern kann.",
         "\n\n______________________________\nDatum, Unterschrift Auftraggeber/in"],
    )

    d["10_Abnahmeprotokoll.docx"] = _brief(
        "Abnahmeprotokoll",
        ["Bauvorhaben: [Adresse/Objekt] · Auftrag Nr. [A-2027-001]"],
        ["Am [Datum] um [Uhrzeit] wurden die Leistungen gemeinsam begangen.",
         "Anwesend: [Name Auftraggeber/in], [Name Auftragnehmer/in]"],
        [["Nr.", "Festgestellter Mangel / Restarbeit", "Frist zur Beseitigung", "erledigt"],
         ["1", "", "", "☐"], ["2", "", "", "☐"], ["3", "", "", "☐"]],
        ["☐ Die Leistung wird ohne Mängel abgenommen.",
         "☐ Die Leistung wird mit den oben genannten Mängeln abgenommen. Die Mängel werden "
         "fristgerecht beseitigt.",
         "☐ Die Abnahme wird wegen wesentlicher Mängel verweigert.",
         "Mit der Abnahme beginnt die Gewährleistungsfrist.",
         "\n\n______________________________          ______________________________\n"
         "Auftraggeber/in                                         Auftragnehmer/in"],
        gruss=False,
    )

    # Bewertungs- und Kundentexte
    doc = _neues_dokument()
    doc.add_heading("Texte für Bewertungen, Termine und Rückfragen", 1)
    texte = {
        "Bewertungsanfrage per WhatsApp/SMS (direkt nach Abschluss)":
            "Hallo [Vorname], danke nochmal für den Auftrag! Wenn Sie zufrieden waren, würde uns "
            "eine kurze Google-Bewertung sehr helfen: [Link]. Dauert keine Minute. Viele Grüße, "
            "[Name] von [FIRMENNAME]",
        "Bewertungsanfrage per E-Mail":
            "Betreff: Wie zufrieden sind Sie mit [Leistung]?\n\nGuten Tag [Anrede Name],\n\nwir "
            "hoffen, Sie haben Freude an [Ergebnis, z. B. Ihrem neuen Bad]. Als kleiner Betrieb "
            "leben wir von Empfehlungen. Wenn Sie zwei Minuten Zeit haben, freuen wir uns über "
            "eine ehrliche Bewertung: [Link]\n\nWar etwas nicht in Ordnung? Dann antworten Sie "
            "einfach auf diese Mail, wir kümmern uns.\n\nViele Grüße\n[Name]",
        "Antwort auf eine 5-Sterne-Bewertung":
            "Vielen Dank, [Vorname]! Es hat uns Freude gemacht, [Leistung] für Sie umzusetzen. "
            "Wir sind gern wieder für Sie da.",
        "Antwort auf eine kritische Bewertung":
            "Guten Tag [Name], danke für Ihre offene Rückmeldung. Es tut uns leid, dass [Punkt] "
            "nicht Ihren Erwartungen entsprochen hat. Bitte rufen Sie mich direkt an unter "
            "[Telefon], damit wir das klären können. [Name], Inhaber/in",
        "Terminbestätigung":
            "Guten Tag [Anrede Name], hiermit bestätigen wir Ihren Termin am [Datum] um [Uhrzeit] "
            "für [Leistung] in [Adresse]. Unser Mitarbeiter [Name] kommt im Zeitfenster [x–y Uhr]. "
            "Bei Änderungen erreichen Sie uns unter [Telefon].",
        "Terminverschiebung durch den Betrieb":
            "Guten Tag [Anrede Name], leider müssen wir Ihren Termin am [Datum] verschieben, weil "
            "[kurzer Grund]. Wir können Ihnen [Alternative 1] oder [Alternative 2] anbieten. "
            "Entschuldigen Sie bitte die Umstände.",
        "Höfliche Absage einer Anfrage":
            "Guten Tag [Anrede Name], vielen Dank für Ihre Anfrage. Leider sind wir bis [Monat] "
            "ausgebucht und können Ihren Auftrag nicht zuverlässig übernehmen. Wir empfehlen "
            "Ihnen, sich an [Innung/Kollegenbetrieb] zu wenden. Alles Gute für Ihr Vorhaben!",
        "Nachfassen nach Angebot (nach 7–10 Tagen)":
            "Guten Tag [Anrede Name], vor [x] Tagen haben wir Ihnen unser Angebot Nr. [Nr.] "
            "geschickt. Haben Sie noch Fragen dazu? Gerne können wir einzelne Positionen "
            "anpassen. Für den Zeitraum [KW] hätten wir aktuell noch Kapazität frei.",
        "Fragen für eine schnelle Erstanfrage am Telefon":
            "1. Was genau soll gemacht werden? 2. Wo (PLZ, Etage, Zugang)? 3. Bis wann? "
            "4. Gibt es Fotos oder Maße? 5. Privat oder gewerblich? 6. Beste Rückrufzeit?",
    }
    for titel, text in texte.items():
        doc.add_heading(titel, 2)
        doc.add_paragraph(text)
    d["11_Kundentexte_Bewertungen.docx"] = doc

    # KI-Prompts
    doc = _neues_dokument()
    doc.add_heading("40 KI-Prompts für das Büro im Handwerk", 1)
    doc.add_paragraph(
        "Für ChatGPT, Claude, Gemini o. Ä. Ersetzen Sie die Klammern. Geben Sie keine "
        "personenbezogenen Kundendaten in KI-Tools ein, wenn Ihr Anbieter dafür keinen "
        "Auftragsverarbeitungsvertrag anbietet.")
    for bereich, prompts in PROMPTS.items():
        doc.add_heading(bereich, 2)
        for p in prompts:
            doc.add_paragraph(p, style="List Number")
    d["12_KI-Prompts_Handwerk.docx"] = doc
    return d


PROMPTS = {
    "Angebote und Kalkulation": [
        "Formuliere aus diesen Stichpunkten eine verständliche Leistungsbeschreibung für ein Angebot an eine Privatperson, ohne Fachchinesisch: [Stichpunkte].",
        "Liste typische Positionen auf, die bei [Gewerk, z. B. Badsanierung 8 m²] im Angebot oft vergessen werden.",
        "Schreibe drei Varianten (Basis, Standard, Premium) für folgendes Angebot und erkläre den Unterschied in je zwei Sätzen: [Leistung].",
        "Formuliere einen freundlichen Satz, warum unser Preis höher ist als ein Billigangebot, ohne Wettbewerber schlechtzumachen. Unsere Stärken: [Stärken].",
        "Erstelle eine Checkliste mit Fragen, die ich vor der Kalkulation von [Leistung] beim Kunden klären muss.",
        "Fasse dieses lange Leistungsverzeichnis in fünf Sätzen für den Kunden zusammen: [Text].",
        "Schreibe eine Nachfass-Mail zu einem Angebot, das seit [x] Tagen unbeantwortet ist. Ton: locker, nicht drängend.",
        "Formuliere einen Hinweis im Angebot, dass Materialpreise sich bis zur Ausführung ändern können, verständlich und fair.",
    ],
    "Kundenkommunikation": [
        "Antworte höflich auf diese Kundenmail und schlage zwei Termine vor: [Mail]. Verfügbar: [Termine].",
        "Ein Kunde beschwert sich über [Problem]. Schreibe eine Antwort, die Verständnis zeigt, keine Schuld eingesteht und ein Telefonat anbietet.",
        "Erkläre einem Laien in einfachen Worten, warum [technische Maßnahme] notwendig ist.",
        "Schreibe eine kurze WhatsApp-Nachricht, dass wir uns um [x] Minuten verspäten.",
        "Formuliere eine freundliche Absage, weil wir ausgebucht sind, mit Empfehlung, sich in [Monat] wieder zu melden.",
        "Schreibe eine Nachricht an Bestandskunden, dass wir jetzt auch [neue Leistung] anbieten. Maximal 80 Wörter.",
        "Formuliere Antworten auf die fünf häufigsten Fragen zu [Leistung] für unsere Website.",
        "Übersetze diese Kundennachricht ins Deutsche und schlage eine Antwort auf [Sprache] vor: [Text].",
    ],
    "Rechnungen, Zahlungen, Mahnwesen": [
        "Schreibe eine Zahlungserinnerung an einen langjährigen Kunden, der sonst immer pünktlich zahlt. Ton: sehr freundlich.",
        "Ein Kunde kürzt die Rechnung wegen [Grund]. Formuliere eine sachliche Antwort mit Bitte um Zahlung des Restbetrags von [Betrag].",
        "Erkläre mir in einfachen Worten den Unterschied zwischen Abschlagsrechnung, Teilrechnung und Schlussrechnung.",
        "Formuliere eine Ratenzahlungsvereinbarung über [Betrag] in [x] Raten als kurzes Schreiben (Hinweis: von Fachperson prüfen lassen).",
        "Welche Pflichtangaben muss eine Rechnung in Deutschland enthalten? Gib mir eine Checkliste und nenne die Quelle.",
        "Was muss ich als Handwerksbetrieb zur E-Rechnungspflicht 2027/2028 wissen? Antworte mit Quellen und kennzeichne Unsicheres.",
    ],
    "Marketing und Bewertungen": [
        "Schreibe fünf Google-Unternehmensprofil-Beiträge für einen [Gewerk]-Betrieb in [Ort], jeweils mit einem konkreten Tipp für Hausbesitzer.",
        "Formuliere einen Instagram-Text zu diesem Vorher-Nachher-Foto: [Beschreibung]. Maximal 3 Hashtags.",
        "Schreibe eine Über-uns-Seite für [Betrieb], seit [Jahr], [Anzahl] Mitarbeitende, Schwerpunkt [Schwerpunkt]. Bodenständig, keine Floskeln.",
        "Antworte auf diese Google-Bewertung: [Bewertung]. Kurz, persönlich, ohne Standardfloskel.",
        "Erstelle zehn Suchbegriffe, mit denen Kunden in [Ort] nach [Leistung] suchen, und eine passende Seitenüberschrift je Begriff.",
        "Schreibe einen kurzen Flyertext für [Aktion, z. B. Heizungscheck im Herbst].",
        "Formuliere eine Empfehlungsbitte an zufriedene Kunden, ohne aufdringlich zu wirken.",
        "Gib mir einen Redaktionsplan mit 12 Themen (eins pro Monat) für Beiträge eines [Gewerk]-Betriebs.",
    ],
    "Personal und Organisation": [
        "Schreibe eine Stellenanzeige für [Geselle/Gesellin, Azubi] im [Gewerk] in [Ort]. Benefits: [Liste]. Ton: ehrlich, nicht hochtrabend.",
        "Erstelle eine Einarbeitungs-Checkliste für die erste Woche einer neuen Fachkraft.",
        "Formuliere eine Arbeitsanweisung für [Tätigkeit] als nummerierte Schritte für die Baustelle.",
        "Erstelle eine Checkliste für die Fahrzeugkontrolle vor Arbeitsbeginn.",
        "Schreibe eine Teaminfo zu neuen Urlaubsregeln: [Regeln]. Kurz und klar.",
        "Hilf mir, meine Woche zu planen. Termine: [Liste]. Fahrzeiten: [Angaben]. Gib mir eine sinnvolle Reihenfolge.",
    ],
    "Allgemein": [
        "Fasse dieses Schreiben (Behörde/Versicherung) in einfachen Worten zusammen und sag mir, bis wann ich was tun muss: [Text].",
        "Formuliere diese Notiz in eine professionelle E-Mail um: [Notiz].",
        "Prüfe diesen Text auf Rechtschreibung und Ton, ändere aber nichts am Inhalt: [Text].",
        "Erstelle mir eine Vorlage für ein Baustellen-Tagesprotokoll mit den wichtigsten Feldern.",
    ],
}


# ---------------------------------------------------------------- Excel

def _excel() -> Workbook:
    wb = Workbook()
    fett = Font(bold=True)
    kopf = PatternFill("solid", fgColor="FCE7DA")
    eingabe = PatternFill("solid", fgColor="FFF7D6")

    # 1) Stundensatz
    ws = wb.active
    ws.title = "Stundensatz"
    ws["A1"] = "Stundensatz-Rechner (gelbe Felder ausfüllen)"
    ws["A1"].font = Font(bold=True, size=14)
    zeilen = [
        ("Gewünschtes Jahreseinkommen Inhaber/in (vor Steuern) €", 60000),
        ("Löhne inkl. Lohnnebenkosten Mitarbeitende €/Jahr", 0),
        ("Miete, Werkstatt, Lager €/Jahr", 6000),
        ("Fahrzeuge (Leasing, Sprit, Versicherung) €/Jahr", 9000),
        ("Versicherungen, Kammer, Beiträge €/Jahr", 3000),
        ("Werkzeug, Maschinen, Abschreibung €/Jahr", 3000),
        ("Büro, Software, Telefon, Steuerberatung €/Jahr", 4000),
        ("Werbung €/Jahr", 1500),
        ("Sonstiges / Puffer €/Jahr", 2000),
        ("Produktive Personen (inkl. Inhaber/in)", 1),
        ("Arbeitstage pro Jahr (nach Urlaub, Krankheit, Feiertagen)", 205),
        ("Stunden pro Tag", 8),
        ("Anteil verrechenbarer Stunden (Rest: Büro, Fahrt, Angebote) %", 70),
        ("Gewinnaufschlag / Wagnis %", 10),
    ]
    for i, (text, wert) in enumerate(zeilen, start=3):
        ws.cell(i, 1, text)
        c = ws.cell(i, 2, wert)
        c.fill = eingabe
    ws["A18"] = "Kosten gesamt pro Jahr €"
    ws["B18"] = "=SUM(B3:B11)"
    ws["A19"] = "Verrechenbare Stunden pro Jahr"
    ws["B19"] = "=B12*B13*B14*B15/100"
    ws["A20"] = "Kostendeckender Stundensatz netto €"
    ws["B20"] = "=IF(B19>0,B18/B19,0)"
    ws["A21"] = "Stundensatz inkl. Gewinnaufschlag netto €"
    ws["B21"] = "=B20*(1+B16/100)"
    ws["A22"] = "Stundensatz brutto (19 % USt.) €"
    ws["B22"] = "=B21*1.19"
    for r in (18, 19, 20, 21, 22):
        ws.cell(r, 1).font = fett
        ws.cell(r, 2).number_format = "#,##0.00"
    ws["B21"].font = Font(bold=True, color="C2410C", size=13)
    ws.column_dimensions["A"].width = 62
    ws.column_dimensions["B"].width = 16

    # 2) Angebotskalkulation
    ws = wb.create_sheet("Angebotskalkulation")
    kopfzeile = ["Pos.", "Beschreibung", "Menge", "Einheit", "Material-EK €", "Aufschlag %",
                 "Arbeitsstunden", "Stundensatz €", "Gesamt netto €"]
    ws.append(kopfzeile)
    for c in ws[1]:
        c.font = fett
        c.fill = kopf
    for r in range(2, 22):
        ws.cell(r, 1, r - 1)
        ws.cell(r, 6, 20 if r == 2 else None)
        ws.cell(r, 8, "=Stundensatz!$B$21")
        ws.cell(r, 9, f"=IF(C{r}=\"\",0,C{r}*E{r}*(1+F{r}/100)+G{r}*H{r})")
        for col in (2, 3, 4, 5, 6, 7):
            ws.cell(r, col).fill = eingabe
    ws["H23"] = "Summe netto"
    ws["I23"] = "=SUM(I2:I21)"
    ws["H24"] = "USt. 19 %"
    ws["I24"] = "=I23*0.19"
    ws["H25"] = "Gesamt brutto"
    ws["I25"] = "=I23+I24"
    ws["H26"] = "davon Lohn (§ 35a) brutto"
    ws["I26"] = "=SUMPRODUCT(G2:G21,H2:H21)*1.19"
    for r in range(2, 27):
        for col in (5, 8, 9):
            ws.cell(r, col).number_format = "#,##0.00"
    for r in (23, 24, 25, 26):
        ws.cell(r, 8).font = fett
    for col, breite in zip("ABCDEFGHI", (6, 40, 8, 9, 13, 11, 14, 13, 16)):
        ws.column_dimensions[col].width = breite

    # 3) Offene Posten + Verzugszinsen
    ws = wb.create_sheet("Offene Posten")
    ws["A1"] = "Basiszinssatz % (aktuell bei der Bundesbank nachsehen):"
    ws["E1"] = 1.27
    ws["E1"].fill = eingabe
    ws["F1"] = "← vor Nutzung aktualisieren"
    ws["A2"] = "Stichtag:"
    ws["E2"] = "=TODAY()"
    ws["E2"].number_format = "DD.MM.YYYY"
    kopfzeile = ["Rechnung Nr.", "Kunde", "Privat/Gewerbe", "Betrag €", "Fällig am",
                 "Bezahlt am", "Tage überfällig", "Status", "Verzugszinsen €", "Pauschale €"]
    for j, t in enumerate(kopfzeile, start=1):
        c = ws.cell(4, j, t)
        c.font = fett
        c.fill = kopf
    auswahl = DataValidation(type="list", formula1='"Privat,Gewerbe"', allow_blank=True)
    ws.add_data_validation(auswahl)
    for r in range(5, 105):
        auswahl.add(f"C{r}")
        for col in (1, 2, 3, 4, 5, 6):
            ws.cell(r, col).fill = eingabe
        ws.cell(r, 5).number_format = "DD.MM.YYYY"
        ws.cell(r, 6).number_format = "DD.MM.YYYY"
        ws.cell(r, 7, f"=IF(OR(E{r}=\"\",F{r}<>\"\"),0,MAX(0,$E$2-E{r}))")
        ws.cell(r, 8, f"=IF(D{r}=\"\",\"\",IF(F{r}<>\"\",\"bezahlt\",IF(G{r}=0,\"offen\","
                      f"IF(G{r}<=14,\"erinnern\",IF(G{r}<=28,\"1. Mahnung\",\"letzte Mahnung\")))))")
        ws.cell(r, 9, f"=IF(G{r}=0,0,D{r}*($E$1+IF(C{r}=\"Gewerbe\",9,5))/100*G{r}/365)")
        ws.cell(r, 10, f"=IF(AND(C{r}=\"Gewerbe\",G{r}>0),40,0)")
        for col in (4, 9, 10):
            ws.cell(r, col).number_format = "#,##0.00"
    ws["H106"] = "Summe offen"
    ws["H106"].font = fett
    ws["D106"] = "=SUMIF(F5:F104,\"\",D5:D104)"
    ws["D106"].number_format = "#,##0.00"
    for col, breite in zip("ABCDEFGHIJ", (14, 24, 14, 12, 12, 12, 14, 15, 15, 12)):
        ws.column_dimensions[col].width = breite
    return wb


LIES_MICH = f"""{PRODUKTNAME} – Version {VERSION}
==========================================

Danke für Ihren Kauf! Inhalt:

  01–10  Word-Vorlagen: Angebot, Auftragsbestätigung, Rechnung (mit USt. und
         Kleinunternehmer), Abschlagsrechnung, Zahlungserinnerung, 1. Mahnung,
         letzte Mahnung, Nachtragsangebot, Abnahmeprotokoll
  11     Kundentexte: Bewertungsanfragen, Antworten auf Bewertungen, Termine, Absagen
  12     40 KI-Prompts für das Büro
  Kalkulation.xlsx
         - Stundensatz: was Sie mindestens pro Stunde verlangen müssen
         - Angebotskalkulation: Material + Aufschlag + Arbeitszeit, mit § 35a-Lohnanteil
         - Offene Posten: Überblick, Mahnstufe und Verzugszinsen automatisch

So geht's
---------
1. Öffnen Sie eine Vorlage in Word, LibreOffice oder Google Docs.
2. Ersetzen Sie Ihre Firmendaten im Kopf und in der Fußzeile einmal und speichern
   Sie die Datei als eigene Vorlage.
3. Gelbe Felder in der Excel-Datei sind Eingaben, alles andere rechnet automatisch.

E-Rechnung (Stand Dezember 2026, bitte selbst prüfen)
------------------------------------------------------
Seit 2025 müssen alle Unternehmen E-Rechnungen empfangen können. Ausstellen müssen
Unternehmen mit mehr als 800.000 € Vorjahresumsatz ab 2027 E-Rechnungen an andere
Unternehmen, alle übrigen ab 2028. Kleinunternehmer sind von der Ausstellungspflicht
ausgenommen. Rechnungen an Privatkunden bleiben wie bisher. Die Word-Vorlagen sind für
Privatkunden und die Übergangszeit gedacht; für E-Rechnungen braucht es eine Software,
die XRechnung oder ZUGFeRD erzeugt.

Wichtiger Hinweis
-----------------
{HINWEIS}

Updates: Käufer/innen erhalten Aktualisierungen dieser Version kostenlos über den
Download-Link aus der Kaufbestätigung.
"""


def baue(ziel: Path) -> Path:
    ziel.mkdir(parents=True, exist_ok=True)
    zip_pfad = ziel / ZIPNAME
    arbeits = ziel / "_inhalt"
    arbeits.mkdir(exist_ok=True)
    dateien: list[Path] = []
    for name, doc in _woerter().items():
        p = arbeits / name
        doc.save(p)
        dateien.append(p)
    p = arbeits / "Kalkulation.xlsx"
    _excel().save(p)
    dateien.append(p)
    p = arbeits / "LIES_MICH.txt"
    p.write_text(LIES_MICH, encoding="utf-8")
    dateien.append(p)
    with zipfile.ZipFile(zip_pfad, "w", zipfile.ZIP_DEFLATED) as z:
        for f in dateien:
            z.write(f, f"{PRODUKTNAME}/{f.name}")
    return zip_pfad


if __name__ == "__main__":
    ziel = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "dist"
    print(baue(ziel))
