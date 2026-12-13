"""Pipeline: scan -> technical analysis -> signals -> risk -> execution -> persist.

Every step writes its timing/status into ``cycles.steps`` — that is the technical
proof that each step actually ran. When no trade happens the reason is stored.
"""
from __future__ import annotations

import logging
import time
import traceback

from app.agents.execution import ExecutionAgent
from app.agents.performance import PerformanceAnalyst
from app.agents.risk import RiskManager, kill_switch_state
from app.agents.scanner import MarketScanner
from app.agents.strategist import StrategyAnalyst
from app.agents.technical import TechnicalAnalyst
from app.config import get_settings
from app.data.hub import MarketData
from app.db import Cycle, Signal, StrategyState, now, session_scope
from app.engine.portfolio import ACCOUNT_LOCK, accrue_margin_interest, get_account, record_equity
from app.strategies import STRATEGIES

log = logging.getLogger(__name__)


def ensure_strategy_rows() -> None:
    with session_scope() as s:
        for name in STRATEGIES:
            if s.get(StrategyState, name) is None:
                s.add(StrategyState(name=name, enabled=True, stats={}))


class Orchestrator:
    def __init__(self, md: MarketData, account: str | None = None, is_test: bool | None = None,
                 agent_prefix: str = ""):
        st = get_settings()
        self.md = md
        self.account = account or st.account_name
        self.is_test = st.is_synthetic if is_test is None else is_test
        # extra paper accounts (e.g. PAPER_1K with 1 000 EUR) trade the same signals with their own capital
        self.extra_accounts = list(st.extra_accounts) if account is None else []
        p = agent_prefix
        self.scanner = MarketScanner(md, prefix=p)
        self.technical = TechnicalAnalyst(md, prefix=p)
        self.strategist = StrategyAnalyst(md, prefix=p)
        self.risk = RiskManager(md, prefix=p)
        self.execution = ExecutionAgent(md, prefix=p)
        self.performance = PerformanceAnalyst(prefix=p)
        ensure_strategy_rows()
        with session_scope() as s:
            get_account(s, self.account)
            for name in self.extra_accounts:
                get_account(s, name)

    @property
    def accounts(self) -> list[str]:
        return [self.account] + self.extra_accounts

    def _extra_accounts_trade(self, cid: int, signal_ids: list[int]) -> dict:
        """Copy this cycle's new signals to every extra account, then risk review + execution there."""
        out = {}
        for name in self.extra_accounts:
            clone_ids = []
            with session_scope() as s:
                for sid in signal_ids:
                    g = s.get(Signal, sid)
                    if g is None:
                        continue
                    c = Signal(**{col.name: getattr(g, col.name) for col in Signal.__table__.columns
                                  if col.name not in ("id", "account", "status", "risk_notes", "veto_reason")})
                    c.account, c.status, c.risk_notes = name, "proposed", {}
                    s.add(c)
                    s.flush()
                    clone_ids.append(c.id)
            approved, _ = self.risk.review(cid, clone_ids, name)
            executed, _ = self.execution.execute(cid, approved, name)
            out[name] = {"signals": len(clone_ids), "approved": len(approved), "executed": len(executed)}
        return out

    def run_cycle(self) -> dict:
        with session_scope() as s:
            cyc = Cycle(account=self.account, started_at=now(), status="running", steps={})
            s.add(cyc)
            s.flush()
            cid = cyc.id
        steps: dict[str, dict] = {}
        summary: dict = {"cycle_id": cid}

        def step(name: str, fn):
            t0 = time.time()
            try:
                out = fn()
                steps[name] = {"ok": True, "sec": round(time.time() - t0, 2), "at": now()}
                return out
            except Exception as e:
                steps[name] = {"ok": False, "sec": round(time.time() - t0, 2), "at": now(), "error": str(e)[:300]}
                raise

        try:
            ranked, scan_res = step("1_marktdaten_scan", lambda: self.scanner.run(cid))
            analyses = step("2_technische_analyse", lambda: self.technical.run(cid, ranked))
            signal_ids, strat_res = step("3_signale", lambda: self.strategist.run(cid, analyses, self.account, self.is_test))
            approved, risk_res = step("4_risikopruefung", lambda: self.risk.review(cid, signal_ids, self.account))
            executed, exec_res = step("5_ausfuehrung", lambda: self.execution.execute(cid, approved, self.account))
            extra = (step("5b_zusatzkonten", lambda: self._extra_accounts_trade(cid, signal_ids))
                     if self.extra_accounts else {})
            mon = step("6_positionen", self.run_monitor)

            def _save():
                with ACCOUNT_LOCK, session_scope() as s:
                    for name in self.accounts:
                        record_equity(s, get_account(s, name), force=True)
            step("7_speichern", _save)
            reason = None
            if not executed:
                with session_scope() as s:
                    ks = kill_switch_state(s)
                if ks.get("active"):
                    reason = f"Kill Switch aktiv: {ks.get('reason')}"
                elif not signal_ids:
                    reason = ("Keine Strategie-Bedingungen vollständig erfüllt. Nächste Setups: "
                              + "; ".join(strat_res.get("closest_setups", [])[:3]))
                elif not approved:
                    reason = "Alle Signale vom Risk Manager abgelehnt: " + " | ".join(risk_res.get("vetoes", [])[:3])
                else:
                    reason = "Freigegebene Orders nicht ausgeführt: " + "; ".join(exec_res.get("failed", [])[:3])
            summary.update({
                "markets_scanned": scan_res.get("markets_scanned", 0), "analysed": len(analyses),
                "signals": len(signal_ids), "approved": len(approved), "executed": len(executed),
                "closed": len(mon.get("closed", [])), "no_trade_reason": reason, "extra_accounts": extra,
            })
            with session_scope() as s:
                c = s.get(Cycle, cid)
                c.finished_at = now()
                c.status = "ok"
                c.markets_scanned = summary["markets_scanned"]
                c.candidates = min(len(ranked), get_settings().deep_scan_top_n)
                c.analysed = len(analyses)
                c.signals = len(signal_ids)
                c.approved = len(approved)
                c.executed = len(executed)
                c.no_trade_reason = reason
                c.steps = steps
            self.risk.register_cycle_result(True, self.account)
            summary["status"] = "ok"
        except Exception as e:  # noqa: BLE001
            log.error("cycle %s failed: %s\n%s", cid, e, traceback.format_exc(limit=8))
            with session_scope() as s:
                c = s.get(Cycle, cid)
                c.finished_at = now()
                c.status = "error"
                c.error = f"{type(e).__name__}: {e}"[:2000]
                c.steps = steps
                c.no_trade_reason = f"Zyklus abgebrochen: {e}"[:500]
            self.risk.register_cycle_result(False, self.account)
            summary.update({"status": "error", "error": str(e)})
        return summary

    def run_monitor(self) -> dict:
        res = {}
        for name in self.accounts:
            with session_scope() as s:
                accrue_margin_interest(s, get_account(s, name))
            self.risk.check_account_limits(name)
            res[name] = self.execution.monitor(name)
        main = dict(res[self.account])
        main["closed"] = [p for r in res.values() for p in r.get("closed", [])]
        return main

    def run_performance(self) -> dict:
        res = {name: self.performance.run(name) for name in self.accounts}
        return res[self.account]
