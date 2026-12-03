"""Variant comparison on real market history: `python -m app.research`

Replays every strategy (long + short) on the most liquid Binance markets with four
variants and prints the results after costs:

  basis    - current rules
  trail    - trailing stop (break-even at +1 R, then at the initial risk distance)
  filter   - daily-trend filter (no longs against a falling, no shorts against a rising daily trend)
  beide    - trailing stop + daily-trend filter

Nothing is changed by this tool. Switch a variant on afterwards via TRAILING_STOP / HTF_FILTER.

  python -m app.research optimize   parameter search per strategy with walk-forward check:
                                    tuned on the older 60 % of the history, verified on the newer
                                    40 % it never saw. Writes data/strategy_params.proposed.json
  python -m app.research apply      activates the proposal (data/strategy_params.json)
  python -m app.research reset      back to the default rules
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
    ap.add_argument("command", nargs="?", default="compare", choices=["compare", "optimize", "apply", "reset"])
    ap.add_argument("--markets", type=int, default=25)
    args = ap.parse_args()
    if args.command == "optimize":
        return optimize(args.markets)
    if args.command == "apply":
        return apply()
    if args.command == "reset":
        return reset()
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



# ----------------------------------------------------------------------------- optimisation
GRID_TF = {"scalping": ["5m", "15m"], "daytrading": ["15m", "1h"], "momentum": ["1h", "4h", "1d"],
           "trend": ["4h", "1d"], "breakout": ["1h", "4h", "1d"], "mean_reversion": ["1h", "4h"]}
GRID_SL = [1.5, 2.0, 3.0]
GRID_TP = [2.0, 3.0, 4.0, 6.0]
TRAIN_SHARE = 0.6
MIN_TRAIN, MIN_TEST, MIN_EV = 40, 20, 0.05


def _load_markets(b, st, n_markets: int) -> list[dict]:
    tickers = sorted((t for t in b.list_tickers() if t.quote_volume >= st.crypto_min_quote_volume),
                     key=lambda t: -t.quote_volume)
    out = []
    for t in tickers:
        if len(out) >= n_markets:
            break
        try:
            d = b.candles(t.symbol, "1d", 1000).closed()
            if len(d) < st.min_history_days:
                continue
            m = {"symbol": t.symbol, "qv": t.quote_volume, "ind": {"1d": compute(d)}}
            for tf in ("5m", "15m", "1h", "4h"):
                m["ind"][tf] = compute(b.candles(t.symbol, tf, 1000).closed())
            out.append(m)
            print(f"  geladen: {t.symbol}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  {t.symbol}: übersprungen ({str(e)[:80]})", file=sys.stderr)
    return out


def optimize(n_markets: int) -> int:
    import copy
    import json
    import os

    from app.strategies import params_path

    st = get_settings()
    b = BinanceProvider()
    t0 = time.time()
    print(f"Optimierung mit Walk-Forward-Prüfung ({time.strftime('%d.%m.%Y %H:%M')})")
    markets = _load_markets(b, st, n_markets)
    est_notional = st.starting_capital * st.max_position_pct / 100 / 2
    # (strategy, tf, sl, tp, trail, filter) -> train / test R values
    train: dict[tuple, list[float]] = {}
    test: dict[tuple, list[float]] = {}
    for m in markets:
        cost = round_trip_cost_frac("crypto", m["qv"], est_notional, st)
        for sname, tfs in GRID_TF.items():
            base = STRATEGIES[sname]
            tps = [None] if sname == "mean_reversion" else GRID_TP
            for tf in tfs:
                ind = m["ind"][tf]
                if len(ind) < base.warmup + 100:
                    continue
                split = int(len(ind) * TRAIN_SHARE)
                trend = daily_trend_at(m["ind"]["1d"], ind.candles.t + TF_SECONDS[tf])
                lo, sh = base.entries(ind)
                for slv in GRID_SL:
                    for tpv in tps:
                        s = copy.copy(base)
                        s.sl_atr = slv
                        if tpv is not None:
                            s.tp_atr = tpv
                        for trail in (False, True):
                            for filt in (False, True):
                                key = (sname, tf, slv, tpv, trail, filt)
                                for side, raw in (("long", lo), ("short", sh)):
                                    arr = raw & htf_allows(trend, side) if filt else raw
                                    tr = s.replay(ind, side, cost, entries=arr, end=split, trail=trail)
                                    te_arr = arr.copy()
                                    te_arr[:split] = False
                                    te = s.replay(ind, side, cost, entries=te_arr, trail=trail)
                                    train.setdefault(key, []).extend(tr.r_values)
                                    test.setdefault(key, []).extend(te.r_values)
    print(f"{len(markets)} Märkte, {time.time() - t0:.0f} s. Ø R nach Kosten; Training = ältere 60 %, "
          f"Prüfung = neuere 40 %.\n")
    proposal = {"generated_at": time.time(), "markets": [m["symbol"] for m in markets],
                "method": f"walk-forward {int(TRAIN_SHARE * 100)}/{100 - int(TRAIN_SHARE * 100)}", "strategies": {}}
    for sname in GRID_TF:
        rows = []
        for key, rs in train.items():
            if key[0] != sname or len(rs) < MIN_TRAIN:
                continue
            rows.append((float(np.mean(rs)), key))
        rows.sort(reverse=True)
        print(f"== {sname}")
        if not rows:
            print("   zu wenige Trades für eine Bewertung -> AUS\n")
            proposal["strategies"][sname] = {"crypto": {"active": False}, "reason": "zu wenige Trades"}
            continue
        for mean_tr, key in rows[:3]:
            te = _stats(test.get(key, []))
            _, tf, slv, tpv, trail, filt = key
            print(f"   {tf:>3} SL {slv}  TP {tpv if tpv else 'BB-Mitte'}  "
                  f"{'Trail' if trail else '-':<5} {'Filter' if filt else '-':<6} "
                  f"Training {mean_tr:+.3f} R (n={len(train[key])})  Prüfung "
                  + (f"{te['mean']:+.3f} R (n={te['n']})" if te["n"] else "n=0"))
        mean_tr, key = rows[0]
        te = _stats(test.get(key, []))
        _, tf, slv, tpv, trail, filt = key
        ok = mean_tr >= MIN_EV and te["n"] >= MIN_TEST and te["mean"] is not None and te["mean"] >= MIN_EV
        cfg = {"timeframe": tf, "sl_atr": slv, "trail": trail, "htf_filter": filt, "active": ok}
        if tpv is not None:
            cfg["tp_atr"] = tpv
        proposal["strategies"][sname] = {"crypto": cfg, "evidence": {
            "train_mean_r": round(mean_tr, 4), "train_n": len(train[key]),
            "test_mean_r": None if te["mean"] is None else round(te["mean"], 4), "test_n": te["n"]}}
        print(f"   -> {'AN' if ok else 'AUS'}: "
              + ("bestätigt im ungesehenen Prüfzeitraum" if ok else "kein belastbarer Vorteil nach Kosten") + "\n")
    path = params_path().replace(".json", ".proposed.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(proposal, f, indent=2, ensure_ascii=False)
    active = [k for k, v in proposal["strategies"].items() if v["crypto"].get("active")]
    print(f"Vorschlag gespeichert: {path}")
    print(f"Aktiv wären (Krypto): {', '.join(active) or 'keine'}. Aktivieren mit: python -m app.research apply")
    return 0


def apply() -> int:
    import json
    import os
    import shutil

    from app.strategies import params_path

    target = params_path()
    src = target.replace(".json", ".proposed.json")
    if not os.path.exists(src):
        print("Kein Vorschlag vorhanden - zuerst: python -m app.research optimize")
        return 1
    with open(src, encoding="utf-8") as f:
        data = json.load(f)
    if os.path.exists(target):
        shutil.copy(target, target + ".bak")
    shutil.copy(src, target)
    for name, v in data.get("strategies", {}).items():
        c = v.get("crypto", {})
        print(f"  {name:<15} {'AN ' if c.get('active') else 'AUS'} "
              + (f"{c.get('timeframe')} SL {c.get('sl_atr')} TP {c.get('tp_atr', 'BB-Mitte')} "
                 f"Trail {c.get('trail')} Filter {c.get('htf_filter')}" if c.get("active") else ""))
    print(f"Aktiviert ({target}). Gilt ab dem nächsten Zyklus für Krypto; Aktien behalten die Standardregeln.")
    return 0


def reset() -> int:
    import os

    from app.strategies import params_path

    p = params_path()
    if os.path.exists(p):
        os.replace(p, p + ".bak")
        print(f"Optimierte Parameter deaktiviert (Sicherung: {p}.bak). Standardregeln gelten wieder.")
    else:
        print("Es waren keine optimierten Parameter aktiv.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
