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
