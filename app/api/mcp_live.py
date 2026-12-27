"""LIFE//OS live connector: read-only MCP endpoint at /mcp/<LIFEOS_MCP_TOKEN>.

* Disabled (404) until LIFEOS_MCP_TOKEN (>= 24 characters) is set in .env.
  `bash deploy/setup_lifeos.sh` generates the token and prints the connector URL.
* The token in the path is the password: whoever knows the URL can read the status.
  It only reads; there is no tool that trades, switches strategies or changes settings.
* claude.ai calls it from Anthropic's cloud; the LIFE//OS page shows the result.
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func
from starlette.concurrency import run_in_threadpool

from app.lifeos_mcp import Tool, handle_body

router = APIRouter()


def _check(tok: str) -> None:
    want = os.getenv("LIFEOS_MCP_TOKEN") or ""
    if len(want) < 24 or not secrets.compare_digest(tok, want):
        raise HTTPException(404)


def trader_live(_args: dict | None = None) -> dict:
    """Live status of all paper accounts + open positions/recent trades of the main account."""
    from app.agents.risk import halt_key, kill_switch_state
    from app.api.health import system_health
    from app.api.main import balance_report, clean
    from app.config import get_settings
    from app.db import Cycle, Position, get_state, now, session_scope
    from app.engine.portfolio import TZ, account_snapshot, get_account, unrealized_pnl_eur

    st = get_settings()
    main = st.account_name
    names = [main] + [a for a in st.extra_accounts if a != main]
    accounts, open_pos, recent = [], [], []
    with session_scope() as s:
        for name in names:
            acc = get_account(s, name)
            snap = account_snapshot(s, acc)
            eq = snap["equity"]
            closed = s.query(Position).filter(Position.account == name, Position.status == "closed")
            if name == "PAPER":
                closed = closed.filter(Position.is_test.is_(False))
            n_closed = closed.count()
            wins = closed.filter(Position.pnl_eur > 0).count()
            realized = (s.query(func.coalesce(func.sum(Position.pnl_eur), 0.0))
                        .filter(Position.account == name, Position.status == "closed").scalar())
            halt = get_state(s, halt_key(name), {"active": False})
            from app.engine.costs import carry_summary

            carry = carry_summary(closed.all())
            accounts.append({
                "account": name, "main": name == main, "starting_capital": acc.starting_capital,
                "equity": eq, "cash": acc.cash, "unrealized_pnl": snap["unrealized"], "realized_pnl": realized,
                "daily_pnl": eq - acc.day_start_equity,
                "daily_pnl_pct": (eq / acc.day_start_equity - 1) * 100 if acc.day_start_equity else 0.0,
                "total_return_pct": (eq / acc.starting_capital - 1) * 100 if acc.starting_capital else 0.0,
                "drawdown_pct": (1 - eq / acc.peak_equity) * 100 if acc.peak_equity else 0.0,
                "open_positions": snap["open_positions"], "closed_trades": n_closed,
                "win_rate_pct": (wins / n_closed * 100) if n_closed else None,
                "halted": bool((halt or {}).get("active")),
                "short_carry_charged_eur": carry["charged_eur"],
                "short_carry_open_eur": round(snap.get("carry_open", 0.0), 2),
                "short_carry_past_estimate_eur": carry["past_estimate_eur"],
                "short_carry_past_trades": carry["past_trades"],
                "margin_interest_eur": round(get_state(s, f"margin_interest:{name}", {}).get("total_eur") or 0.0, 2),
            })
            if name == main:
                for p in sorted(snap["positions"], key=lambda x: x.entry_time or 0, reverse=True)[:12]:
                    open_pos.append({"symbol": p.symbol, "side": p.side, "strategy": p.strategy,
                                     "asset_class": p.asset_class, "entry_time": p.entry_time,
                                     "entry_price": p.entry_price, "last_price": p.last_price,
                                     "notional_eur": p.qty * p.entry_price * (p.fx_entry or 1),
                                     "unrealized_eur": unrealized_pnl_eur(p)})
                for p in closed.order_by(Position.exit_time.desc()).limit(8):
                    recent.append({"symbol": p.symbol, "side": p.side, "strategy": p.strategy,
                                   "exit_time": p.exit_time, "pnl_eur": p.pnl_eur, "pnl_pct": p.pnl_pct,
                                   "r_multiple": p.r_multiple, "exit_reason": p.exit_reason})
        last = (s.query(Cycle).filter(Cycle.account == main, Cycle.status == "ok")
                .order_by(Cycle.id.desc()).first())
        ks = kill_switch_state(s)
    daily = balance_report(main)["daily"][:30]
    curve = [{"date": r["period"], "equity": r["end"], "pnl": r["pnl"]} for r in reversed(daily)]
    health = system_health()
    return clean({
        "source": "AI Trader", "generated_at": now(),
        "generated_at_local": datetime.fromtimestamp(now(), TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "currency": "EUR", "paper_only": True, "live_trading": False,
        "data_mode": st.data_mode, "synthetic_data": st.is_synthetic,
        "health": health.get("overall"),
        "components": [{"name": c.get("name"), "status": c.get("status")} for c in health.get("components", [])],
        "kill_switch": bool((ks or {}).get("active")) if isinstance(ks, dict) else bool(ks),
        "last_cycle_at": last.finished_at if last else None,
        "accounts": accounts, "open_positions": open_pos, "recent_trades": recent, "equity_curve": curve,
        "real_money_readiness": _readiness(),
    })


def _readiness() -> dict | None:
    from app.db import get_state, session_scope

    try:
        with session_scope() as s:
            r = get_state(s, "readiness", {})
        if not r.get("checks"):
            return None
        return {"ready": r.get("ready"), "green": r.get("green"), "total": r.get("total"),
                "checks": [{"label": c["label"], "status": c["status"], "value": c["value"], "target": c["target"]}
                           for c in r["checks"]]}
    except Exception:  # noqa: BLE001
        return None


_QR_COOKIE: dict = {"v": None}


def _qr_password() -> str:
    import base64

    b64 = os.getenv("QUOTEN_PASSWORD_B64", "")
    try:
        return base64.b64decode(b64).decode() if b64 else ""
    except Exception:
        return ""


def _qr_get(path: str):
    """GET a Quotenradar API path on localhost, logging in with the site password when needed."""
    import requests

    base = (os.getenv("QUOTEN_URL") or "http://127.0.0.1:8095").rstrip("/")
    for attempt in range(2):
        headers = {"Cookie": f"qr={_QR_COOKIE['v']}"} if _QR_COOKIE["v"] else {}
        r = requests.get(base + path, headers=headers, timeout=10)
        if r.status_code == 401 and attempt == 0:
            pw = _qr_password()
            if not pw:
                raise RuntimeError("Quotenradar verlangt ein Passwort, QUOTEN_PASSWORD_B64 fehlt")
            lr = requests.post(base + "/login", data={"pw": pw}, allow_redirects=False, timeout=10)
            m = None
            for c in lr.headers.get("Set-Cookie", "").split(","):
                c = c.strip()
                if c.startswith("qr="):
                    m = c[3:].split(";", 1)[0]
            if lr.status_code != 303 or not m:
                raise RuntimeError("Anmeldung bei Quotenradar fehlgeschlagen (Passwort geändert?)")
            _QR_COOKIE["v"] = m
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("Quotenradar nicht erreichbar")


def _pct(a, b):
    return round(a / b * 100, 1) if b else None


def quoten_live(_args: dict | None = None) -> dict:
    """Live status of Quotenradar (read-only): balance sheet, tips of the day, best upcoming tips."""
    import time as _t

    st = _qr_get("/api/stats")
    d = _qr_get("/api/data")
    now = _t.time()
    tot = st.get("total") or {}
    picks = st.get("picks") or {}
    book = {k: {"name": v.get("name"), "n": v.get("n"), "won": v.get("won"), "hit_pct": _pct(v.get("won", 0), v.get("n", 0)),
                "expected_pct": _pct(v.get("expected", 0), v.get("n", 0)), "profit_eur": v.get("profit"), "open": v.get("open")}
            for k, v in picks.items() if isinstance(v, dict) and k in ("safe", "value", "kombi")}
    games = d.get("games") or []
    up = [g for g in games if (g.get("t") or 0) > now]
    flat = [(t, g) for g in up for t in g.get("tips", [])]
    value = [(t, g) for t, g in flat if t.get("ev") is not None and not t.get("chk") and t["ev"] >= 0.02]
    top = sorted(flat, key=lambda x: -x[0].get("p", 0))[:8]

    def tipv(t, g):
        return {"label": t.get("label"), "game": f'{g.get("home")} – {g.get("away")}', "league": g.get("league"),
                "sport": g.get("sportName"), "t": g.get("t"), "p": t.get("p"), "price": t.get("price"), "book": t.get("book"),
                "ev": t.get("ev")}

    today = d.get("today") or {}
    tp = []
    for p in today.get("picks") or []:
        if p.get("pf") == "kombi":
            tp.append({"pf": "kombi", "label": "Kombi aus den Top 3", "p": p.get("p"), "price": p.get("price"),
                       "status": p.get("status"), "legs": len(p.get("legs") or [])})
        else:
            tp.append({"pf": p.get("pf"), "label": p.get("label"), "game": f'{p.get("home")} – {p.get("away")}',
                       "league": p.get("league"), "t": p.get("t"), "p": p.get("p"), "price": p.get("price"),
                       "book": p.get("book"), "status": p.get("status"), "result": p.get("result")})
    return {
        "source": "Quotenradar", "generated": d.get("generated"), "next_update": d.get("next"),
        "loading": bool(d.get("loading")), "notes": d.get("notes") or [],
        "games_upcoming": len(up), "sports": sorted({g.get("sportName") for g in up if g.get("sportName")}),
        "balance": {"n": tot.get("n", 0), "won": tot.get("won", 0), "hit_pct": _pct(tot.get("won", 0), tot.get("n", 0)),
                    "expected_pct": _pct(tot.get("expected", 0), tot.get("n", 0)), "open": st.get("open", 0),
                    "profit_1eur_units": tot.get("profit"), "priced": tot.get("priced")},
        "virtual_book": book,
        "virtual_book_total_eur": round(sum((v.get("profit_eur") or 0) for v in book.values()), 2),
        "versus": st.get("versus"),
        "sports_balance": [{"name": x.get("name"), "n": x.get("n"), "hit_pct": _pct(x.get("won", 0), x.get("n", 0))}
                           for x in st.get("sports") or [] if x.get("n")],
        "today": {"day": today.get("day"), "picks": tp},
        "value_tips_now": len(value),
        "top_tips": [tipv(t, g) for t, g in top],
        "best_value": [tipv(t, g) for t, g in sorted(value, key=lambda x: -x[0]["ev"])[:5]],
        "recent": [{k: x.get(k) for k in ("label", "home", "away", "status", "result", "p")} for x in (st.get("recent") or [])[:8]],
    }


def lifeos_overview(_args: dict | None = None) -> dict:
    """Read-only overview of the user's LIFE//OS app (tasks, calendar, school, training, habits, goals, projects)."""
    import requests

    url = (os.getenv("LIFEOS_APP_URL") or "http://127.0.0.1:8097").rstrip("/")
    r = requests.get(url + "/api/internal/overview", headers={"X-Internal-Token": os.getenv("LIFEOS_INTERNAL_TOKEN", "")},
                     timeout=10)
    r.raise_for_status()
    return r.json()


def _lifeos_get(path: str, params: dict) -> dict:
    import requests

    url = (os.getenv("LIFEOS_APP_URL") or "http://127.0.0.1:8097").rstrip("/")
    r = requests.get(url + path, params=params, headers={"X-Internal-Token": os.getenv("LIFEOS_INTERNAL_TOKEN", "")}, timeout=20)
    r.raise_for_status()
    return r.json()


def lifeos_notes(args: dict | None = None) -> dict:
    """List the user's uploaded class notes (Mitschriften) with filters."""
    a = args or {}
    params = {k: str(a[k]) for k in ("subject", "since", "until", "limit") if a.get(k)}
    if a.get("query"):
        params["q"] = str(a["query"])
    return _lifeos_get("/api/internal/notes", params)


def lifeos_note_pages(args: dict | None = None) -> dict:
    """Return the photographed pages of the given notes as images (downscaled), max 12 per call."""
    a = args or {}
    ids = a.get("ids") or []
    if isinstance(ids, str):
        ids = [x.strip() for x in ids.split(",") if x.strip()]
    if not ids:
        raise ValueError("ids fehlt – erst lifeos_notes aufrufen und deren id-Werte übergeben")
    res = _lifeos_get("/api/internal/pages", {"ids": ",".join(str(i) for i in ids[:20]), "max": int(a.get("max_pages") or 8)})
    content = []
    for d in res.get("docs", []):
        content.append({"type": "text", "text": f"--- {d.get('subject')} · {d.get('date')}"
                        + (f" · {d.get('topic')}" if d.get("topic") else "") + (f" · {d.get('title')}" if d.get("title") else "")
                        + (f"\nNotiz: {d.get('text')}" if d.get("text") else "") + f" ({len(d.get('images') or [])} Seiten)"})
        for im in d.pop("images", []) or []:
            content.append({"type": "image", "data": im["b64"], "mimeType": im["mime"]})
    return {"docs": res.get("docs", []), "images": res.get("images", 0), "_content": content}


def _lifeos_add(kind: str, item: dict) -> dict:
    import requests

    url = (os.getenv("LIFEOS_APP_URL") or "http://127.0.0.1:8097").rstrip("/")
    r = requests.post(url + "/api/internal/add", json={"kind": kind, "item": item},
                      headers={"X-Internal-Token": os.getenv("LIFEOS_INTERNAL_TOKEN", "")}, timeout=20)
    j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not r.ok or not j.get("ok"):
        raise ValueError(j.get("error") or f"LIFE//OS antwortet mit {r.status_code}")
    j.pop("ok", None)
    return j


def _adder(kind: str):
    return lambda args=None: _lifeos_add(kind, dict(args or {}))


_S = {"type": "string"}
LIFEOS_WRITE_TOOLS = [
    ("lifeos_add_exam", "LIFE//OS – Klausur eintragen", "exam",
     "Trägt eine Prüfung/Klausur in LIFE//OS ein (gibt es am selben Tag im selben Fach schon eine, werden nur neue Themen "
     "ergänzt). autoplan=true lässt die App beim nächsten Öffnen automatisch einen Lernplan (Lerneinheiten nach Schulschluss, "
     "Wiederholungen, Generalprobe) erstellen.",
     {"subject": {**_S, "description": "Fach, z. B. Mathe"}, "date": {**_S, "description": "YYYY-MM-DD"},
      "title": {**_S, "description": "z. B. Mathe-Klausur Analysis"}, "time": {**_S, "description": "HH:MM, optional"},
      "kind": {**_S, "description": "Klausur, Test, Mündlich, Referat, Abitur"},
      "topics": {"type": "array", "items": _S, "description": "Klausurthemen"},
      "autoplan": {"type": "boolean", "description": "Lernplan automatisch erstellen (Standard true)"}}, ["subject", "date"]),
    ("lifeos_add_homework", "LIFE//OS – Hausaufgabe eintragen", "homework",
     "Trägt eine Hausaufgabe für ein Fach ein (mit Fälligkeitsdatum, optional Uhrzeit für eine Push-Erinnerung).",
     {"subject": _S, "title": _S, "due": {**_S, "description": "YYYY-MM-DD"}, "time": {**_S, "description": "HH:MM optional"},
      "priority": {**_S, "description": "hoch, mittel oder niedrig"}, "minutes": {"type": "integer"}, "notes": _S}, ["subject", "title", "due"]),
    ("lifeos_add_task", "LIFE//OS – Aufgabe eintragen", "task",
     "Trägt eine allgemeine Aufgabe/To-do ein (ohne Fach; area: life, fitness, finance, projects, growth).",
     {"title": _S, "due": {**_S, "description": "YYYY-MM-DD"}, "time": _S, "area": _S, "priority": _S, "notes": _S}, ["title"]),
    ("lifeos_add_event", "LIFE//OS – Termin eintragen", "event",
     "Trägt einen Termin ein (erscheint im Kalender-Abo, Push-Erinnerung vor Beginn).",
     {"title": _S, "date": {**_S, "description": "YYYY-MM-DD"}, "time": {**_S, "description": "HH:MM"}, "end": _S,
      "location": _S, "remind_minutes": {"type": "integer", "description": "Minuten vorher, -1 = keine"}}, ["title", "date"]),
    ("lifeos_add_grade", "LIFE//OS – Note eintragen", "grade",
     "Trägt eine Note ein. value in Oberstufen-Punkten 0–15 (bzw. Note 1–6, falls die App auf Noten steht).",
     {"subject": _S, "value": {"type": "number"}, "type": {**_S, "description": "Klausur, Test, Mündlich, Referat, Sonstiges"},
      "date": {**_S, "description": "YYYY-MM-DD"}, "weight": {"type": "number", "description": "Gewichtung, Standard 1"}, "note": _S},
     ["subject", "value"]),
    ("lifeos_add_flashcards", "LIFE//OS – Karteikarten speichern", "flashcards",
     "Speichert Karteikarten (Frage/Antwort) für ein Fach in einem Stapel. Die App fragt sie mit Spaced Repetition ab. "
     "Ideal nach lifeos_note_pages: kurze, eindeutige Fragen, Antworten knapp, Formeln als Text. Max. 80 pro Aufruf; "
     "Duplikate werden übersprungen.",
     {"subject": _S, "deck": {**_S, "description": "Stapel/Thema, z. B. Binomialverteilung"},
      "cards": {"type": "array", "items": {"type": "object", "properties": {"q": _S, "a": _S}, "required": ["q", "a"]}},
      "note_id": {**_S, "description": "optional: id der Mitschrift, aus der die Karten stammen"}}, ["subject", "deck", "cards"]),
    ("lifeos_add_project", "LIFE//OS – Projekt anlegen", "project",
     "Legt ein Projekt in LIFE//OS an (erscheint in der Projekt-Kommandozentrale). Gibt es schon eins mit genau diesem Namen, "
     "werden nur die übergebenen Felder aktualisiert. no_server=true, wenn das Projekt nicht dauerhaft auf einem Server läuft.",
     {"name": _S, "description": _S, "url": {**_S, "description": "Website oder Repo, https://…"},
      "status": {**_S, "description": "active, idea, paused oder done (Standard active)"},
      "color": {**_S, "description": "#rrggbb, optional"}, "no_server": {"type": "boolean"}}, ["name"]),
    ("lifeos_project_log", "LIFE//OS – Projekt-Logbuch", "project_log",
     "Schreibt einen Eintrag ins Logbuch eines Projekts (was gemacht wurde, z. B. nach einer Coding-Session). "
     "project = Name oder Teil davon. Zählt als Aktivität in der Kommandozentrale.",
     {"project": _S, "text": {**_S, "description": "kurz, max. 300 Zeichen"}, "date": {**_S, "description": "YYYY-MM-DD, Standard heute"}},
     ["project", "text"]),
    ("lifeos_add_milestone", "LIFE//OS – Meilenstein", "milestone",
     "Fügt einem Projekt einen Meilenstein hinzu (optional mit Fälligkeit) oder hakt einen bestehenden ab (done=true, Titel exakt).",
     {"project": _S, "title": _S, "due": {**_S, "description": "YYYY-MM-DD, optional"}, "done": {"type": "boolean"}},
     ["project", "title"]),
    ("lifeos_complete_task", "LIFE//OS – Aufgabe abhaken", "complete_task",
     "Hakt eine offene Aufgabe/Hausaufgabe ab – per id (aus lifeos_overview) oder eindeutigem Titel-Stück.",
     {"id": _S, "title": _S}, []),
]


def _tools() -> list[Tool]:
    tools = [Tool("trader_live_status", "AI Trader – Live-Stand",
                  "Live-Stand des Paper-Trading-Systems (nur virtuelles Geld): Kontostände aller Paper-Konten, "
                  "Tages- und Gesamtergebnis, Drawdown, offene Positionen, letzte Trades, Equity-Verlauf der "
                  "letzten 30 Tage und Systemzustand. Nur lesend.", trader_live)]
    if os.getenv("QUOTEN_URL"):
        tools.append(Tool("quoten_live_status", "Quotenradar – Live-Stand",
                          "Live-Stand der eigenen Sport-Prognose-Seite Quotenradar: Bilanz und Trefferquote aller "
                          "ausgewerteten Tipps, virtuelles Buch der Tipps des Tages, heutige Tipps mit Status, "
                          "wahrscheinlichste und lohnende kommende Tipps. Nur lesend.", quoten_live))
    if os.getenv("LIFEOS_INTERNAL_TOKEN"):
        tools.append(Tool("lifeos_overview", "LIFE//OS – persönliche Übersicht",
                          "Aktuelle persönliche Daten aus der LIFE//OS-App des Nutzers: offene Aufgaben und Hausaufgaben, "
                          "Termine der nächsten 21 Tage, anstehende Prüfungen mit offenen Themen, Notenschnitt je Fach, "
                          "Stundenplan, Trainingspläne und Workouts der letzten 14 Tage, Gewohnheiten der letzten 7 Tage, "
                          "Ziele und Projekte. Für Wochenplanung, Prioritäten und Fortschritts-Fragen nutzen. Nur lesend.",
                          lifeos_overview))
        tools.append(Tool("lifeos_notes", "LIFE//OS – Mitschriften finden",
                          "Listet die hochgeladenen Unterrichts-Mitschriften des Nutzers (Fotos/PDFs pro Fach und Tag) mit "
                          "Datum, Fach, Thema und Seitenzahl. Filter: subject (Fachname, z. B. 'Mathe'), since/until "
                          "(YYYY-MM-DD), query (Suchtext in Titel/Thema/Notiz). Für Klausurvorbereitung: erst die "
                          "Prüfung über lifeos_overview finden, dann hier die Mitschriften seit der letzten Klausur holen "
                          "und mit lifeos_note_pages ansehen. Nur lesend.", lifeos_notes,
                          {"type": "object", "properties": {
                              "subject": {"type": "string", "description": "Fachname, z. B. Mathe, Physik, Deutsch"},
                              "since": {"type": "string", "description": "frühestes Datum YYYY-MM-DD"},
                              "until": {"type": "string", "description": "spätestes Datum YYYY-MM-DD"},
                              "query": {"type": "string", "description": "Suchtext in Titel, Thema oder Notiz"},
                              "limit": {"type": "integer", "description": "max. Anzahl (Standard 40)"}},
                           "additionalProperties": False}))
        tools.append(Tool("lifeos_note_pages", "LIFE//OS – Mitschriften ansehen",
                          "Liefert die Seiten ausgewählter Mitschriften als Bilder (handschriftliche Hefteinträge, "
                          "Arbeitsblätter, Tafelbilder), damit du sie lesen, zusammenfassen und daraus Lernzettel, "
                          "Karteikarten oder Übungsaufgaben machen kannst. ids = id-Werte aus lifeos_notes. Höchstens 12 "
                          "Seiten pro Aufruf – bei mehr in mehreren Aufrufen holen. Nur lesend.", lifeos_note_pages,
                          {"type": "object", "properties": {
                              "ids": {"type": "array", "items": {"type": "string"}, "description": "id-Werte aus lifeos_notes"},
                              "max_pages": {"type": "integer", "description": "max. Seiten in diesem Aufruf (1–12, Standard 8)"}},
                           "required": ["ids"], "additionalProperties": False}))
        for name, title, kind, desc, props, req in LIFEOS_WRITE_TOOLS:
            fn = _adder(kind)
            if kind == "exam":
                fn = (lambda f: lambda args=None: f({"autoplan": True, **(args or {})}))(fn)
            tools.append(Tool(name, title, desc + " Schreibt in LIFE//OS.", fn,
                              {"type": "object", "properties": props, "required": req, "additionalProperties": False}, writes=True))
    return tools


@router.post("/mcp/{tok}")
async def mcp_post(tok: str, request: Request):
    _check(tok)
    try:
        body = json.loads(await request.body() or b"null")
    except ValueError:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                            status_code=400)
    status, out = await run_in_threadpool(handle_body, body, _tools())
    if out is None:
        return Response(status_code=status)
    return JSONResponse(out, status_code=status, headers={"Cache-Control": "no-store"})


@router.get("/mcp/{tok}")
def mcp_get(tok: str):
    _check(tok)  # no server-initiated stream; clients fall back to plain POST
    return Response(status_code=405, headers={"Allow": "POST"})


@router.delete("/mcp/{tok}")
def mcp_delete(tok: str):
    _check(tok)
    return Response(status_code=405, headers={"Allow": "POST"})
