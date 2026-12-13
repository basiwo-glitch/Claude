"""Strategy rules and the historical replay used as probability model."""
import numpy as np

from app.data.base import Candles
from app.data.synthetic import SyntheticProvider
from app.indicators import compute
from app.strategies import STRATEGIES
from app.strategies.base import Strategy, wilson


class FixedLevels(Strategy):
    """Test strategy: enters on given bars with fixed SL/TP distances."""
    name = "fixed"
    max_hold_bars = 5
    warmup = 0

    def __init__(self, bars, sl=1.0, tp=2.0):
        self.bars, self.sl, self.tp = bars, sl, tp

    def conditions(self, ind):
        return []

    def entries(self, ind, conds=None):
        e = np.zeros(len(ind), dtype=bool)
        e[self.bars] = True
        return e, np.zeros(len(ind), dtype=bool)

    def levels(self, ind, side):
        return ind.c - self.sl, ind.c + self.tp


def mk(o, h, l, c):
    n = len(c)
    return compute(Candles("T", "1h", np.arange(n) * 3600.0, np.array(o, float), np.array(h, float),
                           np.array(l, float), np.array(c, float), np.ones(n)))


def test_replay_take_profit_and_stop_first_rule():
    # bar0 entry @100 (SL 99, TP 102). bar1 touches both 98.5 and 102.5 -> stop assumed first
    ind = mk([100, 100], [100, 102.5], [100, 98.5], [100, 101])
    s = FixedLevels([0]).replay(ind, "long", 0.0)
    assert s.n == 1 and s.sl_hits == 1 and abs(s.r_values[0] - (-1.0)) < 1e-9


def test_replay_gap_through_stop_fills_at_open():
    ind = mk([100, 97], [100, 97.5], [100, 96], [100, 97])
    s = FixedLevels([0]).replay(ind, "long", 0.0)
    assert abs(s.r_values[0] - (-3.0)) < 1e-9  # filled at open 97, risk 1


def test_replay_tp_costs_and_time_exit():
    ind = mk([100, 100, 101], [100, 101, 102.2], [100, 99.5, 100.5], [100, 100.5, 102])
    s = FixedLevels([0]).replay(ind, "long", cost_frac=0.002)
    assert s.tp_hits == 1 and abs(s.r_values[0] - (2.0 - 0.2)) < 1e-9  # 0.2 % of 100 = 0.2 = 0.2 R
    # time exit after 5 bars at close
    c = [100, 100.2, 100.1, 100.3, 100.2, 100.4, 100.6]
    ind = mk(c, [x + 0.1 for x in c], [x - 0.1 for x in c], c)
    s = FixedLevels([0]).replay(ind, "long", 0.0)
    assert s.time_exits == 1 and abs(s.r_values[0] - 0.4) < 1e-9


def test_replay_ignores_unresolved_and_overlapping_trades():
    c = [100, 100.2, 100.1, 100.3]
    ind = mk(c, [x + 0.1 for x in c], [x - 0.1 for x in c], c)
    s = FixedLevels([0, 1, 2]).replay(ind, "long", 0.0)
    assert s.n == 0  # nothing resolved within the data -> no look-ahead, no invented outcome


def test_wilson_interval():
    lo, hi = wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert wilson(0, 0) == (0.0, 1.0)


def test_all_strategies_run_on_data_and_explain_conditions():
    p = SyntheticProvider(symbols=["SYNBTC"])
    for name, st in STRATEGIES.items():
        ind = compute(p.candles("SYNBTC", st.timeframe("crypto"), 1000).closed())
        conds = st.conditions(ind)
        lo, sh = st.entries(ind, conds)
        assert lo.shape == sh.shape == (len(ind),)
        assert not (lo[: st.warmup].any() or sh[: st.warmup].any())
        ex = st.explain(ind, len(ind) - 1, "long", conds)
        assert len(ex) == len(conds) and all("met" in e for e in ex)
        sl, tp = st.levels(ind, "long")
        i = len(ind) - 1
        assert sl[i] < ind.c[i] < tp[i]
        sl, tp = st.levels(ind, "short")
        assert tp[i] < ind.c[i] < sl[i]
        stats = st.replay(ind, "long", 0.002)
        assert stats.n == len(stats.r_values)


def test_blended_ev_moves_from_replay_to_live():
    from app.agents.strategist import PRIOR_STRENGTH, blended_ev

    assert blended_ev(0.4, 0, -0.5) == 0.4
    ev10 = blended_ev(0.4, 10, -0.5)
    assert abs(ev10 - (10 * -0.5 + PRIOR_STRENGTH * 0.4) / (10 + PRIOR_STRENGTH)) < 1e-12
    assert -0.5 < blended_ev(0.4, 200, -0.5) < -0.4  # many live trades dominate
    assert blended_ev(None, 7, 0.2) == 0.2


def test_trailing_stop_locks_in_profit():
    from app.strategies.base import trail_stop

    # long, entry 100, initial stop 98 (risk 2)
    assert trail_stop("long", 100, 98, 2, 101) == 98          # not yet +1 R
    assert trail_stop("long", 100, 98, 2, 102) == 100         # +1 R -> break-even
    assert trail_stop("long", 100, 100, 2, 105) == 103       # follows at the risk distance
    assert trail_stop("long", 100, 103, 2, 104) == 103       # never moves back
    assert trail_stop("short", 100, 102, 2, 97) == 99


def test_replay_with_trailing_turns_reversal_into_win():
    # entry 100, SL 99 (risk 1), TP 102; price runs to 101.8 then falls back through the entry
    c = [100, 100.9, 101.8, 100.5, 99.0]
    h = [100, 101.0, 101.9, 101.0, 100.0]
    l = [100, 100.4, 101.0, 99.5, 98.5]
    ind = mk(c, h, l, c)
    base = FixedLevels([0], sl=1, tp=2).replay(ind, "long", 0.0)
    trail = FixedLevels([0], sl=1, tp=2).replay(ind, "long", 0.0, trail=True)
    assert base.r_values[0] == -1.0
    assert trail.trail_exits == 1 and trail.r_values[0] > 0  # stop was at 100.9 when the price fell


def test_daily_trend_filter():
    import numpy as np

    from app.data.base import Candles
    from app.indicators import compute
    from app.strategies.base import daily_trend_at, htf_allows

    n = 120
    c = np.linspace(100, 50, n)  # falling daily trend
    d = compute(Candles("X", "1d", np.arange(n) * 86400.0, c, c * 1.01, c * 0.99, c, np.ones(n)))
    tr = daily_trend_at(d, np.array([n * 86400.0, 10.0]))
    assert tr[0] == -1 and tr[1] == 0  # before the first closed daily bar: unknown
    assert not htf_allows(tr, "long")[0] and htf_allows(tr, "short")[0]


def test_session_filter_blocks_hours():
    import copy
    from datetime import datetime, timezone

    import numpy as np

    from app.data.synthetic import SyntheticProvider
    from app.indicators import compute
    from app.strategies import STRATEGIES
    from app.strategies.base import berlin_hours, close_times

    ind = compute(SyntheticProvider(symbols=["SYNX"]).candles("SYNX", "1h", 1000).closed())
    base = STRATEGIES["mean_reversion"]
    lo, sh = base.entries(ind)
    s = copy.copy(base)
    s.skip_hours = (16, 17, 18, 19)
    lo2, sh2 = s.entries(ind)
    hours = berlin_hours(close_times(ind))
    blocked = np.isin(hours, [16, 17, 18, 19])
    assert not (lo2 & blocked).any() and not (sh2 & blocked).any()
    assert ((lo & ~blocked) == lo2).all() and ((sh & ~blocked) == sh2).all()
    winter = datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc).timestamp()
    summer = datetime(2026, 7, 12, 15, 0, tzinfo=timezone.utc).timestamp()
    assert list(berlin_hours(np.array([winter, summer]))) == [16, 17]


def test_replay_charges_short_carry_by_holding_time():
    from app.data.synthetic import SyntheticProvider
    from app.engine.costs import carry_frac_per_hour
    from app.indicators import compute
    from app.strategies import STRATEGIES

    ind = compute(SyntheticProvider(symbols=["SYNX"]).candles("SYNX", "1h", 1000).closed())
    s = STRATEGIES["trend"]
    a = s.replay(ind, "short", 0.002)
    b = s.replay(ind, "short", 0.002, carry_per_hour=carry_frac_per_hour("crypto", "short"))
    assert a.r_values and len(a.r_values) == len(b.r_values)
    assert all(y < x for x, y in zip(a.r_values, b.r_values))
    assert carry_frac_per_hour("crypto", "long") == 0.0
