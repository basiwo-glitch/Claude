"""Variant comparison on real market history: `python -m app.research`

Replays every strategy (long + short) on the most liquid Binance markets with four
variants and prints the results after costs:

  basis    - current rules
  trail    - trailing stop (break-even at +1 R, then at the initial risk distance)
  filter   - daily-trend filter (no longs against a falling, no shorts against a rising daily trend)
  beide    - trailing stop + daily-trend filter

Nothing is changed by this tool. Switch a variant on afterwards via TRAILING_STOP / HTF_FILTER.
"""
from __future__ import annotations

import argparse
import sys
import time

import numpy as np

from app.config import get_settings
from app.data.base import TF_SECONDS
from app.data.binance import BinanceProvider
from app.engine.costs import round_trip_cost_frac
from app.indicators import compute
from app.strategies import STRATEGIES
from app.strategies.base import daily_trend_at, htf_allows

VARIANTS = [("basis", False, False), ("trail", True, False), ("filter", False, True), ("beide", True, True)]


def _stats(rs: list[float]) -> dict:
    if not rs:
        return {"n": 0, "win": None, "mean": None, "pf": None, "sum": 0.0}
    a = np.array(rs)
    loss = -a[a < 0].sum()
    return {"n": len(a), "win": float((a > 0).mean()), "mean": float(a.mean()),
            "pf": float(a[a > 0].sum() / loss) if loss > 0 else None, "sum": float(a.sum())}


def _fmt(st: dict) -> str:
    if not st["n"]:
        return f"{'n=0':>8} {'–':>6} {'–':>8} {'–':>5} {'–':>8}"
    pf = f"{st['pf']:.2f}" if st["pf"] is not None else "∞"
    return f"{'n=' + str(st['n']):>8} {st['win'] * 100:5.0f}% {st['mean']:+8.3f} {pf:>5} {st['sum']:+8.1f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--markets", type=int, default=25)
    args = ap.parse_args()
    st = get_settings()
    b = BinanceProvider()
    t0 = time.time()
    print(f"Variantenvergleich auf echter Binance-Historie ({time.strftime('%d.%m.%Y %H:%M')})")
    tickers = sorted((t for t in b.list_tickers() if t.quote_volume >= st.crypto_min_quote_volume),
                     key=lambda t: -t.quote_volume)
    est_notional = st.starting_capital * st.max_position_pct / 100 / 2
    results: dict[tuple[str, str], list[float]] = {}
    used = []
    for t in tickers:
        if len(used) >= args.markets:
            break
        try:
            daily_c = b.candles(t.symbol, "1d", 400).closed()
            if len(daily_c) < st.min_history_days:
                continue
            daily = compute(daily_c)
            cost = round_trip_cost_frac("crypto", t.quote_volume, est_notional, st)
            for sname, strat in STRATEGIES.items():
                tf = strat.timeframe("crypto")
                ind = compute(b.candles(t.symbol, tf, 1000).closed())
                if len(ind) < strat.warmup + 50:
                    continue
                trend = daily_trend_at(daily, ind.candles.t + TF_SECONDS[tf])
                lo, sh = strat.entries(ind)
                for side, raw in (("long", lo), ("short", sh)):
                    for vname, trail, filt in VARIANTS:
                        arr = raw & htf_allows(trend, side) if filt else raw
                        hs = strat.replay(ind, side, cost, entries=arr, trail=trail)
                        results.setdefault((sname, vname), []).extend(hs.r_values)
                        results.setdefault(("GESAMT", vname), []).extend(hs.r_values)
            used.append(t.symbol)
        except Exception as e:  # noqa: BLE001
            print(f"  {t.symbol}: übersprungen ({str(e)[:80]})", file=sys.stderr)
    print(f"{len(used)} Märkte, {time.time() - t0:.0f} s. Werte nach Gebühren und Slippage, R = Vielfaches des Risikos.\n")
    head = f"{'Trades':>8} {'Treff':>6} {'Ø R':>8} {'PF':>5} {'Summe R':>8}"
    for sname in list(STRATEGIES) + ["GESAMT"]:
        print(f"== {sname}")
        print(f"   {'Variante':<8} {head}")
        best = None
        for vname, *_ in VARIANTS:
            s_ = _stats(results.get((sname, vname), []))
            print(f"   {vname:<8} {_fmt(s_)}")
            if s_["n"] >= 30 and (best is None or s_["mean"] > best[1]):
                best = (vname, s_["mean"])
        if best:
            print(f"   -> beste Variante: {best[0]} (Ø {best[1]:+.3f} R)")
        print()
    g = {v: _stats(results.get(("GESAMT", v), [])) for v, *_ in VARIANTS}
    base = g["basis"]["mean"] or 0
    print("EMPFEHLUNG")
    for v, flag in (("trail", "TRAILING_STOP=true"), ("filter", "HTF_FILTER=true"), ("beide", "beides")):
        if g[v]["n"] and g[v]["mean"] is not None:
            diff = g[v]["mean"] - base
            print(f"  {v:<7} {diff:+.3f} R pro Trade gegenüber basis  ({flag})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
