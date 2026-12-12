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
    })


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
