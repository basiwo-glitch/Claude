"""Auftragsassistent: Website + KI-Anfrage-Assistent für Handwerksbetriebe.

Start:  uvicorn auftragsassistent.app:app --reload
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .assistent import Anfrage, Auswertung, auswerten

log = logging.getLogger(__name__)
BASIS = Path(__file__).parent
STATIC = BASIS / "static"
BETRIEBE = Path(os.getenv("BETRIEBE_DIR", BASIS / "betriebe"))
DB_PFAD = Path(os.getenv("DB_PFAD", BASIS / "daten.sqlite3"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")
LIMIT_PRO_STUNDE = int(os.getenv("LIMIT_PRO_STUNDE", "20"))

app = FastAPI(title="Auftragsassistent", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------- Speicher ----------

def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PFAD)
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY, zeit REAL, name TEXT, firma TEXT, email TEXT,
            telefon TEXT, branche TEXT, nachricht TEXT
        );
        CREATE TABLE IF NOT EXISTS anfragen (
            id INTEGER PRIMARY KEY, zeit REAL, betrieb TEXT, name TEXT, kontakt TEXT,
            plz TEXT, text TEXT, auswertung TEXT
        );
        """
    )
    return con


def betrieb_laden(betrieb_id: str) -> dict:
    if not re.fullmatch(r"[a-z0-9-]{1,40}", betrieb_id):
        raise HTTPException(404, "Betrieb unbekannt")
    pfad = BETRIEBE / f"{betrieb_id}.json"
    if not pfad.is_file():
        raise HTTPException(404, "Betrieb unbekannt")
    return json.loads(pfad.read_text(encoding="utf-8"))


def benachrichtigen(titel: str, text: str, prioritaet: str = "default", topics: list[str] | None = None) -> None:
    """Push über ntfy.sh an das eigene Topic und optional an Topics der Betriebe."""
    for topic in dict.fromkeys(t for t in [NTFY_TOPIC, *(topics or [])] if t):
        try:
            requests.post(
                f"https://ntfy.sh/{topic}",
                data=text.encode("utf-8"),
                headers={"Title": titel.encode("utf-8"), "Priority": prioritaet},
                timeout=5,
            )
        except Exception:  # Benachrichtigung darf eine Anfrage nie scheitern lassen
            log.warning("ntfy-Benachrichtigung fehlgeschlagen", exc_info=True)


# ---------- Schutz gegen Missbrauch (KI-Kosten) ----------

_aufrufe: dict[str, deque] = defaultdict(deque)


def drosseln(request: Request) -> None:
    ip = request.client.host if request.client else "?"
    jetzt = time.time()
    q = _aufrufe[ip]
    while q and jetzt - q[0] > 3600:
        q.popleft()
    if len(q) >= LIMIT_PRO_STUNDE:
        raise HTTPException(429, "Zu viele Anfragen. Bitte später erneut versuchen.")
    q.append(jetzt)


# ---------- Seiten ----------

@app.get("/", include_in_schema=False)
def startseite():
    return FileResponse(STATIC / "index.html")


@app.get("/demo", include_in_schema=False)
def demo():
    return FileResponse(STATIC / "demo.html")


def rechtstext(datei: str) -> str:
    """Füllt Impressum/Datenschutz aus Umgebungsvariablen, damit persönliche Daten nicht im Repo liegen."""
    from html import escape
    fehlt = "[nicht eingetragen]"
    anschrift = os.getenv("IMPRESSUM_ANSCHRIFT", "")
    zeilen = [z.strip() for z in anschrift.split("|") if z.strip()]
    ust_id = os.getenv("IMPRESSUM_UST_ID", "").strip()
    klein = os.getenv("IMPRESSUM_KLEINUNTERNEHMER", "").strip().lower() in ("1", "ja", "true")
    if ust_id:
        ust = "Umsatzsteuer-Identifikationsnummer gemäß § 27a UStG: " + escape(ust_id)
    elif klein:
        ust = "Kleinunternehmer gemäß § 19 UStG, es wird keine Umsatzsteuer ausgewiesen."
    else:
        ust = ""
    werte = {
        "NAME": escape(os.getenv("IMPRESSUM_NAME", "")) or fehlt,
        "ANSCHRIFT": "<br>".join(escape(z) for z in zeilen) or fehlt,
        "ANSCHRIFT_EINZEILIG": ", ".join(escape(z) for z in zeilen) or fehlt,
        "EMAIL": escape(os.getenv("IMPRESSUM_EMAIL", "")) or fehlt,
        "TELEFON": escape(os.getenv("IMPRESSUM_TELEFON", "")) or fehlt,
        "UST": ust,
        "HOSTER": escape(os.getenv("IMPRESSUM_HOSTER", "")) or "Die Website wird bei einem Hoster in der EU betrieben",
        "STAND": escape(os.getenv("DATENSCHUTZ_STAND", "Dezember 2026")),
    }
    html = (STATIC / datei).read_text(encoding="utf-8")
    for k, v in werte.items():
        html = html.replace("{{" + k + "}}", v)
    return html


@app.get("/impressum", include_in_schema=False, response_class=HTMLResponse)
def impressum():
    return rechtstext("impressum.html")


@app.get("/datenschutz", include_in_schema=False, response_class=HTMLResponse)
def datenschutz():
    return rechtstext("datenschutz.html")


@app.get("/formular/{betrieb_id}", include_in_schema=False, response_class=HTMLResponse)
def formular(betrieb_id: str):
    """Anfrageformular, das ein Kunde per iframe auf seiner eigenen Website einbindet."""
    betrieb = betrieb_laden(betrieb_id)
    html = (STATIC / "formular.html").read_text(encoding="utf-8")
    from html import escape
    return html.replace("{{BETRIEB_NAME}}", escape(betrieb["name"])).replace("{{BETRIEB_ID}}", escape(betrieb_id))


@app.get("/health")
def health():
    return {"ok": True}


# ---------- API ----------

class Lead(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    firma: str = Field(default="", max_length=160)
    email: str = Field(min_length=3, max_length=200)
    telefon: str = Field(default="", max_length=60)
    branche: str = Field(default="", max_length=80)
    nachricht: str = Field(default="", max_length=3000)
    website: str = Field(default="", max_length=200, description="Honeypot, muss leer bleiben")


@app.post("/api/kontakt")
def kontakt(lead: Lead, request: Request):
    drosseln(request)
    if lead.website:  # Spam-Bot
        return {"ok": True}
    with db() as con:
        con.execute(
            "INSERT INTO leads (zeit, name, firma, email, telefon, branche, nachricht) VALUES (?,?,?,?,?,?,?)",
            (time.time(), lead.name, lead.firma, lead.email, lead.telefon, lead.branche, lead.nachricht),
        )
    benachrichtigen("Neuer Interessent", f"{lead.name} ({lead.firma or 'ohne Firma'}), {lead.email} {lead.telefon}\n{lead.nachricht}", "high")
    return {"ok": True}


@app.post("/api/anfrage/{betrieb_id}", response_model=Auswertung)
def anfrage(betrieb_id: str, anfrage: Anfrage, request: Request):
    betrieb = betrieb_laden(betrieb_id)
    drosseln(request)
    ergebnis = auswerten(betrieb, anfrage)
    with db() as con:
        con.execute(
            "INSERT INTO anfragen (zeit, betrieb, name, kontakt, plz, text, auswertung) VALUES (?,?,?,?,?,?,?)",
            (time.time(), betrieb_id, anfrage.name, anfrage.kontakt, anfrage.plz, anfrage.text, ergebnis.model_dump_json()),
        )
    prio = "urgent" if ergebnis.dringlichkeit == "notfall" else "default"
    benachrichtigen(f"[{betrieb['name']}] {ergebnis.gewerk}, {ergebnis.dringlichkeit}", f"{anfrage.name}, {anfrage.kontakt}\n{ergebnis.zusammenfassung}", prio,
                    topics=[str(betrieb.get("ntfy_topic", ""))])
    return ergebnis


def zugang_ok(betrieb: dict, token: str) -> bool:
    """Admin-Token sieht alles, das Token aus der Betriebs-JSON nur diesen Betrieb."""
    gueltig = [t for t in (ADMIN_TOKEN, str(betrieb.get("token", ""))) if len(t) >= 16]
    return any(secrets.compare_digest(token, t) for t in gueltig)


@app.get("/admin/{betrieb_id}", include_in_schema=False)
def admin(betrieb_id: str):
    betrieb_laden(betrieb_id)
    return FileResponse(STATIC / "admin.html", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@app.get("/api/anfragen/{betrieb_id}")
def anfragen_liste(betrieb_id: str, token: str = ""):
    betrieb = betrieb_laden(betrieb_id)
    if not zugang_ok(betrieb, token):
        raise HTTPException(401, "Token fehlt oder falsch")
    with db() as con:
        zeilen = con.execute(
            "SELECT * FROM anfragen WHERE betrieb = ? ORDER BY zeit DESC LIMIT 200", (betrieb_id,)
        ).fetchall()
    return [dict(z) | {"auswertung": json.loads(z["auswertung"])} for z in zeilen]
