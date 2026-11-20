"""Synthetic market data — ONLY for tests and offline demonstrations.

Whenever this provider is active the whole system books trades on a separate
TEST account and every order/position is flagged ``is_test=True``; these trades
are never counted as real performance.

* ``SyntheticProvider``: deterministic, time-consistent price paths (the same
  minute always has the same price, all timeframes agree), progressing with the
  real clock so the background worker can be exercised end-to-end.
* ``ScenarioProvider``: hand-crafted candle sets plus a controllable clock for the
  controlled integration test (an order *must* be triggered).
"""
from __future__ import annotations

import math
import time
import zlib

import numpy as np

from app.data.base import TF_SECONDS, Candles, DataError, MarketDataProvider, Ticker

SYN_SYMBOLS = [
    "SYNBTC", "SYNETH", "SYNSOL", "SYNXRP", "SYNADA", "SYNDOGE", "SYNAVAX", "SYNLINK", "SYNDOT", "SYNMATIC",
    "SYNLTC", "SYNATOM", "SYNNEAR", "SYNAPT", "SYNARB", "SYNOP", "SYNINJ", "SYNSUI", "SYNSEI", "SYNTIA",
    "SYNFIL", "SYNICP", "SYNRNDR", "SYNFET", "SYNGRT", "SYNAAVE", "SYNUNI", "SYNMKR", "SYNSNX", "SYNCRV",
]


def _seed(symbol: str) -> int:
    return zlib.crc32(symbol.encode())


def _hash_noise(m: np.ndarray, seed: int) -> np.ndarray:
    """Deterministic pseudo random numbers in [-1, 1] for integer minute indices."""
    x = (m.astype(np.uint64) * np.uint64(2654435761) + np.uint64(seed)) & np.uint64(0xFFFFFFFF)
    x ^= x >> np.uint64(13)
    x = (x * np.uint64(1274126177)) & np.uint64(0xFFFFFFFF)
    x ^= x >> np.uint64(16)
    return (x.astype(np.float64) / 2**32) * 2 - 1


class SyntheticProvider(MarketDataProvider):
    name = "synthetic"
    asset_class = "crypto"

    def __init__(self, symbols: list[str] | None = None, clock=None):
        self.symbols = symbols or SYN_SYMBOLS
        from app import clock as _clock

        self.clock = clock or _clock.now
        self._params = {s: self._make_params(s) for s in self.symbols}
        self._cache: dict = {}

    @staticmethod
    def _make_params(symbol: str) -> dict:
        rng = np.random.default_rng(_seed(symbol))
        periods = np.array([45, 130, 360, 900, 2400, 6000, 15000, 43000], dtype=float)  # minutes
        sigma = rng.uniform(0.0006, 0.0014)  # per-minute vol
        amps = sigma * np.sqrt(periods) * rng.uniform(0.5, 1.3, len(periods)) * 0.9
        phases = rng.uniform(0, 2 * math.pi, len(periods))
        base = float(10 ** rng.uniform(-1, 4.6))
        vol = float(10 ** rng.uniform(6.3, 8.5)) / 1440
        return {"periods": periods, "amps": amps, "phases": phases, "base": base, "noise": sigma, "vol": vol,
                "seed": _seed(symbol)}

    def _logp(self, symbol: str, minutes: np.ndarray) -> np.ndarray:
        p = self._params[symbol]
        m = minutes.astype(np.float64)
        s = np.zeros_like(m)
        for a, per, ph in zip(p["amps"], p["periods"], p["phases"]):
            s += a * np.sin(2 * math.pi * m / per + ph)
        s += p["noise"] * 1.5 * _hash_noise(minutes, p["seed"])
        return math.log(p["base"]) + s

    def _volume(self, symbol: str, minutes: np.ndarray, logp: np.ndarray) -> np.ndarray:
        p = self._params[symbol]
        burst = np.maximum(0, np.sin(2 * math.pi * minutes / 377.0 + p["seed"] % 7)) ** 6
        move = np.abs(np.diff(logp, prepend=logp[0])) / p["noise"]
        return p["vol"] * (0.6 + 0.4 * (_hash_noise(minutes, p["seed"] + 1) + 1) + 3 * burst + 0.5 * move)

    def candles(self, symbol: str, tf: str, limit: int = 500) -> Candles:
        if symbol not in self._params:
            raise DataError(f"unknown synthetic symbol {symbol}")
        step = TF_SECONDS[tf]
        now = self.clock()
        last_open = math.floor(now / step) * step
        opens = last_open - step * np.arange(limit - 1, -1, -1)
        key = (symbol, tf, limit, last_open)
        closed = self._cache.get(key)
        if closed is None:
            closed = self._bars(symbol, opens[:-1], step, int(now // 60))
            if len(self._cache) > 400:
                self._cache.clear()
            self._cache[key] = closed
        cur = self._bars(symbol, opens[-1:], step, int(now // 60))
        arr = [np.concatenate([a, b]) for a, b in zip(closed, cur)]
        return Candles(symbol, tf, opens.astype(float), *arr, source="synthetic", fetched_at=now)

    def _bars(self, symbol: str, opens: np.ndarray, step: int, now_min: int):
        if len(opens) == 0:
            z = np.array([], dtype=float)
            return z, z, z, z, z
        mpb = step // 60  # minutes per bar
        mins = (opens[:, None] // 60 + np.arange(mpb)[None, :]).astype(np.int64)
        lp = self._logp(symbol, mins.ravel()).reshape(mins.shape)
        vol = self._volume(symbol, mins.ravel(), lp.ravel()).reshape(mins.shape)
        # the forming bar only contains minutes up to "now"
        mask = mins <= now_min
        lp_masked_hi = np.where(mask, lp, -np.inf)
        lp_masked_lo = np.where(mask, lp, np.inf)
        last_idx = np.maximum(mask.sum(axis=1) - 1, 0)
        o = np.exp(lp[:, 0])
        c = np.exp(lp[np.arange(len(lp)), last_idx])
        wig = np.exp(self._params[symbol]["noise"] * 0.6)
        h = np.exp(lp_masked_hi.max(axis=1)) * wig
        lo = np.exp(lp_masked_lo.min(axis=1)) / wig
        v = np.where(mask, vol, 0).sum(axis=1)
        return o, h, lo, c, v

    def last_price(self, symbol: str) -> tuple[float, float]:
        now = self.clock()
        lp = self._logp(symbol, np.array([int(now // 60)], dtype=np.int64))
        return float(np.exp(lp[0])), now

    def list_tickers(self) -> list[Ticker]:
        out = []
        now = self.clock()
        for s in self.symbols:
            c = self.candles(s, "1h", 25)
            price = float(c.c[-1])
            out.append(Ticker(symbol=s, asset_class="crypto", price=price, change_pct=(price / c.o[0] - 1) * 100,
                              quote_volume=float(c.v[-24:].sum()), high=float(c.h.max()), low=float(c.l.min()),
                              quote_ccy="USD", ts=now, extra={"synthetic": True}))
        return out

    def quote_ccy(self, symbol: str) -> str:
        return "USD"


class ScenarioProvider(MarketDataProvider):
    """Serves pre-built candles; ``clock`` decides which bars are 'visible'."""

    name = "scenario"
    asset_class = "crypto"

    def __init__(self, series: dict[str, Candles], clock: list[float]):
        # series: symbol -> 1m candles; higher timeframes are aggregated on the fly
        self.series = series
        self._clock = clock  # single-element list so tests can move time

    @property
    def now(self) -> float:
        return self._clock[0]

    def _visible(self, symbol: str) -> Candles:
        base = self.series[symbol]
        n = int(np.searchsorted(base.t, self.now - 60, side="right"))  # minute bars fully closed by now
        return base.slice(0, max(n, 1))

    def candles(self, symbol: str, tf: str, limit: int = 500) -> Candles:
        from app.data.base import resample

        if symbol not in self.series:
            raise DataError(f"unknown scenario symbol {symbol}")
        c = self._visible(symbol)
        if tf != "1m":
            c = resample(c, tf)
            c.timeframe = tf
        if len(c) > limit:
            c = c.slice(len(c) - limit, len(c))
        c.fetched_at = self.now
        return c

    def last_price(self, symbol: str) -> tuple[float, float]:
        c = self._visible(symbol)
        return float(c.c[-1]), self.now

    def list_tickers(self) -> list[Ticker]:
        out = []
        for s in self.series:
            c = self._visible(s)
            day = c.slice(max(0, len(c) - 1440), len(c))
            out.append(Ticker(symbol=s, asset_class="crypto", price=float(c.c[-1]),
                              change_pct=(float(c.c[-1]) / float(day.o[0]) - 1) * 100,
                              quote_volume=float(day.v.sum()), high=float(day.h.max()),
                              low=float(day.l.min()), quote_ccy="USD", ts=self.now, extra={"scenario": True}))
        return out
