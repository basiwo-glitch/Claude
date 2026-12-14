"""Daily jobs of the worker: database backup and evening summary push.

* backup: once per day (Europe/Berlin), SQLite online backup into data/backups,
  the newest BACKUP_KEEP (default 14) files are kept; strategy_params.json is copied too
* summary: once per day after SUMMARY_HOUR (default 21) a push with every account's day
"""
from __future__ import annotations

import glob
import logging
import os
import shutil
import sqlite3
from datetime import datetime

from app import notify
from app.config import get_settings
from app.db import Position, get_state, now, session_scope, set_state
from app.engine.portfolio import TZ, account_snapshot, get_account

log = logging.getLogger("housekeeping")


def _sqlite_path() -> str | None:
    url = get_settings().database_url
    if not url.startswith("sqlite"):
        return None
    path = url.split("///", 1)[-1]
    return path if path and path != ":memory:" else None


def backup_dir() -> str:
    db = _sqlite_path()
    base = os.path.dirname(os.path.abspath(db)) if db else os.path.abspath("data")
    return os.path.join(base, "backups")


def run_backup() -> dict:
    db = _sqlite_path()
    if db is None:
        return {"ok": False, "detail": "nur für SQLite (PostgreSQL: pg_dump verwenden)"}
    d = backup_dir()
    os.makedirs(d, exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y-%m-%d")
    target = os.path.join(d, f"trader-{stamp}.db")
    src = sqlite3.connect(db)
    dst = sqlite3.connect(target + ".tmp")
    try:
        src.backup(dst)  # consistent copy while the worker keeps writing
    finally:
        dst.close()
        src.close()
    os.replace(target + ".tmp", target)
    from app.strategies import params_path

    if os.path.exists(params_path()):
        shutil.copy(params_path(), os.path.join(d, f"strategy_params-{stamp}.json"))
    keep = int(os.getenv("BACKUP_KEEP", "14"))
    for pattern in ("trader-*.db", "strategy_params-*.json"):
        files = sorted(glob.glob(os.path.join(d, pattern)))
        for old in files[:-keep]:
            os.remove(old)
    size = os.path.getsize(target)
    res = {"ok": True, "file": target, "size_mb": round(size / 1e6, 2), "at": now(), "date": stamp}
    log.info("backup written: %s (%.1f MB)", target, size / 1e6)
    return res


def de(x: float, sign: bool = False, nd: int = 2) -> str:
    """German number format: 1.234,56"""
    s = f"{x:{'+' if sign else ''},.{nd}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def day_summary() -> str:
    st = get_settings()
    lines = []
    start_of_day = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with session_scope() as s:
        for name in [st.account_name] + list(st.extra_accounts):
            acc = get_account(s, name)
            snap = account_snapshot(s, acc)
            closed = s.query(Position).filter(Position.account == name, Position.status == "closed",
                                              Position.exit_time >= start_of_day).all()
            day = snap["equity"] - acc.day_start_equity
            label = st.risk_for(name).label or f"{acc.starting_capital:,.0f} €".replace(",", ".")
            wins = sum(1 for p in closed if (p.pnl_eur or 0) > 0)
            lines.append(f"{label}: {de(snap['equity'])} € ({de(day, True)} € heute, "
                         f"{de((snap['equity'] / acc.starting_capital - 1) * 100, True, 1)} % gesamt), "
                         f"{len(closed)} Trades ({wins} Gewinner), {snap['open_positions']} offen")
    return "\n".join(lines)


def run() -> dict:
    """Called every few minutes by the worker; does each daily task once."""
    out: dict = {}
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    with session_scope() as s:
        b = get_state(s, "backup")
        sm = get_state(s, "daily_summary")
    if b.get("date") != today:
        try:
            res = run_backup()
        except Exception as e:  # noqa: BLE001
            log.exception("backup failed")
            res = {"ok": False, "detail": f"{type(e).__name__}: {e}", "at": now(), "date": today}
            notify.send("AI Trader: Backup fehlgeschlagen", res["detail"], priority="high", tags="warning")
        with session_scope() as s:
            set_state(s, "backup", res)
        out["backup"] = res
    try:
        from app import readiness

        r = readiness.run()
        if r is not None:
            out["readiness"] = f"{r.get('green')}/{r.get('total')}"
    except Exception:  # noqa: BLE001
        log.exception("readiness check failed")
    hour = int(os.getenv("SUMMARY_HOUR", "21"))
    if notify.enabled() and datetime.now(TZ).hour >= hour and sm.get("date") != today:
        text = day_summary()
        notify.send("AI Trader: Tagesbilanz", text, tags="bar_chart")
        with session_scope() as s:
            set_state(s, "daily_summary", {"date": today, "at": now()})
        out["summary"] = text
    return out
