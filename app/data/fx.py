"""FX conversion into the account currency (EUR)."""
from __future__ import annotations

import logging
import time

from app.data.base import DataError
from app.data.http import ResilientHttp, shared_http

log = logging.getLogger(__name__)


class FxService:
    """Returns EUR per 1 unit of a currency. USDT is treated as USD."""

    def __init__(self, http: ResilientHttp | None = None, binance_hosts: list[str] | None = None,
                 fixed: dict[str, float] | None = None, ttl: float = 600):
        self.http = http or shared_http()
        self.binance_hosts = binance_hosts or ["https://api.binance.com", "https://data-api.binance.vision"]
        self.fixed = fixed  # used by tests / synthetic mode
        self.ttl = ttl
        self._cache: dict[str, tuple[float, float, str]] = {}  # ccy -> (ts, rate, source)

    def eur_per(self, ccy: str) -> float:
        ccy = ccy.upper()
        if ccy in ("EUR",):
            return 1.0
        if ccy == "USDT":
            ccy = "USD"
        if self.fixed is not None:
            if ccy in self.fixed:
                return self.fixed[ccy]
            raise DataError(f"no fixed fx for {ccy}")
        hit = self._cache.get(ccy)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        try:
            rate, src = self._fetch(ccy)
            self._cache[ccy] = (time.time(), rate, src)
            return rate
        except Exception as e:
            if hit and time.time() - hit[0] < 24 * 3600:
                log.warning("fx %s refresh failed (%s) - using cached rate from %.0f min ago", ccy, e,
                            (time.time() - hit[0]) / 60)
                return hit[1]
            raise DataError(f"fx rate EUR/{ccy} unavailable: {e}") from e

    def _fetch(self, ccy: str) -> tuple[float, str]:
        errors = []
        if ccy == "USD":
            for host in self.binance_hosts:
                try:
                    d = self.http.get_json(f"{host}/api/v3/ticker/price", params={"symbol": "EURUSDT"})
                    p = float(d["price"])
                    if 0.5 < p < 2.5:
                        return 1.0 / p, "binance EURUSDT"
                except Exception as e:  # noqa: BLE001
                    errors.append(str(e))
        for host in ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"):
            try:
                d = self.http.get_json(f"{host}/v8/finance/chart/EUR{ccy}=X", params={"interval": "1d", "range": "5d"})
                p = float(d["chart"]["result"][0]["meta"]["regularMarketPrice"])
                if p > 0:
                    return 1.0 / p, f"yahoo EUR{ccy}=X"
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
        raise DataError("; ".join(errors[-2:]))

    def snapshot(self) -> dict:
        return {k: {"rate": v[1], "age_sec": round(time.time() - v[0]), "source": v[2]} for k, v in self._cache.items()}
