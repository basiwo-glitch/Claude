"""Echtgeld-Ampel: measurable conditions that must ALL hold before real money is even considered.

It only evaluates and reports. It never switches real trading on; that stays a manual decision
(LIVE_TRADING + broker keys + explicit confirmation), exactly as before.
"""
from __future__ import annotations

import math
import os

import numpy as np

from app.config import get_settings
from app.db import EquitySnapshot, Position, get_state, now, session_scope, set_state

MIN_DAYS = 90
MIN_TRADES = 200
MIN_EXPECTANCY_R = 0.10
MAX_DD_PCT = 15.0
TOP_N_REMOVED = 5
BULL_RISE_PCT = 15.0      # a 30-day window in which BTC rose at least this much ...
BULL_WINDOW_DAYS = 30
BULL_MAX_LOSS_PCT = 2.0   # ... and the account did not lose more than this in that window


def _btc_bull_windows(btc: list[tuple[float, float]], since: float) -> list[tuple[float, float, float]]:
    """(start_ts, end_ts, rise %) of 30-day windows after `since` in which BTC rose >= BULL_RISE_PCT."""
    pts = [(t, c) for t, c in btc if t >= since - 86400]
    out = []
    for i, (t0, c0) in enumerate(pts):
        for t1, c1 in pts[i + 1:]:
            if t1 - t0 > BULL_WINDOW_DAYS * 86400:
                break
            rise = (c1 / c0 - 1) * 100
            if rise >= BULL_RISE_PCT:
                out.append((t0, t1, rise))
                break
    return out


def _equity_at(snaps: list[tuple[float, float]], ts: float) -> float | None:
    before = [e for t, e in snaps if t <= ts]
    return before[-1] if before else (snaps[0][1] if snaps else None)


def evaluate(btc_daily: list[tuple[float, float]] | None = None, account: str | None = None) -> dict:
    st = get_settings()
    account = account or st.account_name
    from app.strategies import active_rules

    rules = active_rules()
    names = None if rules is None else {r.split(":")[0] for r in rules}
    with session_scope() as s:
        q = s.query(Position).filter(Position.account == account, Position.is_test.is_(False))
        if names is not None:  # only the rules that would trade real money count as evidence
            q = q.filter(Position.strategy.in_(names))
        every = q.order_by(Position.entry_time).all()
        trades = sorted((p for p in every if p.status == "closed"), key=lambda p: p.exit_time or 0)
        pnl = [p.pnl_eur or 0.0 for p in trades]
        rs = [p.r_multiple for p in trades if p.r_multiple is not None]
        first = min([p.entry_time for p in every if p.entry_time] or [now()])
        snaps = [(t, e) for t, e in s.query(EquitySnapshot.ts, EquitySnapshot.equity)
                 .filter(EquitySnapshot.account == account, EquitySnapshot.ts >= first - 3600)
                 .order_by(EquitySnapshot.ts).all()]
    checks = []

    def add(key, label, ok, value, target, progress=None, pending=False):
        checks.append({"key": key, "label": label, "status": "green" if ok else ("yellow" if pending else "red"),
                       "value": value, "target": target,
                       "progress": None if progress is None else round(max(0.0, min(1.0, progress)), 3)})

    days = (now() - first) / 86400 if every else 0.0
    add("days", "Laufzeit Paper-Trading", days >= MIN_DAYS, f"{days:.0f} Tage", f"≥ {MIN_DAYS} Tage",
        days / MIN_DAYS, pending=True)
    n = len(trades)
    add("trades", "Abgeschlossene Trades", n >= MIN_TRADES, f"{n}", f"≥ {MIN_TRADES}", n / MIN_TRADES, pending=True)

    if len(rs) >= 2:
        mean = float(np.mean(rs))
        lo = mean - 1.96 * float(np.std(rs, ddof=1)) / math.sqrt(len(rs))
    else:
        mean = lo = float("nan")
    ok_e = len(rs) >= 30 and mean >= MIN_EXPECTANCY_R and lo > 0
    add("expectancy", "Ø Gewinn pro Trade nach allen Kosten",
        ok_e, "–" if math.isnan(mean) else f"{mean:+.2f} R (untere Grenze {lo:+.2f} R)",
        f"≥ +{MIN_EXPECTANCY_R:.2f} R und untere 95-%-Grenze > 0",
        pending=n < MIN_TRADES and not ok_e)

    rest = sorted(pnl, reverse=True)[TOP_N_REMOVED:]
    ok_o = n > TOP_N_REMOVED and sum(rest) > 0
    add("outliers", f"Gewinn ohne die {TOP_N_REMOVED} besten Trades", ok_o,
        f"{sum(rest):+,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".") if n > TOP_N_REMOVED else "–",
        "> 0 €", pending=n < MIN_TRADES and not ok_o)

    if snaps:
        eq = np.array([e for _, e in snaps])
        peak = np.maximum.accumulate(eq)
        dd = float(np.max((peak - eq) / peak * 100))
    else:
        dd = 0.0
    add("drawdown", "Größter Rückgang vom Höchststand", dd < MAX_DD_PCT, f"{dd:.1f} %", f"< {MAX_DD_PCT:.0f} %")

    if btc_daily:
        wins = _btc_bull_windows(btc_daily, first)
        survived = []
        for t0, t1, rise in wins:
            e0, e1 = _equity_at(snaps, t0), _equity_at(snaps, t1)
            if e0 and e1:
                survived.append(((e1 / e0 - 1) * 100, rise))
        if not wins:
            add("bull", "Steigenden Krypto-Markt überstanden", False, "noch keine Phase mit BTC +15 % in 30 Tagen",
                f"in einer solchen Phase max. −{BULL_MAX_LOSS_PCT:.0f} %", pending=True)
        else:
            worst = min(x[0] for x in survived) if survived else None
            ok_b = worst is not None and worst >= -BULL_MAX_LOSS_PCT
            add("bull", "Steigenden Krypto-Markt überstanden", ok_b,
                f"{len(wins)} Phase(n), Konto schlechtestens {worst:+.1f} %" if worst is not None else "–",
                f"max. −{BULL_MAX_LOSS_PCT:.0f} % in der Phase")
    else:
        add("bull", "Steigenden Krypto-Markt überstanden", False, "BTC-Daten fehlen", "", pending=True)

    broker = os.getenv("LIVE_BROKER_VERIFIED", "").lower() in ("1", "true", "yes", "ja")
    add("broker", "Broker mit API für Krypto-Shorts geprüft (Testumgebung)", broker,
        "geprüft" if broker else "offen (Kraken Futures EU: Anbindung + Demo-Test fehlt)",
        "Testorders im Demo-Konto erfolgreich", pending=True)

    green = sum(c["status"] == "green" for c in checks)
    return {"at": now(), "account": account, "ready": green == len(checks), "green": green,
            "total": len(checks), "checks": checks,
            "note": "Nur Bewertung: Echtgeld wird nie automatisch eingeschaltet."}


def run(md=None) -> dict | None:
    """Hourly from the worker: refresh the evaluation, push once when everything turns green.
    Returns None when the last evaluation is still fresh."""
    from app import notify

    with session_scope() as s:
        old = get_state(s, "readiness", {})
    if old.get("at") and now() - old["at"] < 3600:
        return None
    btc = None
    try:
        if md is None:
            from app.data.hub import build_market_data

            md = build_market_data()
        sym = "SYNUSDT" if md.synthetic else "BTCUSDT"
        c = md.provider_for(sym, "crypto").candles(sym, "1d", 200).closed()
        btc = list(zip(c.t.tolist(), c.c.tolist()))
    except Exception:  # noqa: BLE001  BTC data is optional; the check then stays yellow
        btc = old.get("btc_cache")
    res = evaluate(btc)
    res["btc_cache"] = btc[-200:] if btc else None
    if res["ready"] and not old.get("ready"):
        notify.send("AI Trader: Echtgeld-Ampel GRÜN",
                    "Alle Kriterien erfüllt. Nächster Schritt: Start mit 100 bis 300 € im 2-%-Profil, "
                    "4 Wochen parallel zum Paper-Konto.", priority="high", tags="green_circle")
    with session_scope() as s:
        set_state(s, "readiness", res)
    return res
