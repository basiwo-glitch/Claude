"""MarketData hub: routes symbols to providers, caches candles, tracks feed health."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from app import clock as _clock
from app.config import Settings, get_settings
from app.data.base import TF_SECONDS, Candles, DataError, MarketDataProvider, Ticker
from app.data.fx import FxService
from app.data.http import shared_http

log = logging.getLogger(__name__)


@dataclass
class FeedHealth:
    last_ok: float | None = None
    last_error: str | None = None
    last_error_at: float | None = None
    ok_count: int = 0
    error_count: int = 0
    last_tickers: int = 0
    last_latency_ms: float | None = None


@dataclass
class MarketData:
    providers: dict[str, MarketDataProvider]  # asset_class -> provider
    fx: FxService
    synthetic: bool = False
    feed: dict[str, FeedHealth] = field(default_factory=dict)
    _symbol_class: dict[str, str] = field(default_factory=dict)
    _cache: dict[tuple[str, str, int], tuple[float, Candles]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    clock: callable = _clock.now

    def _ok(self, name: str, latency: float, n: int | None = None) -> None:
        f = self.feed.setdefault(name, FeedHealth())
        f.last_ok = time.time()
        f.ok_count += 1
        f.last_latency_ms = round(latency * 1000, 1)
        if n is not None:
            f.last_tickers = n

    def _err(self, name: str, e: Exception) -> None:
        f = self.feed.setdefault(name, FeedHealth())
        f.last_error = str(e)[:300]
        f.last_error_at = time.time()
        f.error_count += 1

    def provider_for(self, symbol: str, asset_class: str | None = None) -> MarketDataProvider:
        ac = asset_class or self._symbol_class.get(symbol)
        if ac is None:
            if "crypto" in self.providers and (symbol.endswith(("USDT", "USDC", "BTC")) or self.synthetic):
                ac = "crypto"
            elif "stock" in self.providers:
                ac = "stock"
            else:
                ac = next(iter(self.providers))
        if ac not in self.providers:
            raise DataError(f"no provider for asset class {ac}")
        return self.providers[ac]

    def tickers(self) -> tuple[list[Ticker], dict[str, str]]:
        """All tickers from all providers. Returns (tickers, errors_by_provider)."""
        out: list[Ticker] = []
        errors: dict[str, str] = {}
        for ac, p in self.providers.items():
            t0 = time.time()
            try:
                ts = p.list_tickers()
                self._ok(p.name, time.time() - t0, len(ts))
                for t in ts:
                    self._symbol_class[t.symbol] = ac
                out.extend(ts)
            except Exception as e:  # noqa: BLE001
                self._err(p.name, e)
                errors[p.name] = str(e)[:300]
                log.warning("tickers from %s failed: %s", p.name, e)
        return out, errors

    def candles(self, symbol: str, tf: str, limit: int = 500, asset_class: str | None = None,
                max_age: float | None = None) -> Candles:
        key = (symbol, tf, limit)
        ttl = max_age if max_age is not None else min(TF_SECONDS[tf] / 3, 60)
        with self._lock:
            hit = self._cache.get(key)
        if hit and self.clock() - hit[0] < ttl:
            return hit[1]
        p = self.provider_for(symbol, asset_class)
        t0 = time.time()
        try:
            c = p.candles(symbol, tf, limit)
        except Exception as e:
            self._err(p.name, e)
            raise
        self._ok(p.name, time.time() - t0)
        if not len(c):
            raise DataError(f"no candles for {symbol} {tf}")
        with self._lock:
            self._cache[key] = (self.clock(), c)
            if len(self._cache) > 2000:
                for k in sorted(self._cache, key=lambda k: self._cache[k][0])[:500]:
                    self._cache.pop(k, None)
        return c

    def last_price(self, symbol: str, asset_class: str | None = None) -> tuple[float, float]:
        p = self.provider_for(symbol, asset_class)
        t0 = time.time()
        try:
            r = p.last_price(symbol)
        except Exception as e:
            self._err(p.name, e)
            raise
        self._ok(p.name, time.time() - t0)
        return r

    def quote_ccy(self, symbol: str, asset_class: str | None = None) -> str:
        return self.provider_for(symbol, asset_class).quote_ccy(symbol)

    def is_market_open(self, symbol: str, asset_class: str | None = None) -> bool:
        return self.provider_for(symbol, asset_class).is_market_open(symbol, self.clock())

    def eur_per(self, ccy: str) -> float:
        return self.fx.eur_per(ccy)

    def health(self) -> dict:
        out = {}
        for name, f in self.feed.items():
            out[name] = {
                "last_ok": f.last_ok, "last_error": f.last_error, "last_error_at": f.last_error_at,
                "ok_count": f.ok_count, "error_count": f.error_count, "last_tickers": f.last_tickers,
                "latency_ms": f.last_latency_ms,
            }
        return {"feeds": out, "http": shared_http().snapshot(), "fx": self.fx.snapshot(), "synthetic": self.synthetic}


def build_market_data(settings: Settings | None = None) -> MarketData:
    st = settings or get_settings()
    if st.is_synthetic:
        from app.data.synthetic import SyntheticProvider

        return MarketData(providers={"crypto": SyntheticProvider()}, fx=FxService(fixed={"USD": 0.92}), synthetic=True)
    providers: dict[str, MarketDataProvider] = {}
    if st.enable_crypto:
        from app.data.binance import BinanceProvider

        providers["crypto"] = BinanceProvider()
    if st.enable_stocks:
        from app.data.yahoo import YahooProvider

        providers["stock"] = YahooProvider()
    return MarketData(providers=providers, fx=FxService(binance_hosts=st.binance_hosts))
