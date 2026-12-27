"""Agent 3 - AI Strategy Analyst.

For every analysed market and every enabled strategy it checks the rule on the
last *closed* bar. Probabilities are never invented: the identical rule is replayed
on the available history of all analysed markets of the same asset class
(non-overlapping trades, conservative fills, costs deducted) giving

* hit rate p with a 95 % Wilson confidence interval and the sample size,
* expected value in R (multiples of the initial risk) net of fees & slippage.

Once a strategy has >= 10 closed paper trades, the forward-test expectancy is
also used and the more conservative value wins.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from app.agents.base import Agent
from app.agents.technical import MarketAnalysis, _jsonable
from app.config import get_settings
from app.db import Position, Signal, StrategyState, session_scope
from app.engine.costs import carry_frac_per_hour, round_trip_cost_frac
from app.strategies import STRATEGIES, active_rules, get_strategy
from app.data.base import TF_SECONDS
from app.strategies.base import HistoryStats, daily_trend_at, htf_allows, wilson


@dataclass
class LiveStats:
    n: int = 0
    mean_r: float | None = None
    win_rate: float | None = None


# The replay of the rule on history acts as a prior worth PRIOR_STRENGTH trades; every closed paper trade of
# the strategy moves the estimate towards the live result. 10 live trades -> 33 % live, 40 -> 67 %, 100 -> 83 %.
# (Previously the worse of both values was used, which froze strategies after a bad start: they were never
# traded again but also never reached the trade count for a fair evaluation / automatic switch-off.)
PRIOR_STRENGTH = 20
LIVE_MIN_TRADES = 5
# a multi-year test over 64 markets weighs more than a replay of the last weeks
RESEARCH_PRIOR_STRENGTH = 200


def blended_ev(replay_ev: float | None, live_n: int, live_mean: float, prior: int = PRIOR_STRENGTH) -> float:
    if replay_ev is None:
        return live_mean
    return (live_n * live_mean + prior * replay_ev) / (live_n + prior)


def pooled(stats: list[HistoryStats]) -> HistoryStats:
    rs = [r for s in stats for r in s.r_values]
    out = HistoryStats(n=len(rs), r_values=rs, bars_used=sum(s.bars_used for s in stats),
                       tp_hits=sum(s.tp_hits for s in stats), sl_hits=sum(s.sl_hits for s in stats),
                       time_exits=sum(s.time_exits for s in stats),
                       trail_exits=sum(s.trail_exits for s in stats))
    if rs:
        a = np.array(rs)
        out.wins = int((a > 0).sum())
        out.p = out.wins / out.n
        out.ci_low, out.ci_high = wilson(out.wins, out.n)
        out.mean_r = float(a.mean())
        out.median_r = float(np.median(a))
        gl = -a[a < 0].sum()
        out.profit_factor = float(a[a > 0].sum() / gl) if gl > 0 else None
    return out


def live_stats(account: str) -> dict[str, LiveStats]:
    out: dict[str, LiveStats] = {}
    with session_scope() as s:
        q = s.query(Position.strategy, Position.r_multiple).filter(Position.account == account,
                                                                   Position.status == "closed")
        if account == "PAPER":
            q = q.filter(Position.is_test.is_(False))
        rows = q.all()
    by: dict[str, list[float]] = defaultdict(list)
    for strat, r in rows:
        if r is not None:
            by[strat].append(r)
    for k, v in by.items():
        a = np.array(v)
        out[k] = LiveStats(n=len(v), mean_r=float(a.mean()), win_rate=float((a > 0).mean()))
    return out


class StrategyAnalyst(Agent):
    name = "strategist"

    def __init__(self, md, prefix: str = ""):
        super().__init__(prefix)
        self.md = md
        self.st = get_settings()

    def enabled_strategies(self) -> dict[str, bool]:
        with session_scope() as s:
            rows = {r.name: r.enabled for r in s.query(StrategyState).all()}
        return {name: rows.get(name, True) for name in STRATEGIES}

    def run(self, cycle_id: int, analyses: list[MarketAnalysis], account: str, is_test: bool
            ) -> tuple[list[int], dict]:
        self.cycle_id = cycle_id
        with self.task("Signale bewerten") as res:
            enabled = self.enabled_strategies()
            live = live_stats(account)
            fixed = active_rules() is not None and not self.md.synthetic
            est_notional = self.st.starting_capital * self.st.max_position_pct / 100 / 2
            hist: dict[tuple[str, str, str], list[HistoryStats]] = defaultdict(list)
            per_symbol: dict[tuple[str, str, str], HistoryStats] = {}
            candidates = []
            near_miss: list[tuple[float, str]] = []
            skipped: list[str] = []
            for a in analyses:
                for sname in STRATEGIES:
                    strat = get_strategy(sname, a.asset_class, all_rules=self.md.synthetic)
                    if fixed and not strat.active:
                        continue
                    if strat.universe is not None and not self.md.synthetic and a.symbol not in strat.universe:
                        continue
                    tf = strat.timeframe(a.asset_class)
                    use_filter = self.st.htf_filter if strat.htf_filter is None else strat.htf_filter
                    use_trail = self.st.trailing_stop if strat.trail is None else strat.trail
                    ind = a.ind.get(tf)
                    if ind is None or len(ind) < strat.warmup + 20:
                        continue
                    conds = strat.conditions(ind)
                    lo, sh = strat.entries(ind, conds)
                    cost = round_trip_cost_frac(a.asset_class, a.scan.ticker.quote_volume, est_notional, self.st)
                    trend = None
                    if use_filter and tf != "1d":
                        trend = daily_trend_at(a.ind.get("1d"), ind.candles.t + TF_SECONDS[tf])
                    for side, raw in (("long", lo), ("short", sh)):
                        if side == "short" and not self.st.allow_shorts:
                            continue
                        arr = raw & htf_allows(trend, side, strat.htf_strict) if trend is not None else raw
                        # the model replays exactly what will be traded (same filter, same stop management)
                        hs = strat.replay(ind, side, cost, entries=arr, trail=use_trail,
                                          carry_per_hour=carry_frac_per_hour(a.asset_class, side, self.st))
                        hist[(sname, side, a.asset_class)].append(hs)
                        per_symbol[(sname, side, a.symbol)] = hs
                        if raw[-1] and not arr[-1]:
                            skipped.append(f"{a.symbol}/{sname}/{side}: gegen den Tagestrend (Filter)")
                            continue
                        if arr[-1]:
                            if not enabled.get(sname, True):
                                skipped.append(f"{a.symbol}/{sname}/{side}: Strategie deaktiviert")
                                continue
                            if not strat.active:
                                skipped.append(f"{a.symbol}/{sname}/{side}: laut Optimierung kein Vorteil nach Kosten")
                                continue
                            if a.summary["tf"].get(tf, {}).get("stale"):
                                skipped.append(f"{a.symbol}/{sname}/{side}: Daten veraltet ({tf})")
                                continue
                            candidates.append((a, sname, side, tf, ind, conds, cost))
                        else:
                            if trend is not None and not htf_allows(trend[-1:], side, strat.htf_strict)[0]:
                                continue  # the daily trend forbids this side anyway
                            near = strat.nearness(ind, side)
                            if near:
                                near_miss.append((near[0], f"{a.symbol} {side} {near[1]}"))
                                continue
                            expl = strat.explain(ind, len(ind) - 1, side, conds)
                            met = sum(1 for e in expl if e["met"])
                            near_miss.append((met / len(expl), f"{met}/{len(expl)} Bedingungen: {a.symbol} {sname} {side}"))
            pooled_stats = {k: pooled(v) for k, v in hist.items()}
            signal_ids: list[int] = []
            with session_scope() as s:
                for a, sname, side, tf, ind, conds, cost in candidates:
                    bar_t = float(ind.candles.t[-1])
                    seen = s.query(Signal.id, Signal.status).filter(
                        Signal.account == account, Signal.symbol == a.symbol, Signal.strategy == sname,
                        Signal.side == side, Signal.bar_time == bar_t).first()
                    if seen:
                        skipped.append(f"{a.symbol}/{sname}/{side}: Signal dieser Kerze bereits bewertet "
                                       f"(#{seen[0]}, {seen[1]})")
                        continue
                    sig = self._build_signal(cycle_id, account, is_test, a, sname, side, tf, ind, conds, cost,
                                             pooled_stats.get((sname, side, a.asset_class)) or HistoryStats(),
                                             per_symbol.get((sname, side, a.symbol)) or HistoryStats(),
                                             live.get(sname))
                    s.add(sig)
                    s.flush()
                    signal_ids.append(sig.id)
            # scenario overview for the dashboard / log
            scenarios = {a.symbol: self._scenarios(a, pooled_stats) for a in analyses[:12]}
            near_miss.sort(key=lambda x: -x[0])
            res.update({
                "signals": len(signal_ids), "candidates_checked": len(analyses) * len(STRATEGIES) * 2,
                "skipped": skipped[:20],
                "closest_setups": [t for _, t in near_miss[:5]],
                "model": {f"{k[0]}:{k[1]}:{k[2]}": {"n": v.n, "p": _r(v.p), "ev_r": _r(v.mean_r)}
                          for k, v in pooled_stats.items()},
                "scenarios": scenarios,
            })
            if signal_ids:
                self.decision(f"{len(signal_ids)} Handelssignal(e) erzeugt und an den Risk Manager übergeben.",
                              {"signal_ids": signal_ids})
            else:
                self.decision("Kein Signal: auf keinem analysierten Markt sind alle Regeln einer Strategie erfüllt. "
                              "Am nächsten dran: " + "; ".join(res["closest_setups"][:3]),
                              {"closest": res["closest_setups"], "skipped": skipped[:10]})
            return signal_ids, res

    # ------------------------------------------------------------------------------------
    def _build_signal(self, cycle_id, account, is_test, a: MarketAnalysis, sname, side, tf, ind, conds, cost,
                      pool: HistoryStats, sym: HistoryStats, live: LiveStats | None) -> Signal:
        strat = get_strategy(sname, a.asset_class, all_rules=self.md.synthetic)
        sl_arr, tp_arr = strat.levels(ind, side)
        e, slv, tpv = float(ind.c[-1]), float(sl_arr[-1]), float(tp_arr[-1])
        risk = abs(e - slv)
        rr = abs(tpv - e) / risk if risk > 0 else 0.0
        cost_r = cost * e / risk if risk > 0 else math.inf
        ev = pool.mean_r
        ev_source = f"Replay derselben Regel: {pool.n} nicht-überlappende Trades auf {a.asset_class}-Märkten"
        prior, prior_name = PRIOR_STRENGTH, "Replay"
        p_win, p_lo, p_hi, n_model = pool.p, pool.ci_low, pool.ci_high, pool.n
        rs = strat.research
        if rs:  # long-term test, corrected for this market's costs
            ev = rs["ev_r"] + rs["cost_r"] - cost_r
            n_model, p_win = rs["n"], rs["win_rate"]
            p_lo, p_hi = wilson(round(p_win * n_model), n_model)
            prior, prior_name = RESEARCH_PRIOR_STRENGTH, "Langzeittest"
            ev_source = f"Langzeittest {rs['period']}: {n_model} Trades auf {rs['markets']} Märkten"
        if live and live.n >= LIVE_MIN_TRADES and live.mean_r is not None:
            ev = blended_ev(ev, live.n, live.mean_r, prior)
            w = live.n / (live.n + prior)
            ev_source = (f"{prior_name} ({n_model} Trades) gewichtet mit Forward-Test ({live.n} Paper-Trades, "
                         f"Gewicht {w * 100:.0f} %)")
        tsum = a.summary["tf"].get(tf, {})
        rationale = {
            "strategy": strat.label, "strategy_description": strat.description, "timeframe": tf,
            "conditions": strat.explain(ind, len(ind) - 1, side, conds),
            "bar_time": float(ind.candles.t[-1]),
            "indicators": {k: tsum.get(k) for k in ("rsi", "macd_hist", "ema20", "ema50", "ema200", "atr", "atr_pct",
                                                    "adx", "bb_pctb", "volume_ratio", "trend", "structure",
                                                    "patterns")},
            "mtf_alignment": a.summary.get("alignment"),
            "mtf_trends": {k: v.get("trend") for k, v in a.summary["tf"].items()},
            "levels": {"entry": e, "stop_loss": slv, "take_profit": tpv,
                       "trailing_stop": self_trailing() if strat.trail is None else bool(strat.trail),
                       "optimised": strat.optimised,
                       "stop_rule": f"{strat.sl_atr} × ATR", "target_rule": "Bollinger-Mitte" if sname == "mean_reversion"
                       else f"{strat.tp_atr} × ATR", "max_hold_bars": strat.max_hold_bars},
            "support_resistance": {"support": a.summary["tf"].get("1h", {}).get("support"),
                                   "resistance": a.summary["tf"].get("1h", {}).get("resistance")},
            "model": {"source": ev_source, "pooled": pool.as_dict(), "symbol": sym.as_dict(),
                      "live": live.__dict__ if live else None, "cost_r": round(cost_r, 4),
                      "cost_pct_round_trip": round(cost * 100, 4)},
            "scan_flags": a.scan.flags,
            "quote_volume": a.scan.ticker.quote_volume,
            "text": self._text(a, strat, side, tf, e, slv, tpv, rr, (p_win, p_lo, p_hi, n_model), ev, cost_r),
        }
        return Signal(
            cycle_id=cycle_id, account=account, symbol=a.symbol, asset_class=a.asset_class, strategy=sname,
            side=side, timeframe=tf, bar_time=float(ind.candles.t[-1]), entry=e, stop_loss=slv, take_profit=tpv, probability=p_win,
            prob_ci_low=p_lo, prob_ci_high=p_hi, sample_size=n_model, expected_value_r=ev,
            reward_risk=rr, cost_r=cost_r, rationale=_jsonable(rationale), status="proposed", is_test=is_test,
        )

    @staticmethod
    def _text(a, strat, side, tf, e, sl, tp, rr, model: tuple, ev, cost_r) -> str:
        dir_ = "Long" if side == "long" else "Short"
        pw, lo, hi, n = model
        p = f"{pw * 100:.0f} % (95 %-KI {lo * 100:.0f}–{hi * 100:.0f} %, n={n})" \
            if pw is not None else "keine historischen Fälle"
        evs = f"{ev:+.2f} R" if ev is not None else "unbekannt"
        goal = "Ausstieg über nachgezogenen Stop" if strat.tp_atr >= 15 else f"Ziel {tp:.6g} (CRV {rr:.2f})"
        return (f"{dir_} {a.symbol} ({strat.label}, {tf}): alle Regeln erfüllt. Einstieg ~{e:.6g}, Stop {sl:.6g}, "
                f"{goal}. Gemessene Trefferquote der Regel: {p}; erwarteter Wert nach "
                f"Kosten: {evs} (Kosten ≈ {cost_r:.2f} R).")

    @staticmethod
    def _scenarios(a: MarketAnalysis, pooled_stats: dict) -> dict:
        h1 = a.summary["tf"].get("1h", {})
        d1 = a.summary["tf"].get("1d", {})
        sup, resi = h1.get("support"), h1.get("resistance")
        best_long = max(((k[0], v) for k, v in pooled_stats.items() if k[1] == "long" and k[2] == a.asset_class
                         and v.mean_r is not None and v.n >= 10), key=lambda kv: kv[1].mean_r, default=None)
        best_short = max(((k[0], v) for k, v in pooled_stats.items() if k[1] == "short" and k[2] == a.asset_class
                          and v.mean_r is not None and v.n >= 10), key=lambda kv: kv[1].mean_r, default=None)
        return {
            "long": {"trigger": f"Stundenschluss über Widerstand {resi:.6g}" if resi else "kein Widerstand erkannt",
                     "invalidation": f"unter Unterstützung {sup:.6g}" if sup else None,
                     "context": f"1h-Trend {h1.get('trend')}, 1d-Trend {d1.get('trend')}, RSI(1h) {h1.get('rsi')}",
                     "best_rule": f"{best_long[0]}: EV {best_long[1].mean_r:+.2f} R (n={best_long[1].n})" if best_long else None},
            "short": {"trigger": f"Stundenschluss unter Unterstützung {sup:.6g}" if sup else "keine Unterstützung erkannt",
                      "invalidation": f"über Widerstand {resi:.6g}" if resi else None,
                      "context": f"Struktur {h1.get('structure')}, ADX(1h) {h1.get('adx')}",
                      "best_rule": f"{best_short[0]}: EV {best_short[1].mean_r:+.2f} R (n={best_short[1].n})" if best_short else None},
        }


def self_trailing() -> bool:
    from app.config import get_settings

    return get_settings().trailing_stop


def _r(x, nd=3):
    return None if x is None else round(x, nd)
