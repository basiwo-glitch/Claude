"""Central configuration.

All values come from environment variables (or a local .env file).
Secrets (API keys, passwords) are only ever read from the environment and are
never written to the database or returned by the API.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache

try:  # optional, only used for local development
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass


def _env(name: str, default: str | None = None) -> str | None:
    v = os.getenv(name)
    return v if v not in (None, "") else default


def _bool(name: str, default: bool) -> bool:
    v = _env(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on", "ja")


def _float(name: str, default: float) -> float:
    v = _env(name)
    return float(v) if v is not None else default


def _int(name: str, default: int) -> int:
    v = _env(name)
    return int(v) if v is not None else default


def _list(name: str, default: str) -> list[str]:
    v = _env(name, default) or ""
    return [x.strip() for x in v.split(",") if x.strip()]


DEFAULT_STOCKS = (
    "AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,AVGO,AMD,NFLX,ADBE,CRM,ORCL,INTC,QCOM,"
    "CSCO,PEP,KO,COST,WMT,JPM,BAC,GS,V,MA,XOM,CVX,UNH,LLY,PFE,MRK,JNJ,DIS,BA,CAT,"
    "UBER,SHOP,PLTR,COIN,MSTR,SMCI,MU,ARM,PYPL,SQ,ABNB,SPY,QQQ,IWM,"
    "SAP.DE,SIE.DE,ALV.DE,DTE.DE,BAS.DE,BMW.DE,MBG.DE,VOW3.DE,ADS.DE,IFX.DE,RHM.DE,DBK.DE"
)


@dataclass
class RiskProfile:
    label: str | None
    risk_per_trade_pct: float
    max_open_positions: int
    max_position_pct: float
    max_gross_exposure_pct: float
    max_daily_loss_pct: float
    max_drawdown_pct: float
    venue: str | None = None  # None = everything the bot scans; "kraken_futures" = only what Kraken lists as perps


# Experiment accounts with 100 EUR (paper only): "normal" vs. "aggressive" risk.
# Above 100 % position / gross exposure means leverage (margin); only used by the aggressive account to show
# what 10 % risk per trade really does. Its stops are set so wide that it is never halted.
ACCOUNT_PROFILES: dict[str, dict] = {
    "PAPER_100": {"label": "100 € · normal", "risk_per_trade_pct": 2.0, "max_open_positions": 3,
                  "max_position_pct": 40.0, "max_gross_exposure_pct": 100.0, "max_daily_loss_pct": 6.0,
                  "max_drawdown_pct": 30.0},
    # Same strategies, but only markets that a German retail trader can really short (Kraken perpetuals, EU/MiFID).
    "KRAKEN_1K": {"label": "Kraken 1.000 €", "venue": "kraken_futures"},
    "KRAKEN_100": {"label": "Kraken 100 €", "venue": "kraken_futures", "risk_per_trade_pct": 2.0,
                   "max_open_positions": 3, "max_position_pct": 40.0, "max_gross_exposure_pct": 100.0,
                   "max_daily_loss_pct": 6.0, "max_drawdown_pct": 30.0},
    "PAPER_100X": {"label": "100 € · riskant", "risk_per_trade_pct": 10.0, "max_open_positions": 3,
                   "max_position_pct": 300.0, "max_gross_exposure_pct": 300.0, "max_daily_loss_pct": 100.0,
                   "max_drawdown_pct": 100.0},
}


@dataclass(frozen=True)
class Settings:
    # --- general -----------------------------------------------------------
    env: str = field(default_factory=lambda: _env("APP_ENV", "production"))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./data/trader.db"))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
    log_dir: str = field(default_factory=lambda: _env("LOG_DIR", "./data/logs"))

    # --- dashboard auth ------------------------------------------------------
    dashboard_user: str = field(default_factory=lambda: _env("DASHBOARD_USER", "admin"))
    dashboard_password: str | None = field(default_factory=lambda: _env("DASHBOARD_PASSWORD"))

    # --- market data ---------------------------------------------------------
    # "live" = real providers (Binance + Yahoo). "synthetic" = test data only;
    # in synthetic mode every trade is booked on the TEST account and flagged.
    data_mode: str = field(default_factory=lambda: _env("MARKET_DATA_MODE", "live"))
    enable_crypto: bool = field(default_factory=lambda: _bool("ENABLE_CRYPTO", True))
    enable_stocks: bool = field(default_factory=lambda: _bool("ENABLE_STOCKS", True))
    crypto_quote: str = field(default_factory=lambda: _env("CRYPTO_QUOTE", "USDT"))
    crypto_min_quote_volume: float = field(default_factory=lambda: _float("CRYPTO_MIN_QUOTE_VOLUME", 5_000_000))
    min_history_days: int = field(default_factory=lambda: _int("MIN_HISTORY_DAYS", 180))
    max_markets_per_cycle: int = field(default_factory=lambda: _int("MAX_MARKETS_PER_CYCLE", 1000))
    stock_universe: list[str] = field(default_factory=lambda: _list("STOCK_UNIVERSE", DEFAULT_STOCKS))
    binance_hosts: list[str] = field(
        default_factory=lambda: _list(
            "BINANCE_HOSTS",
            "https://api.binance.com,https://api1.binance.com,https://api2.binance.com,"
            "https://api3.binance.com,https://data-api.binance.vision",
        )
    )

    # --- scheduling -----------------------------------------------------------
    cycle_interval_sec: int = field(default_factory=lambda: _int("CYCLE_INTERVAL_SEC", 300))
    monitor_interval_sec: int = field(default_factory=lambda: _int("MONITOR_INTERVAL_SEC", 30))
    performance_interval_sec: int = field(default_factory=lambda: _int("PERFORMANCE_INTERVAL_SEC", 900))
    deep_scan_top_n: int = field(default_factory=lambda: _int("DEEP_SCAN_TOP_N", 40))
    analysis_top_n: int = field(default_factory=lambda: _int("ANALYSIS_TOP_N", 25))
    cycle_timeout_sec: int = field(default_factory=lambda: _int("CYCLE_TIMEOUT_SEC", 240))
    stale_price_sec: int = field(default_factory=lambda: _int("STALE_PRICE_SEC", 180))

    # --- paper account -------------------------------------------------------
    account_currency: str = "EUR"
    starting_capital: float = field(default_factory=lambda: _float("STARTING_CAPITAL_EUR", 10_000.0))
    allow_shorts: bool = field(default_factory=lambda: _bool("ALLOW_SHORTS", True))

    # --- costs ----------------------------------------------------------------
    crypto_fee_pct: float = field(default_factory=lambda: _float("CRYPTO_FEE_PCT", 0.10))  # Binance taker
    stock_fee_pct: float = field(default_factory=lambda: _float("STOCK_FEE_PCT", 0.0))
    stock_fee_fixed_eur: float = field(default_factory=lambda: _float("STOCK_FEE_FIXED_EUR", 1.0))
    crypto_slippage_bps: float = field(default_factory=lambda: _float("CRYPTO_SLIPPAGE_BPS", 3.0))
    stock_slippage_bps: float = field(default_factory=lambda: _float("STOCK_SLIPPAGE_BPS", 4.0))
    # Shorts cost money while they are open: crypto shorts need futures/margin (funding),
    # stock shorts need borrowed shares (borrow fee). Conservative defaults, adjustable in .env.
    short_funding_pct_8h: float = field(default_factory=lambda: _float("SHORT_FUNDING_PCT_8H", 0.02))
    stock_borrow_pct_year: float = field(default_factory=lambda: _float("STOCK_BORROW_PCT_YEAR", 3.0))
    # Interest on borrowed money (negative cash = credit used for leveraged longs)
    margin_interest_pct_year: float = field(default_factory=lambda: _float("MARGIN_INTEREST_PCT_YEAR", 7.0))

    # --- risk -----------------------------------------------------------------
    risk_per_trade_pct: float = field(default_factory=lambda: _float("RISK_PER_TRADE_PCT", 0.5))
    max_position_pct: float = field(default_factory=lambda: _float("MAX_POSITION_PCT", 15.0))
    max_gross_exposure_pct: float = field(default_factory=lambda: _float("MAX_GROSS_EXPOSURE_PCT", 80.0))
    max_open_positions: int = field(default_factory=lambda: _int("MAX_OPEN_POSITIONS", 8))
    max_same_direction_pct: float = field(default_factory=lambda: _float("MAX_SAME_DIRECTION_PCT", 70.0))
    max_daily_loss_pct: float = field(default_factory=lambda: _float("MAX_DAILY_LOSS_PCT", 3.0))
    max_drawdown_pct: float = field(default_factory=lambda: _float("MAX_DRAWDOWN_PCT", 15.0))
    min_reward_risk: float = field(default_factory=lambda: _float("MIN_REWARD_RISK", 1.5))
    min_model_samples: int = field(default_factory=lambda: _int("MIN_MODEL_SAMPLES", 20))
    min_expected_value_r: float = field(default_factory=lambda: _float("MIN_EXPECTED_VALUE_R", 0.05))
    loss_cooldown_min: int = field(default_factory=lambda: _int("LOSS_COOLDOWN_MIN", 60))
    max_consecutive_errors: int = field(default_factory=lambda: _int("MAX_CONSECUTIVE_ERRORS", 5))

    # --- trade management (switched on only after app.research shows an improvement) ---
    trailing_stop: bool = field(default_factory=lambda: _bool("TRAILING_STOP", False))
    htf_filter: bool = field(default_factory=lambda: _bool("HTF_FILTER", False))

    # --- which rules may open trades: "name:asset_class,..." or "all" (old behaviour with weekly tuning) ---
    active_rules: str = field(default_factory=lambda: _env("ACTIVE_RULES", "swing:crypto") or "swing:crypto")

    # --- additional paper accounts trading the same signals: "NAME:capital,..." -------
    extra_accounts_raw: str = field(default_factory=lambda: _env("EXTRA_ACCOUNTS", "PAPER_1K:1000,PAPER_100:100,PAPER_100X:100") or "")
    # separate variable so existing .env files with their own EXTRA_ACCOUNTS still get the Kraken accounts
    kraken_accounts_raw: str = field(default_factory=lambda: os.environ.get("KRAKEN_ACCOUNTS", "KRAKEN_1K:1000,KRAKEN_100:100"))

    # --- strategy evaluation ----------------------------------------------------
    auto_disable_min_trades: int = field(default_factory=lambda: _int("AUTO_DISABLE_MIN_TRADES", 20))
    auto_disable_profit_factor: float = field(default_factory=lambda: _float("AUTO_DISABLE_PROFIT_FACTOR", 0.9))

    # --- live trading (disabled by default, see app/brokers/live.py) -------------
    live_trading_enabled: bool = field(default_factory=lambda: _bool("LIVE_TRADING_ENABLED", False))
    live_trading_confirmation: str | None = field(default_factory=lambda: _env("LIVE_TRADING_CONFIRMATION"))

    # --- process ----------------------------------------------------------------
    run_worker_in_api: bool = field(default_factory=lambda: _bool("RUN_WORKER_IN_API", False))

    @property
    def is_synthetic(self) -> bool:
        return self.data_mode == "synthetic"

    @property
    def account_name(self) -> str:
        return "TEST" if self.is_synthetic else "PAPER"

    @property
    def extra_accounts(self) -> dict[str, float]:
        """Additional paper accounts (not in synthetic mode)."""
        if self.is_synthetic:
            return {}
        out: dict[str, float] = {}
        for part in (self.extra_accounts_raw + "," + self.kraken_accounts_raw).split(","):
            if ":" in part:
                name, cap = part.split(":", 1)
                name = name.strip().upper()
                if name and name not in ("PAPER", "TEST", "SELFTEST", "LIVE"):
                    try:
                        out[name] = float(cap)
                    except ValueError:
                        pass
        return out

    def capital_for(self, account: str) -> float:
        return self.extra_accounts.get(account, self.starting_capital)

    def risk_for(self, account: str) -> "RiskProfile":
        """Effective risk settings of an account (built-in profile for small accounts, else global)."""
        base = RiskProfile(label=None, risk_per_trade_pct=self.risk_per_trade_pct,
                           max_open_positions=self.max_open_positions, max_position_pct=self.max_position_pct,
                           max_gross_exposure_pct=self.max_gross_exposure_pct,
                           max_daily_loss_pct=self.max_daily_loss_pct, max_drawdown_pct=self.max_drawdown_pct)
        prof = ACCOUNT_PROFILES.get(account)
        if prof is None:
            return base
        return RiskProfile(**{**base.__dict__, **prof})


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
