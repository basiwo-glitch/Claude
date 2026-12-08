"""KI-Anfrage-Assistent: ordnet eine Kundenanfrage ein und schreibt einen Antwortentwurf.

Mit ANTHROPIC_API_KEY (oder einem `ant auth login`-Profil) wird Claude genutzt.
Ohne Zugang oder bei einem Fehler greift eine regelbasierte Auswertung, damit die
Demo nie leer bleibt und keine Kosten entstehen.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Literal

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")


class Anfrage(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kontakt: str = Field(min_length=3, max_length=200, description="E-Mail oder Telefon")
    plz: str = Field(default="", max_length=10)
    text: str = Field(min_length=5, max_length=4000)


class Auswertung(BaseModel):
    gewerk: str
    dringlichkeit: Literal["notfall", "hoch", "normal"]
    im_einzugsgebiet: bool
    zusammenfassung: str
    fehlende_infos: list[str]
    antwort_entwurf: str
    quelle: Literal["ki", "regeln"] = "regeln"


def _betrieb_kontext(betrieb: dict) -> str:
    return json.dumps(
        {k: betrieb[k] for k in ("name", "ort", "telefon", "notdienst", "leistungen", "ton", "unterschrift") if k in betrieb},
        ensure_ascii=False,
        sort_keys=True,
    )


def _im_gebiet(betrieb: dict, plz: str) -> bool:
    prefixe = betrieb.get("einzugsgebiet_plz_prefix") or []
    if not prefixe or not plz.strip():
        return True
    return any(plz.strip().startswith(p) for p in prefixe)


def regelbasiert(betrieb: dict, anfrage: Anfrage) -> Auswertung:
    text = anfrage.text.lower()
    treffer = None
    beste = 0
    for leistung in betrieb.get("leistungen", []):
        n = sum(1 for s in leistung.get("stichworte", []) if s in text)
        if n > beste:
            treffer, beste = leistung, n

    notfall = any(s in text for s in betrieb.get("notfall_stichworte", []))
    dringlichkeit = "notfall" if notfall else ("hoch" if "schnell" in text or "zeitnah" in text else "normal")
    gebiet = _im_gebiet(betrieb, anfrage.plz)
    gewerk = treffer["gewerk"] if treffer else "Unklar"
    if notfall:
        fragen = ["Genaue Adresse des Einsatzorts", "Ist die Wasser- bzw. Gaszufuhr bereits abgestellt?"]
    elif treffer:
        fragen = list(treffer.get("rueckfragen", []))
    else:
        fragen = ["Worum genau geht es (Gewerk, Raum, Gerät)?"]
    if not anfrage.plz.strip() and not notfall:
        fragen.append("In welchem Ort bzw. welcher PLZ ist der Einsatz?")

    anrede = f"Guten Tag {anfrage.name},"
    teile = [anrede + "\n\n" + f"vielen Dank für Ihre Anfrage an die {betrieb['name']}."]
    if notfall and betrieb.get("notdienst"):
        teile.append(f"Das klingt dringend. Bitte rufen Sie uns direkt unter {betrieb.get('telefon', '')} an, unser Notdienst hilft sofort weiter.")
    if not gebiet:
        teile.append("Leider liegt Ihre Postleitzahl außerhalb unseres üblichen Einsatzgebiets. Wir prüfen trotzdem, ob wir helfen können.")
    if treffer and not notfall:
        teile.append(f"Zur ersten Orientierung: {treffer['preisrahmen']}. Ein verbindliches Angebot erhalten Sie nach einer kurzen Besichtigung.")
    if fragen:
        intro = "Bitte nennen Sie uns außerdem:" if notfall else "Damit wir Ihnen schnell ein passendes Angebot machen können, beantworten Sie uns bitte noch kurz:"
        teile.append(intro + "\n" + "\n".join(f"• {f}" for f in fragen))
    teile += ["Mit freundlichen Grüßen\n" + betrieb.get("unterschrift", betrieb["name"])]

    return Auswertung(
        gewerk=gewerk,
        dringlichkeit=dringlichkeit,
        im_einzugsgebiet=gebiet,
        zusammenfassung=anfrage.text.strip()[:200],
        fehlende_infos=fragen,
        antwort_entwurf="\n\n".join(teile),
        quelle="regeln",
    )


SYSTEM = """Du bist der Anfrage-Assistent eines Handwerksbetriebs in Deutschland.
Du bekommst die Betriebsdaten als JSON und eine Kundenanfrage.
Ordne die Anfrage einem Gewerk aus den Betriebsdaten zu (sonst "Unklar"), schätze die Dringlichkeit
(notfall nur bei akuter Gefahr oder Schaden wie Rohrbruch, Gasgeruch, Heizungsausfall im Winter),
fasse sie in einem Satz zusammen und liste die Informationen, die für ein Angebot noch fehlen.
Schreibe dann einen Antwortentwurf an den Kunden im angegebenen Ton.
Regeln: Nenne nur Preise aus dem Feld preisrahmen der Betriebsdaten und bezeichne sie als unverbindlich.
Versprich keine Termine. Erfinde keine Leistungen. Bei Notfällen verweise auf die Telefonnummer.
Unterschreibe mit dem Feld unterschrift."""


def mit_ki(betrieb: dict, anfrage: Anfrage) -> Auswertung | None:
    try:
        import anthropic
    except ImportError:
        return None
    if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("KI_AKTIV") == "1"):
        return None
    try:
        client = anthropic.Anthropic(timeout=60.0)
        response = client.messages.parse(
            model=MODEL,
            max_tokens=4000,
            output_config={"effort": "low"},
            system=[{"type": "text", "text": SYSTEM + "\n\nBetriebsdaten:\n" + _betrieb_kontext(betrieb)}],
            messages=[{
                "role": "user",
                "content": f"Name: {anfrage.name}\nPLZ: {anfrage.plz or 'unbekannt'}\nAnfrage:\n{anfrage.text}",
            }],
            output_format=Auswertung,
        )
    except anthropic.APIConnectionError:
        log.warning("Claude nicht erreichbar, nutze Regeln")
        return None
    except anthropic.APIStatusError as e:
        log.warning("Claude-Fehler %s, nutze Regeln", e.status_code)
        return None
    if response.stop_reason == "refusal" or response.parsed_output is None:
        return None
    result = response.parsed_output
    result.quelle = "ki"
    # Das Einzugsgebiet prüfen wir selbst, das ist eine feste Regel.
    result.im_einzugsgebiet = _im_gebiet(betrieb, anfrage.plz)
    return result


def auswerten(betrieb: dict, anfrage: Anfrage) -> Auswertung:
    return mit_ki(betrieb, anfrage) or regelbasiert(betrieb, anfrage)
