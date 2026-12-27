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
  python -m app.research auto       optimize + apply + push (weekly systemd timer)
"""
from __future__ import annotations

import argparse
import sys
import time

import numpy as np

from app.config import get_settings
from app.data.base import TF_SECONDS
from app.data.binance import BinanceProvider
from app.engine.costs import carry_frac_per_hour, round_trip_cost_frac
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
    ap.add_argument("command", nargs="?", default="compare", choices=["compare", "optimize", "apply", "reset", "auto"])
    ap.add_argument("--markets", type=int, default=25)
    args = ap.parse_args()
    if args.command == "optimize":
        return optimize(args.markets)
    if args.command == "apply":
        return apply()
    if args.command == "auto":
        return auto(args.markets)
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
                        hs = strat.replay(ind, side, cost, entries=arr, trail=trail,
                                          carry_per_hour=carry_frac_per_hour("crypto", side, st))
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
           "trend": ["4h", "1d"], "breakout": ["1h", "4h", "1d"], "mean_reversion": ["15m", "1h", "4h"]}
GRID_SL = [1.5, 2.0, 3.0]
GRID_TP = [2.0, 3.0, 4.0, 6.0]
GRID_HOLD = [1, 2]  # multiples of the strategy's default maximum holding period
SESSION_BLOCK = (16, 17, 18, 19)  # Berlin hours around the US open, the weakest window in the live trades
GRID_SKIP = [(), SESSION_BLOCK]
TRAIN_SHARE = 0.6
MIN_TRAIN, MIN_TEST, MIN_EV = 40, 20, 0.05
# The unseen test period must show the edge with some statistical weight, not just a positive average:
# with 20 test trades a strategy WITHOUT any edge still reaches +0.05 R about 4 times in 10. Requiring a
# t-statistic of 1.28 (90 % one-sided) cuts such lucky passes to about 1 in 10 per strategy and run.
MIN_TEST_T = float(__import__("os").getenv("OPT_MIN_TSTAT", "1.28"))


def t_stat(rs: list[float]) -> float:
    if len(rs) < 2:
        return 0.0
    sd = float(np.std(rs, ddof=1))
    return float(np.mean(rs)) / (sd / np.sqrt(len(rs))) if sd > 0 else 0.0
ASSET_CLASSES = ("crypto", "stock")


def _load_crypto(st, n_markets: int) -> list[dict]:
    b = BinanceProvider()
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


def _load_stocks(st, n_markets: int) -> list[dict]:
    from app.data.yahoo import YahooProvider

    y = YahooProvider(universe=st.stock_universe)
    out = []
    for sym in st.stock_universe[:n_markets]:
        try:
            d = y.candles(sym, "1d", 5000).closed()
            if len(d) < 250:
                continue
            qv = float(np.mean(d.v[-20:]) * d.c[-1])
            m = {"symbol": sym, "qv": qv, "ind": {"1d": compute(d)}}
            for tf in ("5m", "15m", "1h", "4h"):
                m["ind"][tf] = compute(y.candles(sym, tf, 5000).closed())
            out.append(m)
            print(f"  geladen: {sym}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  {sym}: übersprungen ({str(e)[:80]})", file=sys.stderr)
    return out


def _search(markets: list[dict], asset_class: str, st) -> tuple[dict, dict]:
    """Replays every grid point; returns train / test R values per configuration key."""
    import copy

    from app.strategies.base import berlin_hours, close_times

    est_notional = st.starting_capital * st.max_position_pct / 100 / 2
    train: dict[tuple, list[float]] = {}
    test: dict[tuple, list[float]] = {}
    for m in markets:
        cost = round_trip_cost_frac(asset_class, m["qv"], est_notional, st)
        for sname, tfs in GRID_TF.items():
            base = STRATEGIES[sname]
            tps = [None] if sname == "mean_reversion" else GRID_TP
            for tf in tfs:
                ind = m["ind"].get(tf)
                if ind is None or len(ind) < base.warmup + 100:
                    continue
                split = int(len(ind) * TRAIN_SHARE)
                trend = daily_trend_at(m["ind"]["1d"], ind.candles.t + TF_SECONDS[tf]) if tf != "1d" else None
                lo, sh = base.entries(ind)
                hours = berlin_hours(close_times(ind)) if tf != "1d" else None
                for skip in GRID_SKIP:
                    if skip and hours is None:
                        continue  # daily bars have no time of day
                    ok_time = ~np.isin(hours, list(skip)) if skip else None
                    for hold in GRID_HOLD:
                        for slv in GRID_SL:
                            for tpv in tps:
                                s = copy.copy(base)
                                s.sl_atr = slv
                                s.max_hold_bars = base.max_hold_bars * hold
                                if tpv is not None:
                                    s.tp_atr = tpv
                                for trail in (False, True):
                                    for filt in ((False, True) if trend is not None else (False,)):
                                        key = (sname, tf, slv, tpv, trail, filt, hold, skip)
                                        for side, raw in (("long", lo), ("short", sh)):
                                            arr = raw & htf_allows(trend, side) if filt else raw
                                            if ok_time is not None:
                                                arr = arr & ok_time
                                            carry = carry_frac_per_hour(asset_class, side, st)
                                            tr = s.replay(ind, side, cost, entries=arr, end=split, trail=trail,
                                                          carry_per_hour=carry)
                                            te_arr = arr.copy()
                                            te_arr[:split] = False
                                            te = s.replay(ind, side, cost, entries=te_arr, trail=trail,
                                                          carry_per_hour=carry)
                                            train.setdefault(key, []).extend(tr.r_values)
                                            test.setdefault(key, []).extend(te.r_values)
    return train, test


def _choose(sname: str, train: dict, test: dict, verbose: bool = True) -> tuple[dict, dict | None]:
    """Best configuration on the training part; switched on only if the unseen test part confirms it."""
    rows = sorted(((float(np.mean(rs)), key) for key, rs in train.items()
                   if key[0] == sname and len(rs) >= MIN_TRAIN), reverse=True)
    if not rows:
        if verbose:
            print("   zu wenige Trades für eine Bewertung -> AUS")
        return {"active": False}, None
    if verbose:
        for mean_tr, key in rows[:3]:
            te = _stats(test.get(key, []))
            _, tf, slv, tpv, trail, filt, hold, skip = key
            print(f"   {tf:>3} SL {slv}  TP {tpv if tpv else 'BB-Mitte'}  {'Trail' if trail else '-':<5} "
                  f"{'Filter' if filt else '-':<6} Halten x{hold} {'ohne 16-20 Uhr' if skip else '':<14} "
                  f"Training {mean_tr:+.3f} R (n={len(train[key])})  Prüfung "
                  + (f"{te['mean']:+.3f} R (n={te['n']})" if te["n"] else "n=0"))
    mean_tr, key = rows[0]
    te = _stats(test.get(key, []))
    _, tf, slv, tpv, trail, filt, hold, skip = key
    t_te = t_stat(test.get(key, []))
    ok = (mean_tr >= MIN_EV and te["n"] >= MIN_TEST and te["mean"] is not None and te["mean"] >= MIN_EV
          and t_te >= MIN_TEST_T)
    base = STRATEGIES[sname]
    cfg = {"timeframe": tf, "sl_atr": slv, "trail": trail, "htf_filter": filt,
           "max_hold_bars": base.max_hold_bars * hold, "skip_hours": list(skip), "active": ok}
    if tpv is not None:
        cfg["tp_atr"] = tpv
    ev = {"train_mean_r": round(mean_tr, 4), "train_n": len(train[key]),
          "test_mean_r": None if te["mean"] is None else round(te["mean"], 4), "test_n": te["n"],
          "test_t": round(t_te, 2)}
    if verbose:
        print(f"   -> {'AN' if ok else 'AUS'}: "
              + (f"bestätigt im ungesehenen Prüfzeitraum (t = {t_te:.2f})" if ok else
                 f"kein belastbarer Vorteil nach Kosten (t = {t_te:.2f}, nötig {MIN_TEST_T})"))
    return cfg, ev


def optimize(n_markets: int, n_stocks: int = 40) -> int:
    import json
    import os

    from app.strategies import params_path

    st = get_settings()
    t0 = time.time()
    print(f"Optimierung mit Walk-Forward-Prüfung ({time.strftime('%d.%m.%Y %H:%M')})")
    proposal = {"generated_at": time.time(), "markets": {},
                "method": f"walk-forward {int(TRAIN_SHARE * 100)}/{100 - int(TRAIN_SHARE * 100)}", "strategies": {}}
    for ac in ASSET_CLASSES:
        if ac == "stock" and not st.enable_stocks:
            continue
        print(f"\n##### {'Krypto' if ac == 'crypto' else 'Aktien'}")
        markets = _load_crypto(st, n_markets) if ac == "crypto" else _load_stocks(st, n_stocks)
        if not markets:
            print("   keine Daten - übersprungen (bisherige Einstellungen bleiben)")
            continue
        proposal["markets"][ac] = [m["symbol"] for m in markets]
        train, test = _search(markets, ac, st)
        print(f"{len(markets)} Märkte, {time.time() - t0:.0f} s. Ø R nach Kosten; Training = ältere 60 %, "
              f"Prüfung = neuere 40 %.")
        for sname in GRID_TF:
            print(f"== {sname} ({ac})")
            cfg, ev = _choose(sname, train, test)
            entry = proposal["strategies"].setdefault(sname, {"evidence": {}})
            entry[ac] = cfg
            entry["evidence"][ac] = ev
    path = params_path().replace(".json", ".proposed.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(proposal, f, indent=2, ensure_ascii=False)
    print(f"\nVorschlag gespeichert: {path}")
    for ac in ASSET_CLASSES:
        active = [k for k, v in proposal["strategies"].items() if (v.get(ac) or {}).get("active")]
        if ac in proposal["markets"]:
            print(f"Aktiv wären ({ac}): {', '.join(active) or 'keine'}")
    print("Aktivieren mit: python -m app.research apply")
    return 0


def describe(data: dict) -> list[str]:
    lines = []
    for name, v in data.get("strategies", {}).items():
        for ac in ASSET_CLASSES:
            c = v.get(ac)
            if not c:
                continue
            if c.get("active"):
                lines.append(f"{name} ({ac}): AN {c.get('timeframe')} SL {c.get('sl_atr')} "
                             f"TP {c.get('tp_atr', 'BB-Mitte')} Trail {'ja' if c.get('trail') else 'nein'} "
                             f"Filter {'ja' if c.get('htf_filter') else 'nein'}"
                             + (" ohne 16-20 Uhr" if c.get("skip_hours") else ""))
            else:
                lines.append(f"{name} ({ac}): AUS")
    return lines


def apply(merge_missing: bool = True) -> int:
    """Activates the proposal. Asset classes that could not be optimised keep their previous settings."""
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
    old = {}
    if os.path.exists(target):
        with open(target, encoding="utf-8") as f:
            old = json.load(f)
        shutil.copy(target, target + ".bak")
    if merge_missing:
        for name, v in (old.get("strategies") or {}).items():
            for ac in ASSET_CLASSES:
                if ac in v and ac not in (data["strategies"].get(name) or {}):
                    data["strategies"].setdefault(name, {})[ac] = v[ac]
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, target)
    for line in describe(data):
        print("  " + line)
    print(f"Aktiviert ({target}). Gilt ab dem nächsten Zyklus.")
    return 0


def auto(n_markets: int) -> int:
    """Self-optimisation: search, walk-forward check, activate, push the result.

    Only used with ACTIVE_RULES=all. The long-term test (docs/langzeittest-2026-12.md) showed that rules
    picked this way LOST about 0.2 R per trade in the following week, so it is switched off by default."""
    import json

    from app.strategies import active_rules

    if active_rules() is not None:
        print("Selbst-Optimierung ist aus: es handeln nur die festen Regeln aus ACTIVE_RULES.")
        return 0

    from app import notify
    from app.strategies import params_path

    try:
        rc = optimize(n_markets)
        if rc == 0:
            rc = apply()
        with open(params_path(), encoding="utf-8") as f:
            data = json.load(f)
        on = [ln.split(":")[0] for ln in describe(data) if ": AN" in ln]
        notify.send("AI Trader: Strategien neu optimiert",
                    ("Aktiv: " + ", ".join(on)) if on else "Keine Strategie hat den Walk-Forward-Test bestanden.",
                    tags="gear")
        return rc
    except Exception as e:  # noqa: BLE001
        notify.send("AI Trader: Optimierung fehlgeschlagen", f"{type(e).__name__}: {e}"[:300],
                    priority="high", tags="warning")
        raise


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
