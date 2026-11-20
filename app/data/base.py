"""Common market data types and provider interface."""
from __future__ import annotations

import time

from app import clock
from dataclasses import dataclass, field

import numpy as np

TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h", "1d"]


class DataError(Exception):
    pass


class StaleDataError(DataError):
    pass


@dataclass
class Candles:
    symbol: str
    timeframe: str
    t: np.ndarray  # open time, epoch seconds
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray  # noqa: E741
    c: np.ndarray
    v: np.ndarray
    source: str = ""
    fetched_at: float = field(default_factory=lambda: clock.now())

    def __len__(self) -> int:
        return len(self.t)

    @property
    def tf_sec(self) -> int:
        return TF_SECONDS[self.timeframe]

    def last_close_time(self) -> float:
        return float(self.t[-1]) + self.tf_sec if len(self) else 0.0

    def closed(self, now: float | None = None) -> "Candles":
        """Drop the still-forming last candle (strategies only act on closed bars)."""
        now = now or clock.now()
        if len(self) and float(self.t[-1]) + self.tf_sec > now + 1:
            return self.slice(0, len(self) - 1)
        return self

    def slice(self, a: int, b: int) -> "Candles":
        return Candles(self.symbol, self.timeframe, self.t[a:b], self.o[a:b], self.h[a:b], self.l[a:b],
                       self.c[a:b], self.v[a:b], self.source, self.fetched_at)

    def is_stale(self, now: float | None = None, grace_bars: float = 2.0) -> bool:
        """True if the newest candle is older than expected for this timeframe."""
        now = now or clock.now()
        if not len(self):
            return True
        return now - float(self.t[-1]) > self.tf_sec * (1 + grace_bars) + 60

    def to_list(self, n: int | None = None) -> list[dict]:
        idx = range(max(0, len(self) - n) if n else 0, len(self))
        return [
            {"time": int(self.t[i]), "open": float(self.o[i]), "high": float(self.h[i]), "low": float(self.l[i]),
             "close": float(self.c[i]), "volume": float(self.v[i])}
            for i in idx
        ]

    @staticmethod
    def from_rows(symbol: str, tf: str, rows: list[tuple], source: str = "") -> "Candles":
        """rows: (t, o, h, l, c, v) with None values already removed."""
        if not rows:
            z = np.array([], dtype=float)
            return Candles(symbol, tf, z, z, z, z, z, z, source)
        a = np.array(rows, dtype=float)
        return Candles(symbol, tf, a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5], source)


def resample(c: Candles, tf: str) -> Candles:
    """Aggregate candles to a higher timeframe (used for 4h on stocks)."""
    step = TF_SECONDS[tf]
    if not len(c):
        return Candles(c.symbol, tf, c.t, c.o, c.h, c.l, c.c, c.v, c.source)
    buckets = (c.t // step) * step
    starts = np.concatenate([[0], np.nonzero(np.diff(buckets))[0] + 1])
    ends = np.concatenate([starts[1:], [len(c)]])
    return Candles(c.symbol, tf, buckets[starts].astype(float), c.o[starts], np.maximum.reduceat(c.h, starts),
                   np.minimum.reduceat(c.l, starts), c.c[ends - 1], np.add.reduceat(c.v, starts), c.source,
                   c.fetched_at)


@dataclass
class Ticker:
    symbol: str
    asset_class: str  # crypto | stock
    price: float
    change_pct: float  # 24h for crypto, vs previous close for stocks
    quote_volume: float  # in quote currency (24h / last session)
    high: float
    low: float
    quote_ccy: str
    ts: float  # time of last price
    avg_volume_ratio: float | None = None  # session volume vs average (stocks)
    market_open: bool = True
    extra: dict = field(default_factory=dict)


class MarketDataProvider:
    name = "base"
    asset_class = "crypto"

    def list_tickers(self) -> list[Ticker]:
        raise NotImplementedError

    def candles(self, symbol: str, tf: str, limit: int = 500) -> Candles:
        raise NotImplementedError

    def last_price(self, symbol: str) -> tuple[float, float]:
        """(price, timestamp)"""
        raise NotImplementedError

    def quote_ccy(self, symbol: str) -> str:
        return "USD"

    def is_market_open(self, symbol: str, now: float | None = None) -> bool:
        return True

    def health(self) -> dict:
        return {}
