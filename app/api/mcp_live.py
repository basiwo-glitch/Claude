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


def quoten_live(_args: dict | None = None) -> dict:
    """Optional: pass through the JSON status of another local service (e.g. Quotenradar).

    QUOTEN_STATUS_URL=http://127.0.0.1:PORT/... (+ optional QUOTEN_STATUS_USER / QUOTEN_STATUS_PASSWORD)."""
    import requests

    url = os.getenv("QUOTEN_STATUS_URL")
    auth = (os.getenv("QUOTEN_STATUS_USER", ""), os.getenv("QUOTEN_STATUS_PASSWORD", "")) \
        if os.getenv("QUOTEN_STATUS_PASSWORD") else None
    r = requests.get(url, auth=auth, timeout=8)
    r.raise_for_status()
    data = r.json()
    return {"source": "Quotenradar", "data": data}


def _tools() -> list[Tool]:
    tools = [Tool("trader_live_status", "AI Trader – Live-Stand",
                  "Live-Stand des Paper-Trading-Systems (nur virtuelles Geld): Kontostände aller Paper-Konten, "
                  "Tages- und Gesamtergebnis, Drawdown, offene Positionen, letzte Trades, Equity-Verlauf der "
                  "letzten 30 Tage und Systemzustand. Nur lesend.", trader_live)]
    if os.getenv("QUOTEN_STATUS_URL"):
        tools.append(Tool("quoten_live_status", "Quotenradar – Live-Stand",
                          "Aktueller Stand der Sportwetten-Seite Quotenradar (Bilanz, offene Tipps). Nur lesend.",
                          quoten_live))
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
