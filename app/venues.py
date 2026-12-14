"""Which markets can really be traded at a given broker.

kraken_futures: Kraken's perpetual futures (for EU clients via its MiFID II entity). The public tickers
endpoint lists Kraken's perps worldwide; the EU list can be slightly shorter, so this is an upper bound.
The list is refreshed once a day and cached in the database; without any list nothing is allowed.
"""
from __future__ import annotations

import logging

import requests

from app.db import get_state, now, session_scope, set_state

log = logging.getLogger("venues")
KRAKEN_TICKERS = "https://futures.kraken.com/derivatives/api/v3/tickers"
ALIASES = {"XBT": "BTC", "XDG": "DOGE"}
_mem: dict[str, tuple[float, frozenset[str]]] = {}


def parse_kraken(payload: dict) -> set[str]:
    """Kraken perp tickers (PF_XBTUSD ...) -> the Binance-style symbols the bot uses (BTCUSDT ...)."""
    out = set()
    for t in payload.get("tickers", []):
        sym = str(t.get("symbol", "")).upper()
        if not sym.startswith("PF_") or not sym.endswith("USD"):
            continue
        if t.get("suspended") is True:
            continue
        base = sym[3:-3]
        base = ALIASES.get(base, base)
        if base:
            out.add(f"{base}USDT")
    return out


def tradeable(venue: str, refresh_sec: int = 86400) -> frozenset[str] | None:
    """Set of tradeable symbols, or None if no list could ever be loaded."""
    if venue != "kraken_futures":
        return None
    hit = _mem.get(venue)
    if hit and now() - hit[0] < 600:
        return hit[1]
    key = f"venue:{venue}"
    with session_scope() as s:
        cached = get_state(s, key, {})
    syms = cached.get("symbols")
    if not syms or now() - (cached.get("at") or 0) > refresh_sec:
        try:
            r = requests.get(KRAKEN_TICKERS, timeout=15)
            r.raise_for_status()
            fresh = sorted(parse_kraken(r.json()))
            if len(fresh) >= 20:  # sanity check, Kraken lists hundreds
                syms = fresh
                with session_scope() as s:
                    set_state(s, key, {"at": now(), "symbols": syms, "n": len(syms)})
        except Exception as e:  # noqa: BLE001
            log.warning("Kraken market list not reachable: %s", e)
    if not syms:
        return None
    res = frozenset(syms)
    _mem[venue] = (now(), res)
    return res
