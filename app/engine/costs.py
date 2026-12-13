"""Transaction cost model: fees + slippage (both always charged against P&L)."""
from __future__ import annotations

from app.config import Settings, get_settings


def fee_eur(asset_class: str, notional_eur: float, st: Settings | None = None) -> float:
    st = st or get_settings()
    if asset_class == "stock":
        return notional_eur * st.stock_fee_pct / 100 + st.stock_fee_fixed_eur
    return notional_eur * st.crypto_fee_pct / 100


def slippage_bps(asset_class: str, quote_volume_24h: float | None, notional_eur: float,
                 st: Settings | None = None) -> float:
    """Base spread/impact + liquidity penalty + size relative to traded volume."""
    st = st or get_settings()
    base = st.stock_slippage_bps if asset_class == "stock" else st.crypto_slippage_bps
    qv = quote_volume_24h or 0.0
    mult = 1.0
    if asset_class == "crypto":
        if qv < 20e6:
            mult = 3.0
        elif qv < 100e6:
            mult = 1.5
    else:
        if qv < 50e6:
            mult = 2.0
    impact = min(50.0, 2000.0 * notional_eur / qv) if qv > 0 else 25.0
    return base * mult + impact


def carry_frac_per_hour(asset_class: str, side: str, st: Settings | None = None) -> float:
    """Holding cost of a position per hour as a fraction of its entry value (only shorts pay)."""
    st = st or get_settings()
    if side != "short":
        return 0.0
    if asset_class == "stock":
        return st.stock_borrow_pct_year / 100 / (365 * 24)
    return st.short_funding_pct_8h / 100 / 8


def carry_eur(pos, until_ts: float, st: Settings | None = None) -> float:
    """Accrued funding / borrow cost of a position from entry until `until_ts`."""
    rate = carry_frac_per_hour(pos.asset_class, pos.side, st)
    if rate <= 0 or not pos.entry_time:
        return 0.0
    hours = max(0.0, until_ts - pos.entry_time) / 3600
    return pos.qty * pos.entry_price * pos.fx_entry * rate * hours


def carry_summary(closed_positions, st: Settings | None = None) -> dict:
    """How much funding/borrow the closed trades paid, and what the trades from before this cost
    was modelled *would* have paid (an estimate with today's rates)."""
    charged = past = 0.0
    n_past = 0
    for p in closed_positions:
        er = p.exit_rationale or {}
        if "carry_eur" in er:
            charged += er["carry_eur"] or 0.0
        elif p.side == "short" and p.exit_time:
            c = carry_eur(p, p.exit_time, st)
            if c > 0:
                past += c
                n_past += 1
    return {"charged_eur": round(charged, 2), "past_estimate_eur": round(past, 2), "past_trades": n_past}


def round_trip_cost_frac(asset_class: str, quote_volume_24h: float | None, est_notional_eur: float,
                         st: Settings | None = None) -> float:
    """Costs of entry + exit as a fraction of price (used in the probability model)."""
    st = st or get_settings()
    fees = 2 * fee_eur(asset_class, est_notional_eur, st) / max(est_notional_eur, 1.0)
    slip = 2 * slippage_bps(asset_class, quote_volume_24h, est_notional_eur, st) / 10_000
    return fees + slip
