"""Binance spot public market data (no API key needed).

Fail-over across several hosts. data-api.binance.vision is Binance's public
market-data-only endpoint and also works where api.binance.com is geo-blocked
(HTTP 451, e.g. US cloud regions).
"""
from __future__ import annotations

import logging
import re
import time

from app.config import get_settings
from app.data.base import Candles, DataError, MarketDataProvider, Ticker
from app.data.http import CircuitOpen, HttpError, ResilientHttp, shared_http

log = logging.getLogger(__name__)

STABLE_BASES = {
    "USDC", "FDUSD", "TUSD", "BUSD", "DAI", "USDP", "PAX", "UST", "USDD", "AEUR", "EUR", "EURI", "GBP", "USDE",
    "XUSD", "PYUSD", "USD1", "BFUSD", "RLUSD", "USDS", "TRY", "BRL", "ARS", "ZAR", "JPY", "PLN", "RON", "UAH",
    "PAXG", "WBTC", "WBETH", "BNSOL", "SUSD",
}
LEVERAGED = re.compile(r"(UP|DOWN|BULL|BEAR)$")
TF_MAP = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}


class BinanceProvider(MarketDataProvider):
    name = "binance"
    asset_class = "crypto"

    def __init__(self, http: ResilientHttp | None = None, hosts: list[str] | None = None, quote: str | None = None):
        st = get_settings()
        self.http = http or shared_http()
        self.hosts = hosts or st.binance_hosts
        self.quote = quote or st.crypto_quote
        self._preferred = 0
        self._ticker_cache: tuple[float, list[Ticker]] | None = None

    # --------------------------------------------------------------------------
    def _get(self, path: str, params: dict | None = None, cost: float = 1.0):
        errors = []
        n = len(self.hosts)
        for k in range(n):
            idx = (self._preferred + k) % n
            base = self.hosts[idx]
            try:
                data = self.http.get_json(base + path, params=params, cost=cost)
                if idx != self._preferred:
                    log.info("binance: switched to host %s", base)
                    self._preferred = idx
                return data
            except CircuitOpen as e:
                errors.append(str(e))
                continue
            except HttpError as e:
                errors.append(f"{base}: {e}")
                # 400 = bad symbol/params -> other hosts will say the same
                if e.status == 400:
                    break
                continue
        raise DataError("binance unavailable: " + " | ".join(errors[-3:]))

    def quote_ccy(self, symbol: str) -> str:
        return "USD"  # USDT ~ USD; FX conversion handled in app.data.fx

    # --------------------------------------------------------------------------
    def list_tickers(self) -> list[Ticker]:
        if self._ticker_cache and time.time() - self._ticker_cache[0] < 20:
            return self._ticker_cache[1]
        data = self._get("/api/v3/ticker/24hr", cost=40)
        now = time.time()
        out: list[Ticker] = []
        for d in data:
            sym = d.get("symbol", "")
            if not sym.endswith(self.quote):
                continue
            base = sym[: -len(self.quote)]
            if base in STABLE_BASES or LEVERAGED.search(base) or not base or not re.fullmatch(r"[A-Z0-9]{2,15}", base):
                continue
            try:
                close_time = float(d["closeTime"]) / 1000.0
                if now - close_time > 3600 or int(d.get("count", 0)) == 0:
                    continue  # delisted / halted
                price = float(d["lastPrice"])
                if price <= 0:
                    continue
                out.append(Ticker(
                    symbol=sym, asset_class="crypto", price=price, change_pct=float(d["priceChangePercent"]),
                    quote_volume=float(d["quoteVolume"]), high=float(d["highPrice"]), low=float(d["lowPrice"]),
                    quote_ccy="USD", ts=close_time, market_open=True,
                    extra={"trades": int(d.get("count", 0))},
                ))
            except (KeyError, ValueError, TypeError):
                continue
        self._ticker_cache = (time.time(), out)
        return out

    def candles(self, symbol: str, tf: str, limit: int = 500, start_time: float | None = None) -> Candles:
        params = {"symbol": symbol, "interval": TF_MAP[tf], "limit": min(int(limit), 1000)}
        if start_time:
            params["startTime"] = int(start_time * 1000)
        cost = 1 if limit <= 100 else 2 if limit <= 500 else 5
        data = self._get("/api/v3/klines", params=params, cost=cost)
        rows = []
        for k in data:
            try:
                rows.append((float(k[0]) / 1000.0, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[7])))
            except (IndexError, ValueError, TypeError):
                continue
        # volume = quote volume (USDT) so it is comparable across coins
        return Candles.from_rows(symbol, tf, rows, source="binance")

    def last_price(self, symbol: str) -> tuple[float, float]:
        data = self._get("/api/v3/ticker/price", params={"symbol": symbol}, cost=2)
        return float(data["price"]), time.time()

    def health(self) -> dict:
        return {"preferred_host": self.hosts[self._preferred] if self.hosts else None}
