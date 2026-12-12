"""Strategy registry + optimised parameters.

`STRATEGIES` holds the default rule sets. `get_strategy(name, asset_class)` returns a copy
with the parameters chosen by `python -m app.research optimize` / `apply`
(file STRATEGY_PARAMS_FILE, default data/strategy_params.json). The file is re-read when it
changes, so an applied optimisation takes effect at the next cycle.
"""
from __future__ import annotations

import copy
import json
import logging
import os

from app.strategies.base import Strategy
from app.strategies.library import Breakout, DayTrading, MeanReversion, Momentum, Scalping, TrendFollowing

log = logging.getLogger(__name__)

STRATEGIES: dict[str, Strategy] = {s.name: s for s in
                                   (Scalping(), DayTrading(), Momentum(), TrendFollowing(), Breakout(), MeanReversion())}

TUNABLE = ("timeframe", "sl_atr", "tp_atr", "max_hold_bars", "trail", "htf_filter")
_cache: dict = {"mtime": None, "path": None, "data": {}}


def params_path() -> str:
    return os.getenv("STRATEGY_PARAMS_FILE", os.path.join("data", "strategy_params.json"))


def load_params() -> dict:
    path = params_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        _cache.update(mtime=None, path=path, data={})
        return {}
    if _cache["mtime"] != mtime or _cache["path"] != path:
        try:
            with open(path, encoding="utf-8") as f:
                _cache.update(mtime=mtime, path=path, data=json.load(f))
            log.info("strategy parameters loaded from %s", path)
        except (OSError, ValueError) as e:
            log.error("could not read %s: %s", path, e)
            _cache.update(mtime=mtime, path=path, data={})
    return _cache["data"]


def get_strategy(name: str, asset_class: str = "crypto") -> Strategy:
    """Strategy with optimised parameters for this asset class (defaults where none exist)."""
    base = STRATEGIES[name]
    cfg = ((load_params().get("strategies") or {}).get(name) or {}).get(asset_class)
    if not cfg:
        return base
    s = copy.copy(base)
    s.timeframes = dict(base.timeframes)
    if cfg.get("timeframe"):
        s.timeframes[asset_class] = cfg["timeframe"]
    for k in ("sl_atr", "tp_atr", "max_hold_bars", "trail", "htf_filter", "active"):
        if k in cfg:
            setattr(s, k, cfg[k])
    if cfg.get("skip_hours"):
        s.skip_hours = tuple(int(h) for h in cfg["skip_hours"])
    s.optimised = True
    return s


__all__ = ["STRATEGIES", "Strategy", "get_strategy", "load_params", "params_path"]
