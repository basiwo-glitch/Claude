"""Lookahead-bias check (idea from freqtrade's lookahead-analysis).

A signal at bar i may only depend on bars 0..i. We compute every strategy on the full history and again on
histories cut off at several points: the signals up to the cut must be identical. If a strategy (or an
indicator) peeked into the future, the backtest would look better than live trading ever could.
"""
from dataclasses import replace

import numpy as np
import pytest

from app.data.synthetic import SyntheticProvider
from app.indicators import compute
from app.strategies import STRATEGIES
from app.strategies.base import daily_trend_at


def _cut(c, k):
    return replace(c, t=c.t[:k], o=c.o[:k], h=c.h[:k], l=c.l[:k], c=c.c[:k], v=c.v[:k])


@pytest.mark.parametrize("tf", ["15m", "1h", "4h", "1d"])
@pytest.mark.parametrize("name", sorted(STRATEGIES))
def test_no_lookahead_in_entries(name, tf):
    full = SyntheticProvider(symbols=["SYNX"]).candles("SYNX", tf, 1000).closed()
    strat = STRATEGIES[name]
    lo_f, sh_f = strat.entries(compute(full))
    n = len(full)
    for k in (n // 3, n // 2, (3 * n) // 4, n - 7):
        lo_k, sh_k = strat.entries(compute(_cut(full, k)))
        bad = np.flatnonzero((lo_k != lo_f[:k]) | (sh_k != sh_f[:k]))
        assert bad.size == 0, f"{name} {tf}: signal at bar {bad[:5]} changes when future bars are added"


def test_no_lookahead_in_daily_trend_filter():
    p = SyntheticProvider(symbols=["SYNX"])
    daily = p.candles("SYNX", "1d", 400).closed()
    h1 = p.candles("SYNX", "1h", 1000).closed()
    close_t = h1.t + 3600
    full = daily_trend_at(compute(daily), close_t)
    for k in (len(daily) // 2, len(daily) - 3):
        part = daily_trend_at(compute(_cut(daily, k)), close_t)
        known = close_t < daily.t[k - 1] + 86400 + 1  # times at which only the first k daily bars had closed
        assert (part[known] == full[known]).all()
