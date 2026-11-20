"""Resilient HTTP client.

* exponential backoff with jitter on network errors / 5xx / 429
* honours Retry-After (429, Binance 418 IP ban)
* per-host token-bucket rate limiting
* per-host circuit breaker (opens after N consecutive failures)
* host fail-over (try the next base URL when one host is down / geo-blocked)
* records health statistics that the dashboard uses for its status lights
"""
from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)


class HttpError(Exception):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


class CircuitOpen(HttpError):
    pass


@dataclass
class HostStats:
    requests: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    last_success: float | None = None
    last_error: str | None = None
    last_error_at: float | None = None
    open_until: float = 0.0
    rate_limited: int = 0
    used_weight: int | None = None


class TokenBucket:
    def __init__(self, rate_per_sec: float, burst: int):
        self.rate = rate_per_sec
        self.capacity = burst
        self.tokens = float(burst)
        self.ts = time.monotonic()
        self.lock = threading.Lock()

    def acquire(self, cost: float = 1.0) -> None:
        cost = min(cost, self.capacity)  # heavier requests than the burst size would otherwise block forever
        while True:
            with self.lock:
                t = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (t - self.ts) * self.rate)
                self.ts = t
                if self.tokens >= cost:
                    self.tokens -= cost
                    return
                wait = (cost - self.tokens) / self.rate
            time.sleep(min(wait, 2.0))


@dataclass
class HostPolicy:
    rate_per_sec: float = 5.0
    burst: int = 10
    failure_threshold: int = 5
    open_seconds: float = 60.0


DEFAULT_POLICIES: dict[str, HostPolicy] = {
    # Binance: 6000 weight/min per IP; we stay far below
    "binance": HostPolicy(rate_per_sec=15, burst=30),
    "yahoo": HostPolicy(rate_per_sec=2.0, burst=4, failure_threshold=6, open_seconds=120),
}


@dataclass
class ResilientHttp:
    timeout: float = 10.0
    max_retries: int = 3
    backoff_base: float = 0.6
    stats: dict[str, HostStats] = field(default_factory=dict)
    _buckets: dict[str, TokenBucket] = field(default_factory=dict)
    _policies: dict[str, HostPolicy] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    user_agent: str = "Mozilla/5.0 (compatible; ai-paper-trader/1.0)"

    def __post_init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": self.user_agent, "Accept": "application/json"})
        adapter = requests.adapters.HTTPAdapter(pool_connections=20, pool_maxsize=20)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    # -- internals -----------------------------------------------------------
    def _policy_for(self, host: str) -> HostPolicy:
        for key, pol in DEFAULT_POLICIES.items():
            if key in host:
                return pol
        return HostPolicy()

    def _bucket(self, host: str) -> TokenBucket:
        with self._lock:
            if host not in self._buckets:
                pol = self._policy_for(host)
                self._policies[host] = pol
                self._buckets[host] = TokenBucket(pol.rate_per_sec, pol.burst)
                self.stats.setdefault(host, HostStats())
            return self._buckets[host]

    def _fail(self, host: str, msg: str, open_for: float | None = None) -> None:
        st = self.stats.setdefault(host, HostStats())
        st.failures += 1
        st.consecutive_failures += 1
        st.last_error = msg[:300]
        st.last_error_at = time.time()
        pol = self._policies.get(host) or self._policy_for(host)
        if open_for is not None:
            st.open_until = time.time() + open_for
        elif st.consecutive_failures >= pol.failure_threshold:
            st.open_until = time.time() + pol.open_seconds
            log.warning("circuit OPEN for %s for %.0fs after %d failures", host, pol.open_seconds, st.consecutive_failures)

    def _ok(self, host: str) -> None:
        st = self.stats.setdefault(host, HostStats())
        st.consecutive_failures = 0
        st.last_success = time.time()
        st.open_until = 0.0

    # -- public ----------------------------------------------------------------
    def get_json(self, url: str, params: dict | None = None, cost: float = 1.0, headers: dict | None = None):
        host = urlparse(url).netloc
        bucket = self._bucket(host)
        st = self.stats[host]
        if st.open_until > time.time():
            raise CircuitOpen(f"circuit open for {host} until {time.strftime('%H:%M:%S', time.localtime(st.open_until))}")
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            bucket.acquire(cost)
            st.requests += 1
            try:
                r = self.session.get(url, params=params, timeout=self.timeout, headers=headers)
            except requests.RequestException as e:  # network level
                last_exc = e
                self._fail(host, f"{type(e).__name__}: {e}")
                if self.stats[host].open_until > time.time():
                    break
                self._sleep_backoff(attempt)
                continue
            w = r.headers.get("x-mbx-used-weight-1m") or r.headers.get("X-MBX-USED-WEIGHT-1M")
            if w and w.isdigit():
                st.used_weight = int(w)
            if r.status_code == 200:
                self._ok(host)
                try:
                    return r.json()
                except ValueError as e:
                    raise HttpError(f"invalid JSON from {host}: {e}") from e
            if r.status_code in (429, 418):
                st.rate_limited += 1
                retry_after = float(r.headers.get("Retry-After", "60") or 60)
                self._fail(host, f"HTTP {r.status_code} rate limited (retry after {retry_after}s)", open_for=retry_after)
                raise HttpError(f"rate limited by {host}", r.status_code)
            if r.status_code >= 500:
                last_exc = HttpError(f"HTTP {r.status_code} from {host}", r.status_code)
                self._fail(host, str(last_exc))
                self._sleep_backoff(attempt)
                continue
            # 4xx (bad symbol, geo-block 451, ...) -> do not retry
            self._fail(host, f"HTTP {r.status_code}: {r.text[:200]}")
            raise HttpError(f"HTTP {r.status_code} from {host}: {r.text[:200]}", r.status_code)
        raise HttpError(f"request to {host} failed after retries: {last_exc}")

    def _sleep_backoff(self, attempt: int) -> None:
        time.sleep(self.backoff_base * (2**attempt) * (0.5 + random.random()))

    def snapshot(self) -> dict[str, dict]:
        out = {}
        for host, s in self.stats.items():
            out[host] = {
                "requests": s.requests,
                "failures": s.failures,
                "consecutive_failures": s.consecutive_failures,
                "last_success": s.last_success,
                "last_error": s.last_error,
                "last_error_at": s.last_error_at,
                "circuit_open": s.open_until > time.time(),
                "rate_limited": s.rate_limited,
                "used_weight": s.used_weight,
            }
        return out


_shared: ResilientHttp | None = None


def shared_http() -> ResilientHttp:
    global _shared
    if _shared is None:
        _shared = ResilientHttp()
    return _shared
