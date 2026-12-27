"""Fixed rule selection, the slow breakout rule and the live connector's readiness."""
import numpy as np
import pytest

from app.config import reset_settings_cache
from app.strategies import STRATEGIES, active_rules, get_strategy
from app.strategies.library import prev_extreme


def test_only_the_tested_rule_is_active_by_default(monkeypatch, tmp_path):
    import json

    f = tmp_path / "p.json"  # an old optimisation result on the server must not switch anything on again
    f.write_text(json.dumps({"strategies": {"trend": {"crypto": {"active": True, "sl_atr": 9.0}}}}))
    monkeypatch.setenv("STRATEGY_PARAMS_FILE", str(f))
    assert [n for n in STRATEGIES if get_strategy(n, "crypto").active] == ["swing"]
    assert not any(get_strategy(n, "stock").active for n in STRATEGIES)
    assert get_strategy("trend").sl_atr == STRATEGIES["trend"].sl_atr
    monkeypatch.setenv("ACTIVE_RULES", "all")
    reset_settings_cache()
    assert active_rules() is None and get_strategy("trend").sl_atr == 9.0


def test_prev_extreme_excludes_current_bar():
    x = np.array([1.0, 5.0, 2.0, 3.0, 9.0])
    hi = prev_extreme(x, 2, True)
    assert np.isnan(hi[:2]).all() and list(hi[2:]) == [5.0, 5.0, 3.0]
    assert list(prev_extreme(x, 2, False)[2:]) == [1.0, 2.0, 2.0]


def test_swing_signal_uses_research_prior_and_half_risk():
    from app.agents.scanner import ScanItem
    from app.agents.strategist import LiveStats, StrategyAnalyst
    from app.agents.technical import MarketAnalysis
    from app.data.base import Candles, Ticker
    from app.indicators import compute
    from app.strategies.base import HistoryStats
    from types import SimpleNamespace

    n = 400
    c = 100 + 3 * np.sin(np.arange(n) / 9.0)
    c[-1] = 110.0  # clear 30-day high on the last closed bar
    k = Candles("BTCUSDT", "4h", np.arange(n) * 14400.0, c - 0.2, c + 0.5, c - 0.5, c, np.full(n, 10.0))
    ind = compute(k)
    s = get_strategy("swing")
    lo, sh = s.entries(ind)
    assert lo[-1] and not sh[-1]
    a = MarketAnalysis("BTCUSDT", "crypto", ScanItem(Ticker(symbol="BTCUSDT", asset_class="crypto", price=110.0, change_pct=1.0,
                                                              quote_volume=1e9, high=111.0, low=99.0, quote_ccy="USDT", ts=0.0), 1.0),
                       ind={"4h": ind}, summary={"tf": {}})
    sa = StrategyAnalyst(SimpleNamespace(synthetic=False))
    conds = s.conditions(ind)

    def sig(live, cost=0.0026):
        return sa._build_signal(1, "PAPER", False, a, "swing", "long", "4h", ind, conds, cost, HistoryStats(),
                                HistoryStats(), live)
    g = sig(None)
    r = s.research
    assert g.sample_size == r["n"] and g.expected_value_r == pytest.approx(r["ev_r"] + r["cost_r"] - g.cost_r)
    assert "Langzeittest" in g.rationale["model"]["source"] and g.rationale["levels"]["trailing_stop"] is True
    assert sig(None, cost=0.02).expected_value_r < g.expected_value_r        # expensive market -> lower value
    # a bad month must not freeze the rule (it could never recover without new trades)
    assert sig(LiveStats(n=100, mean_r=-0.5, win_rate=.2)).expected_value_r == g.expected_value_r
    assert s.risk_factor == 0.5
    near = s.nearness(compute(Candles("X", "4h", k.t[:-1], k.o[:-1], k.h[:-1], k.l[:-1], k.c[:-1], k.v[:-1])), "long")
    assert 0 < near[0] <= 1 and "30-Tage-Hoch" in near[1]
    sl, tp = s.levels(ind, "short")
    assert (tp[~np.isnan(tp)] > 0).all()


def test_live_connector_reports_readiness():
    """Regression: a missing import was swallowed by an except and the traffic light was always empty."""
    from app import readiness
    from app.api.mcp_live import _readiness
    from app.db import session_scope, set_state

    with session_scope() as s:
        set_state(s, "readiness", readiness.evaluate())
    r = _readiness()
    assert r and r["total"] == len(r["checks"]) == 7


def test_tested_rule_is_stopped_only_by_a_clear_loss():
    from app.agents.performance import PerformanceAnalyst, weekly_t
    from app.db import Position, StrategyState, now, session_scope

    week = 7 * 86400
    noisy = [(i % 12 * week, -1.0 if i % 12 < 7 else 1.0) for i in range(120)]   # losing, but only some bad weeks
    clear = [(i % 12 * week, -0.8 if i % 3 else 0.1) for i in range(120)]
    assert -2 < weekly_t(noisy) < 0 and weekly_t(clear) < -2

    def run(rows):
        with session_scope() as s:
            s.query(Position).delete()
            for i, (t, r) in enumerate(rows):
                s.add(Position(account="PAPER", client_order_id=f"c{i}", symbol="BTCUSDT", asset_class="crypto",
                               side="long", strategy="swing", timeframe="4h", quote_ccy="USD", entry_ref_price=1.0,
                               initial_risk_eur=1.0, entry_fee_eur=0.0, exit_fee_eur=0.0, max_hold_sec=1, qty=1.0,
                               entry_price=1.0, fx_entry=1.0, stop_loss=0.9, take_profit=2.0, status="closed",
                               entry_time=now() - 90 * 86400 + t, exit_time=now() - 80 * 86400 + t, pnl_eur=r,
                               gross_pnl_eur=r, pnl_pct=r, slippage_eur=0.0, r_multiple=r, is_test=False))
        PerformanceAnalyst().run("PAPER")
        with session_scope() as s:
            row = s.get(StrategyState, "swing")
            return row.enabled, row.disabled_reason
    assert run(noisy)[0] is True
    enabled, why = run(clear)
    assert enabled is False and "deutlicher Verlust" in why
