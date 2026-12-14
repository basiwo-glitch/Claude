"""Risk manager, paper execution, exits and P&L accounting."""
import pytest

from app import clock
from app.agents.execution import ExecutionAgent
from app.agents.risk import RiskManager, set_kill_switch
from app.brokers.paper import DuplicateOrder, PaperBroker
from app.config import get_settings
from app.db import Account, Order, Position, Signal, get_state, session_scope
from app.engine.portfolio import account_snapshot, get_account
from tests.helpers import fake_md, make_signal

T0 = 1_750_000_000.0


@pytest.fixture
def env():
    ref = [T0]
    clock.set_clock(ref)
    md, p = fake_md(fx=0.9)
    p.set_price("AAAUSDT", 100.0)
    return ref, md, p


def review(md, ids, account="PAPER"):
    rm = RiskManager(md)
    approved, res = rm.review(1, ids, account)
    return approved, res


def test_risk_approves_and_sizes_by_risk_budget(env):
    _, md, _ = env
    sid = make_signal()
    approved, _ = review(md, [sid])
    assert approved == [sid]
    with session_scope() as s:
        g = s.get(Signal, sid)
        sz = g.risk_notes["sizing"]
        st = get_settings()
        # risk per trade = 0.5 % of 10 000 = 50 EUR; never above the budget
        assert sz["risk_eur"] <= 10_000 * st.risk_per_trade_pct / 100 + 1e-6
        assert sz["notional_eur"] <= 10_000 * st.max_position_pct / 100 + 1e-6
        assert all(c["ok"] for c in g.risk_notes["checks"])


@pytest.mark.parametrize("kw,key", [
    ({"n": 5}, "samples"),
    ({"ev": -0.1}, "ev"),
    ({"tp": 101.0}, "rr"),
    ({"entry": 103.0, "sl": 101.0, "tp": 107.0}, "drift"),
])
def test_risk_vetoes(env, kw, key):
    _, md, _ = env
    sid = make_signal(**kw)
    approved, _ = review(md, [sid])
    assert approved == []
    with session_scope() as s:
        g = s.get(Signal, sid)
        assert g.status == "vetoed"
        assert key in [c["key"] for c in g.risk_notes["checks"] if not c["ok"]]


def test_kill_switch_and_stale_data_veto(env):
    ref, md, p = env
    with session_scope() as s:
        set_kill_switch(s, True, "test", "pytest")
    sid = make_signal()
    assert review(md, [sid])[0] == []
    with session_scope() as s:
        set_kill_switch(s, False, "", "pytest")
    p.set_price("AAAUSDT", 100.0, t=T0 - 3600)  # one hour old quote
    sid = make_signal(bar_time=2000)
    assert review(md, [sid])[0] == []
    with session_scope() as s:
        assert "fresh" in [c["key"] for c in s.get(Signal, sid).risk_notes["checks"] if not c["ok"]]


def test_market_closed_veto(env):
    _, md, p = env
    p.open = False
    sid = make_signal()
    assert review(md, [sid])[0] == []


def open_position(md, side="long", entry=100.0, sl=98.0, tp=104.0):
    sid = make_signal(side=side, entry=entry, sl=sl, tp=tp)
    approved, _ = review(md, [sid])
    assert approved == [sid]
    ex = ExecutionAgent(md)
    pids, _ = ex.execute(1, approved, "PAPER")
    assert len(pids) == 1
    return ex, pids[0]


def test_execution_long_take_profit_pnl_and_cash(env):
    ref, md, p = env
    ex, pid = open_position(md)
    with session_scope() as s:
        pos = s.get(Position, pid)
        assert pos.entry_price > 100.0  # adverse slippage on buy
        qty, entry, fee_in = pos.qty, pos.entry_price, pos.entry_fee_eur
        acc = get_account(s, "PAPER")
        assert abs(acc.cash - (10_000 - qty * entry * 0.9 - fee_in)) < 1e-6
    # next minute bar reaches the target
    p.add_bar("AAAUSDT", T0 + 60, 100.5, 104.5, 100.2, 104.2)
    p.set_price("AAAUSDT", 104.2)
    ref[0] = T0 + 125
    ex.monitor("PAPER")
    with session_scope() as s:
        pos = s.get(Position, pid)
        assert pos.status == "closed" and pos.exit_reason == "Take-Profit erreicht"
        assert pos.exit_price == 104.0  # limit fill, no slippage
        fee_out = pos.exit_fee_eur
        expected = qty * (104.0 * 0.9 - entry * 0.9) - fee_in - fee_out
        assert abs(pos.pnl_eur - expected) < 1e-9
        assert abs(get_account(s, "PAPER").cash - (10_000 + expected)) < 1e-6
        assert s.query(Order).filter(Order.position_id == pid).count() == 2


def test_execution_short_stop_loss_same_bar_conservative(env):
    ref, md, p = env
    ex, pid = open_position(md, side="short", entry=100.0, sl=102.0, tp=96.0)
    # one bar touches BOTH target (95) and stop (103) -> stop is assumed first
    p.add_bar("AAAUSDT", T0 + 60, 100.0, 103.0, 95.0, 99.0)
    p.set_price("AAAUSDT", 99.0)
    ref[0] = T0 + 130
    ex.monitor("PAPER")
    with session_scope() as s:
        pos = s.get(Position, pid)
        assert pos.exit_reason == "Stop-Loss erreicht"
        assert pos.exit_price > 102.0  # stop + adverse slippage on the buy-back
        assert pos.pnl_eur < 0
        carry = pos.exit_rationale["carry_eur"]
        assert carry > 0  # shorts pay funding for the 130 s they were open
        expected = (pos.qty * (pos.entry_price * 0.9 - pos.exit_price * 0.9) - pos.entry_fee_eur - pos.exit_fee_eur
                    - carry)
        assert abs(pos.pnl_eur - expected) < 1e-9


def test_gap_through_stop_fills_at_open(env):
    ref, md, p = env
    ex, pid = open_position(md)
    p.add_bar("AAAUSDT", T0 + 60, 96.0, 96.5, 95.5, 96.2)  # opens below the stop at 98
    p.set_price("AAAUSDT", 96.2)
    ref[0] = T0 + 130
    ex.monitor("PAPER")
    with session_scope() as s:
        pos = s.get(Position, pid)
        assert pos.exit_ref_price == 96.0 and pos.exit_price < 96.0


def test_time_exit(env):
    ref, md, p = env
    ex, pid = open_position(md)
    with session_scope() as s:
        hold = s.get(Position, pid).max_hold_sec
    p.set_price("AAAUSDT", 100.5, t=T0 + hold + 10)
    ref[0] = T0 + hold + 10
    ex.monitor("PAPER")
    with session_scope() as s:
        assert s.get(Position, pid).exit_reason == "Maximale Haltedauer erreicht"


def test_duplicate_orders_prevented(env):
    _, md, _ = env
    ex, pid = open_position(md)
    # same signal bar again -> risk manager vetoes (idempotency + open position) ...
    sid2 = make_signal()
    assert review(md, [sid2])[0] == []
    # ... and the broker itself refuses a second order with the same client id
    with session_scope() as s:
        pos = s.get(Position, pid)
        g = s.get(Signal, sid2)
        with pytest.raises(DuplicateOrder):
            PaperBroker().open_position(s, get_account(s, "PAPER"), client_order_id=pos.client_order_id, signal=g,
                                        qty=1, ref_price=100, fx=0.9, quote_ccy="USD", quote_volume=1e9,
                                        max_hold_sec=3600, reason="dup", is_test=False)


def test_equity_identity(env):
    ref, md, p = env
    ex, pid = open_position(md)
    p.set_price("AAAUSDT", 101.0)
    ref[0] = T0 + 30
    ex.monitor("PAPER")
    with session_scope() as s:
        acc = get_account(s, "PAPER")
        snap = account_snapshot(s, acc)
        pos = s.get(Position, pid)
        assert abs(snap["equity"] - (10_000 - pos.entry_fee_eur + snap["unrealized"])) < 1e-6


def test_daily_loss_halt_and_drawdown_kill_switch(env):
    _, md, _ = env
    rm = RiskManager(md)
    with session_scope() as s:
        acc = get_account(s, "PAPER")
        acc.cash = 9_650.0  # -3.5 % today
    res = rm.check_account_limits("PAPER")
    assert res["halt"]["active"] and res["halt"]["kind"] == "daily_loss"
    sid = make_signal()
    assert review(md, [sid])[0] == []
    # drawdown beyond the limit -> persistent halt + kill switch
    with session_scope() as s:
        from app.agents.risk import halt_key
        from app.db import set_state

        set_state(s, halt_key("PAPER"), {"active": False})
        acc = get_account(s, "PAPER")
        acc.cash = 8_400.0
        acc.day_start_equity = 8_400.0
    res = rm.check_account_limits("PAPER")
    assert res["halt"]["kind"] == "drawdown"
    with session_scope() as s:
        assert get_state(s, "kill_switch")["active"]


def test_consecutive_errors_trigger_kill_switch(env):
    _, md, _ = env
    rm = RiskManager(md)
    for _ in range(get_settings().max_consecutive_errors):
        rm.register_cycle_result(False, "PAPER")
    with session_scope() as s:
        assert get_state(s, "kill_switch")["active"]


def test_kill_switch_flatten_closes_positions(env):
    ref, md, p = env
    ex, pid = open_position(md)
    with session_scope() as s:
        set_kill_switch(s, True, "flatten test", "pytest", flatten=True)
    ref[0] = T0 + 20
    p.set_price("AAAUSDT", 100.3)
    ex.monitor("PAPER")
    with session_scope() as s:
        assert s.get(Position, pid).exit_reason == "Kill Switch: Glattstellung"
        assert s.query(Account).count() == 1


def test_direction_balance_caps_one_side(env, monkeypatch):
    monkeypatch.setenv("MAX_OPEN_POSITIONS", "4")
    monkeypatch.setenv("MAX_SAME_DIRECTION_PCT", "50")  # -> max 2 per side
    from app.config import reset_settings_cache

    reset_settings_cache()
    _, md, p = env
    syms = ["S1USDT", "S2USDT", "S3USDT", "L1USDT"]
    for s_ in syms:
        p.set_price(s_, 100.0)
    ids = [make_signal(symbol=s_, side="short", entry=100, sl=102, tp=96, bar_time=i) for i, s_ in enumerate(syms[:3])]
    ids.append(make_signal(symbol="L1USDT", side="long", bar_time=9))
    approved, _ = review(md, ids)
    with session_scope() as s:
        sides = sorted(s.get(Signal, i).side for i in approved)
        vetoed = [s.get(Signal, i) for i in ids if i not in approved]
        assert sides == ["long", "short", "short"]
        assert vetoed and "direction" in [c["key"] for c in vetoed[0].risk_notes["checks"] if not c["ok"]]


def test_extra_account_trades_same_signal_with_own_capital(env, monkeypatch):
    monkeypatch.setenv("EXTRA_ACCOUNTS", "PAPER_1K:1000")
    monkeypatch.setenv("KRAKEN_ACCOUNTS", "")
    from app.config import reset_settings_cache
    from app.engine.orchestrator import Orchestrator

    reset_settings_cache()
    _, md, _ = env
    orch = Orchestrator(md)
    assert orch.accounts == ["PAPER", "PAPER_1K"]
    sid = make_signal()
    approved, _ = review(md, [sid])
    ExecutionAgent(md).execute(1, approved, "PAPER")
    res = orch._extra_accounts_trade(1, [sid])
    assert res["PAPER_1K"]["executed"] == 1
    with session_scope() as s:
        big = s.query(Position).filter(Position.account == "PAPER").one()
        small = s.query(Position).filter(Position.account == "PAPER_1K").one()
        assert get_account(s, "PAPER_1K").starting_capital == 1000
        assert abs(small.qty / big.qty - 0.1) < 0.01  # same risk rules, a tenth of the capital
        assert small.client_order_id != big.client_order_id
    orch.run_monitor()  # monitors both accounts without errors


def test_trailing_stop_in_live_monitor(env, monkeypatch):
    monkeypatch.setenv("TRAILING_STOP", "true")
    from app.config import reset_settings_cache

    reset_settings_cache()
    ref, md, p = env
    ex, pid = open_position(md)  # long, SL 98, TP 104, entry ~100
    p.add_bar("AAAUSDT", T0 + 60, 100.2, 103.0, 100.1, 102.8)  # +1.4 R -> stop follows
    p.set_price("AAAUSDT", 102.8)
    ref[0] = T0 + 125
    ExecutionAgent(md).monitor("PAPER")
    with session_scope() as s:
        pos = s.get(Position, pid)
        assert pos.status == "open" and pos.stop_loss > pos.entry_price  # profit locked in
    p.add_bar("AAAUSDT", T0 + 180, 102.0, 102.1, 99.0, 99.5)  # falls back
    p.set_price("AAAUSDT", 99.5)
    ref[0] = T0 + 245
    ExecutionAgent(md).monitor("PAPER")
    with session_scope() as s:
        pos = s.get(Position, pid)
        assert pos.exit_reason.startswith("Trailing-Stop") and pos.pnl_eur > 0


def test_small_account_profiles(env, monkeypatch):
    monkeypatch.setenv("EXTRA_ACCOUNTS", "PAPER_100:100,PAPER_100X:100")
    from app.config import reset_settings_cache
    from app.db import get_state

    reset_settings_cache()
    _, md, p = env
    st = get_settings()
    assert st.risk_for("PAPER_100").risk_per_trade_pct == 2.0 and st.risk_for("PAPER").risk_per_trade_pct == 0.5
    sizes = {}
    for acct in ("PAPER_100", "PAPER_100X"):
        sid = make_signal(account=acct, entry=100, sl=94, tp=112, atr=4.0)  # wide stop like a daily breakout
        approved, _ = review(md, [sid], account=acct)
        assert approved == [sid], acct
        with session_scope() as s:
            sizes[acct] = s.get(Signal, sid).risk_notes["sizing"]
    assert sizes["PAPER_100"]["risk_eur"] <= 2.0 + 1e-6
    assert 9.0 < sizes["PAPER_100X"]["risk_eur"] <= 10.0 + 1e-6      # 10 % risk needs leverage
    assert sizes["PAPER_100X"]["notional_eur"] > 100                  # > account size = margin
    # a blown-up experiment account halts itself but never stops the main system
    with session_scope() as s:
        get_account(s, "PAPER_100").cash = 60.0
    RiskManager(md).check_account_limits("PAPER_100")
    with session_scope() as s:
        assert get_state(s, "halt:PAPER_100")["kind"] == "drawdown"
        assert not get_state(s, "kill_switch").get("active")


def test_fixed_fees_veto_small_positions(env, monkeypatch):
    """EV is re-checked with the costs of the actual order: a fixed fee kills small positions, not big ones."""
    monkeypatch.setenv("EXTRA_ACCOUNTS", "PAPER_100:100")
    from app.agents import risk as risk_mod
    from app.config import reset_settings_cache

    reset_settings_cache()
    monkeypatch.setattr(risk_mod, "fee_eur", lambda ac, notional, st=None: notional * 0.001 + 1.0)
    _, md, _ = env
    big = make_signal(account="PAPER")
    small = make_signal(account="PAPER_100")
    assert review(md, [big])[0] == [big]
    assert review(md, [small], account="PAPER_100")[0] == []
    with session_scope() as s:
        g = s.get(Signal, small)
        assert "ev_account" in [c["key"] for c in g.risk_notes["checks"] if not c["ok"]]
        assert s.get(Signal, big).risk_notes["sizing"]["ev_r_account"] > 0.05


def test_short_carry_accrues_and_is_charged(env):
    """A short held 24 h pays 3 x 0.02 % funding on its entry value; equity shows it while still open."""
    ref, md, p = env
    ex, pid = open_position(md, side="short", entry=100.0, sl=102.0, tp=96.0)
    with session_scope() as s:
        pos = s.get(Position, pid)
        notional = pos.qty * pos.entry_price * pos.fx_entry
        eq0 = account_snapshot(s, get_account(s, "PAPER"))["equity"]
    ref[0] = T0 + 24 * 3600
    with session_scope() as s:
        snap = account_snapshot(s, get_account(s, "PAPER"))
        assert abs(snap["carry_open"] - notional * 0.0006) < 1e-6
        assert abs((eq0 - snap["equity"]) - notional * 0.0006) < 1e-6  # price unchanged -> only funding
    p.add_bar("AAAUSDT", T0 + 24 * 3600, 100.0, 100.5, 95.0, 96.0)
    p.set_price("AAAUSDT", 96.0)
    ref[0] = T0 + 24 * 3600 + 70
    ex.monitor("PAPER")
    with session_scope() as s:
        pos = s.get(Position, pid)
        assert pos.status == "closed"
        assert pos.exit_rationale["carry_eur"] > notional * 0.0006 - 1e-9
        assert abs(pos.gross_pnl_eur - pos.entry_fee_eur - pos.exit_fee_eur - pos.exit_rationale["carry_eur"]
                   - pos.pnl_eur) < 1e-9


def test_margin_interest_only_on_borrowed_cash(env):
    from app.engine.portfolio import accrue_margin_interest

    ref, _, _ = env
    with session_scope() as s:
        acc = get_account(s, "PAPER")
        assert accrue_margin_interest(s, acc, T0) == 0.0          # first call only sets the clock
        assert accrue_margin_interest(s, acc, T0 + 86400) == 0.0  # positive cash -> no loan, no interest
        acc.cash = -1000.0                                      # 1 000 EUR borrowed for leveraged longs
        charged = accrue_margin_interest(s, acc, T0 + 2 * 86400)
        assert abs(charged - 1000 * 0.07 / 365) < 1e-6
        assert abs(acc.cash - (-1000.0 - charged)) < 1e-9
        assert abs(get_state(s, "margin_interest:PAPER")["total_eur"] - charged) < 1e-9


def test_kraken_account_only_trades_listed_perps(env, monkeypatch):
    """KRAKEN_* accounts take the same signals, but only on markets Kraken lists as perpetual futures."""
    from app import venues
    from app.config import reset_settings_cache

    monkeypatch.setenv("KRAKEN_ACCOUNTS", "KRAKEN_100:100")
    reset_settings_cache()
    assert venues.parse_kraken({"tickers": [{"symbol": "PF_XBTUSD"}, {"symbol": "PF_AAAUSD"}, {"symbol": "FI_XBTUSD_260101"},
                                            {"symbol": "PF_SUSPUSD", "suspended": True}]}) == {"BTCUSDT", "AAAUSDT"}
    _, md, _ = env
    monkeypatch.setattr(venues, "tradeable", lambda v, refresh_sec=86400: frozenset({"AAAUSDT"}))
    sid = make_signal(account="KRAKEN_100")
    assert review(md, [sid], account="KRAKEN_100")[0] == [sid]
    monkeypatch.setattr(venues, "tradeable", lambda v, refresh_sec=86400: frozenset({"BTCUSDT"}))
    sid2 = make_signal(account="KRAKEN_100", entry=100.5)
    assert review(md, [sid2], account="KRAKEN_100")[0] == []
    with session_scope() as s:
        assert "venue" in [c["key"] for c in s.get(Signal, sid2).risk_notes["checks"] if not c["ok"]]
    monkeypatch.setattr(venues, "tradeable", lambda v, refresh_sec=86400: None)  # no list -> nothing allowed
    sid3 = make_signal(account="KRAKEN_100", entry=99.5)
    assert review(md, [sid3], account="KRAKEN_100")[0] == []
