"""Market selection: exotic / brand-new listings are not traded."""
import time

from app.agents.scanner import ScanItem
from app.agents.technical import TechnicalAnalyst
from app.data.base import Candles, Ticker
from app.data.binance import BinanceProvider
from app.data.fx import FxService
from app.data.hub import MarketData
from tests.helpers import FakeProvider
from tests.test_data import NOW_MS, Resp, http_with


def test_non_ascii_and_odd_symbols_are_filtered():
    rows = [{"symbol": s, "lastPrice": "1", "priceChangePercent": "1", "quoteVolume": "9e7", "highPrice": "1",
             "lowPrice": "1", "closeTime": NOW_MS, "count": 10} for s in ("BTCUSDT", "牛来USDT", "AUSDT")]
    t = BinanceProvider(http=http_with(lambda u, p: Resp(200, rows)), hosts=["https://x"]).list_tickers()
    assert [x.symbol for x in t] == ["BTCUSDT"]


class HistProvider(FakeProvider):
    def __init__(self, days):
        super().__init__()
        self.days = days

    def candles(self, symbol, tf, limit=500):
        step = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}[tf]
        n = min(limit, self.days[symbol] if tf == "1d" else 300)
        now = time.time() // step * step
        rows = [(now - step * (n - i), 100 + i * 0.1, 101 + i * 0.1, 99 + i * 0.1, 100.5 + i * 0.1, 1000)
                for i in range(n)]
        return Candles.from_rows(symbol, tf, rows, "fake")


def test_new_listings_are_skipped():
    p = HistProvider({"OLDUSDT": 400, "NEWUSDT": 40})
    md = MarketData(providers={"crypto": p}, fx=FxService(fixed={"USD": 0.9}), synthetic=False)
    items = [ScanItem(Ticker(s, "crypto", 100, 1, 1e8, 100, 100, "USD", time.time()), 1.0)
             for s in ("NEWUSDT", "OLDUSDT")]
    from app.db import Cycle, session_scope

    with session_scope() as s:
        c = Cycle(account="PAPER", status="running", steps={})
        s.add(c)
        s.flush()
        cid = c.id
    out = TechnicalAnalyst(md).run(cid, items)
    assert [a.symbol for a in out] == ["OLDUSDT"]


def test_research_tool_runs(monkeypatch, capsys):
    from app import research
    from app.data.synthetic import SyntheticProvider

    class Fake(SyntheticProvider):
        def __init__(self):
            super().__init__(symbols=["SYNBTC", "SYNETH", "SYNSOL"])

        def list_tickers(self):
            ts = super().list_tickers()
            for t in ts:
                t.quote_volume = 1e9
            return ts

    monkeypatch.setattr(research, "BinanceProvider", Fake)
    monkeypatch.setattr("sys.argv", ["research", "--markets", "3"])
    assert research.main() == 0
    out = capsys.readouterr().out
    assert "3 Märkte" in out and "GESAMT" in out and "EMPFEHLUNG" in out


def test_optimize_apply_and_get_strategy(monkeypatch, tmp_path, capsys):
    from app.config import reset_settings_cache as _rsc

    monkeypatch.setenv("ACTIVE_RULES", "all")  # tuned parameters only count in the old mode
    _rsc()
    import json

    from app import research
    from app.data.synthetic import SyntheticProvider
    from app.strategies import STRATEGIES, get_strategy

    class Fake(SyntheticProvider):
        def __init__(self):
            super().__init__(symbols=["SYNBTC", "SYNETH"])

        def list_tickers(self):
            ts = super().list_tickers()
            for t in ts:
                t.quote_volume = 1e9
            return ts

    monkeypatch.setenv("STRATEGY_PARAMS_FILE", str(tmp_path / "strategy_params.json"))
    monkeypatch.setattr(research, "BinanceProvider", Fake)
    monkeypatch.setattr(research, "_load_stocks", lambda st, n: research._load_crypto(st, 2))
    assert research.optimize(2) == 0
    prop = json.loads((tmp_path / "strategy_params.proposed.json").read_text())
    assert set(prop["strategies"]) == set(STRATEGIES) - {"swing"}  # the fixed rule is never tuned
    assert "stock" in prop["strategies"]["momentum"] and "crypto" in prop["strategies"]["momentum"]
    assert get_strategy("momentum").timeframe("crypto") == STRATEGIES["momentum"].timeframe("crypto")  # not applied yet
    # force a known configuration and apply it
    prop["strategies"]["momentum"]["crypto"] = {"timeframe": "4h", "sl_atr": 3.0, "tp_atr": 6.0, "trail": True,
                                                "htf_filter": True, "active": True}
    prop["strategies"]["scalping"]["crypto"] = {"active": False}
    prop["strategies"]["mean_reversion"]["stock"] = {"timeframe": "1h", "sl_atr": 2.0, "active": True,
                                                     "skip_hours": [16, 17, 18, 19], "max_hold_bars": 48}
    (tmp_path / "strategy_params.proposed.json").write_text(json.dumps(prop))
    assert research.apply() == 0
    m = get_strategy("momentum", "crypto")
    assert m.timeframe("crypto") == "4h" and m.sl_atr == 3.0 and m.tp_atr == 6.0 and m.trail and m.optimised
    assert get_strategy("momentum", "stock").timeframe("stock") == STRATEGIES["momentum"].timeframe("stock")
    assert get_strategy("scalping", "crypto").active is False
    mr = get_strategy("mean_reversion", "stock")
    assert mr.skip_hours == (16, 17, 18, 19) and mr.max_hold_bars == 48 and mr.timeframe("stock") == "1h"
    assert STRATEGIES["momentum"].sl_atr == 2.0  # defaults untouched
    assert research.reset() == 0
    assert get_strategy("momentum", "crypto").timeframe("crypto") == "1h"


def test_research_runs_as_module():
    """`python -m app.research` must reach every subcommand (main guard at the end of the file)."""
    import subprocess
    import sys

    r = subprocess.run([sys.executable, "-m", "app.research", "reset"], capture_output=True, text=True, timeout=60,
                       env={**__import__("os").environ, "STRATEGY_PARAMS_FILE": "/nonexistent/x.json"})
    assert r.returncode == 0 and "keine optimierten Parameter" in r.stdout, r.stderr
