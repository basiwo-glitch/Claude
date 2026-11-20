"""Stock data via Yahoo Finance's public chart endpoint (no key).

Yahoo is an unofficial source with rate limits, so requests are throttled
(2 req/s), cached and spread over two hosts. Intraday data is delayed for some
exchanges; the staleness checks in the risk manager reject trades on data that
is too old. A keyed provider (e.g. Alpaca, Polygon) can be added by implementing
MarketDataProvider.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from app.config import get_settings
from app.data.base import TF_SECONDS, Candles, DataError, MarketDataProvider, Ticker, resample
from app.data.http import CircuitOpen, HttpError, ResilientHttp, shared_http

log = logging.getLogger(__name__)

HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]
# interval -> (yahoo interval, range able to hold ~limit bars)
TF_MAP = {
    "1m": ("1m", "5d"),
    "5m": ("5m", "60d"),
    "15m": ("15m", "60d"),
    "1h": ("60m", "730d"),
    "4h": ("60m", "730d"),  # resampled
    "1d": ("1d", "5y"),
}


class YahooProvider(MarketDataProvider):
    name = "yahoo"
    asset_class = "stock"

    def __init__(self, http: ResilientHttp | None = None, universe: list[str] | None = None):
        st = get_settings()
        self.http = http or shared_http()
        self.universe = universe or st.stock_universe
        self._meta: dict[str, dict] = {}
        self._cache: dict[tuple[str, str], tuple[float, Candles]] = {}
        self._lock = threading.Lock()
        self._preferred = 0

    def _chart(self, symbol: str, interval: str, rng: str) -> dict:
        errors = []
        for k in range(len(HOSTS)):
            idx = (self._preferred + k) % len(HOSTS)
            url = f"{HOSTS[idx]}/v8/finance/chart/{symbol}"
            try:
                data = self.http.get_json(url, params={"interval": interval, "range": rng, "includePrePost": "false"})
                self._preferred = idx
                res = (data.get("chart") or {}).get("result")
                if not res:
                    err = (data.get("chart") or {}).get("error")
                    raise DataError(f"yahoo: no result for {symbol}: {err}")
                return res[0]
            except (CircuitOpen, HttpError) as e:
                errors.append(str(e))
                if isinstance(e, HttpError) and e.status == 404:
                    break
        raise DataError(f"yahoo unavailable for {symbol}: " + " | ".join(errors[-2:]))

    def _parse(self, symbol: str, tf: str, res: dict) -> Candles:
        meta = res.get("meta", {})
        with self._lock:
            self._meta[symbol] = meta
        ts = res.get("timestamp") or []
        q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        rows = []
        for i, t in enumerate(ts):
            try:
                o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
            except (KeyError, IndexError):
                continue
            if None in (o, h, l, c):
                continue
            rows.append((float(t), float(o), float(h), float(l), float(c), float(v or 0.0)))
        return Candles.from_rows(symbol, tf, rows, source="yahoo")

    def quote_ccy(self, symbol: str) -> str:
        meta = self._meta.get(symbol)
        if meta and meta.get("currency"):
            return str(meta["currency"]).upper()
        if symbol.endswith((".DE", ".F", ".PA", ".AS", ".MI", ".MC")):
            return "EUR"
        return "USD"

    def candles(self, symbol: str, tf: str, limit: int = 500) -> Candles:
        key = (symbol, tf)
        ttl = min(TF_SECONDS[tf] / 2, 120)
        with self._lock:
            hit = self._cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            c = hit[1]
        else:
            interval, rng = TF_MAP[tf]
            res = self._chart(symbol, interval, rng)
            c = self._parse(symbol, "1h" if tf == "4h" else tf, res)
            if tf == "4h":
                c = resample(c, "4h")
            with self._lock:
                self._cache[key] = (time.time(), c)
        if len(c) > limit:
            c = c.slice(len(c) - limit, len(c))
        return c

    def last_price(self, symbol: str) -> tuple[float, float]:
        res = self._chart(symbol, "1m", "1d")
        meta = res.get("meta", {})
        with self._lock:
            self._meta[symbol] = meta
        price = meta.get("regularMarketPrice")
        t = meta.get("regularMarketTime")
        if price is None or t is None:
            raise DataError(f"yahoo: no price for {symbol}")
        return float(price), float(t)

    def is_market_open(self, symbol: str, now: float | None = None) -> bool:
        now = now or time.time()
        meta = self._meta.get(symbol)
        if not meta:
            return False
        per = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
        start, end = per.get("start"), per.get("end")
        if start is None or end is None:
            return False
        last = meta.get("regularMarketTime") or 0
        return start <= now <= end and now - last < 15 * 60

    def _daily_ticker(self, symbol: str) -> Ticker | None:
        try:
            res = self._chart(symbol, "1d", "3mo")
        except DataError as e:
            log.debug("yahoo ticker %s failed: %s", symbol, e)
            return None
        c = self._parse(symbol, "1d", res)
        meta = res.get("meta", {})
        if len(c) < 5:
            return None
        price = float(meta.get("regularMarketPrice") or c.c[-1])
        prev = float(meta.get("chartPreviousClose") or c.c[-2])
        # previous close = close of the bar before today
        prev_close = float(c.c[-2]) if len(c) >= 2 else prev
        vol_today = float(c.v[-1])
        avg_vol = float(np.mean(c.v[-21:-1])) if len(c) > 21 else float(np.mean(c.v[:-1]))
        with self._lock:
            self._cache[(symbol, "1d")] = (time.time(), c)
        return Ticker(
            symbol=symbol, asset_class="stock", price=price,
            change_pct=(price / prev_close - 1) * 100 if prev_close else 0.0,
            quote_volume=vol_today * price, high=float(c.h[-1]), low=float(c.l[-1]),
            quote_ccy=self.quote_ccy(symbol), ts=float(meta.get("regularMarketTime") or c.t[-1]),
            avg_volume_ratio=(vol_today / avg_vol) if avg_vol > 0 else None,
            market_open=self.is_market_open(symbol),
            extra={"exchange": meta.get("exchangeName"), "name": meta.get("shortName") or meta.get("longName")},
        )

    def list_tickers(self) -> list[Ticker]:
        with ThreadPoolExecutor(max_workers=4) as ex:
            res = list(ex.map(self._daily_ticker, self.universe))
        out = [t for t in res if t is not None]
        if self.universe and not out:
            raise DataError("yahoo: no stock data could be loaded")
        return out
