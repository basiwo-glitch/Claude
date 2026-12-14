"""Echtgeld-Ampel: criteria evaluation."""
from app import readiness
from app.db import EquitySnapshot, Position, now, session_scope


def _trade(i, pnl, r, t):
    return Position(account="PAPER", client_order_id=f"rd-{i}-{t}", symbol=f"X{i}USDT", asset_class="crypto",
                    side="short", strategy="trend", timeframe="1h", quote_ccy="USD", entry_ref_price=100.0,
                    initial_risk_eur=1.0, entry_fee_eur=0.0, max_hold_sec=86400,
                    qty=1.0, entry_price=100.0, fx_entry=1.0, stop_loss=101.0, take_profit=98.0, status="closed",
                    entry_time=t, exit_time=t + 3600, pnl_eur=pnl, r_multiple=r, is_test=False)


def test_readiness_red_early_and_green_when_all_met(monkeypatch):
    t0 = now() - 100 * 86400
    with session_scope() as s:
        for i in range(220):
            s.add(_trade(i, 30.0 if i % 3 else -10.0, 0.6 if i % 3 else -0.4, t0 + i * 3600))
        for d in range(100):
            s.add(EquitySnapshot(account="PAPER", ts=t0 + d * 86400, equity=10000 + d * 20, cash=0, unrealized=0,
                                 gross_exposure=0, open_positions=0))
    btc = [(t0 + d * 86400, 40000 * (1 + 0.01 * d)) for d in range(100)]  # +1 %/day -> bull phase
    r = readiness.evaluate(btc)
    by = {c["key"]: c for c in r["checks"]}
    assert all(by[k]["status"] == "green" for k in ("days", "trades", "expectancy", "outliers", "drawdown", "bull"))
    assert by["broker"]["status"] == "yellow" and not r["ready"]
    monkeypatch.setenv("LIVE_BROKER_VERIFIED", "1")
    assert readiness.evaluate(btc)["ready"]


def test_readiness_flags_outlier_dependence_and_no_bull_phase():
    t0 = now() - 10 * 86400
    with session_scope() as s:
        s.add(_trade(0, 500.0, 5.0, t0))
        for i in range(1, 40):
            s.add(_trade(i, -5.0, -0.2, t0 + i * 3600))
    flat = [(t0 + d * 86400, 40000.0) for d in range(11)]
    by = {c["key"]: c for c in readiness.evaluate(flat)["checks"]}
    assert by["outliers"]["status"] != "green"
    assert by["bull"]["status"] == "yellow"
    assert by["days"]["status"] == "yellow" and by["days"]["progress"] < 0.2
