"""Backups, daily summary and push notifications."""
import os

from app import housekeeping, notify
from app.db import get_state, session_scope
from app.engine.portfolio import get_account


def test_backup_rotation(monkeypatch):
    monkeypatch.setenv("BACKUP_KEEP", "2")
    with session_scope() as s:
        get_account(s, "PAPER")
    d = housekeeping.backup_dir()
    os.makedirs(d, exist_ok=True)
    for day in ("2020-01-01", "2020-01-02", "2020-01-03"):
        open(os.path.join(d, f"trader-{day}.db"), "w").close()
    r = housekeeping.run_backup()
    assert r["ok"] and os.path.getsize(r["file"]) > 0
    files = sorted(f for f in os.listdir(d) if f.startswith("trader-"))
    assert len(files) == 2 and files[-1] == os.path.basename(r["file"])
    import sqlite3

    assert sqlite3.connect(r["file"]).execute("select count(*) from accounts").fetchone()[0] == 1


def test_run_once_per_day_and_summary(monkeypatch):
    from app import readiness

    monkeypatch.setattr(readiness, "run", lambda md=None: None)
    sent = []
    monkeypatch.setenv("NTFY_TOPIC", "test-topic")
    monkeypatch.setenv("SUMMARY_HOUR", "0")
    monkeypatch.setattr(notify, "send", lambda title, msg, **kw: sent.append((title, msg)) or True)
    out = housekeeping.run()
    assert out["backup"]["ok"] and "summary" in out
    assert sent and sent[0][0] == "AI Trader: Tagesbilanz" and "10.000,00 €" in sent[0][1]
    assert housekeeping.run() == {}  # second call on the same day does nothing
    with session_scope() as s:
        assert get_state(s, "backup")["ok"]


def test_notify_posts_to_ntfy(monkeypatch):
    calls = []

    class R:
        status_code = 200
        text = ""

    monkeypatch.setattr(notify.requests, "post", lambda url, data, timeout, headers: calls.append((url, data, headers)) or R())
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    assert notify.send("t", "m", wait=True) is False and not calls  # not configured -> nothing sent
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert notify.send("Täst", "Nachricht", wait=True)
    assert calls[0][0] == "https://ntfy.sh/abc" and calls[0][1] == "Nachricht".encode()
    monkeypatch.setenv("NTFY_TRADES", "main")
    assert notify.trade_enabled("PAPER", "PAPER") and not notify.trade_enabled("PAPER_1K", "PAPER")
    monkeypatch.setenv("NTFY_TRADES", "off")
    assert not notify.trade_enabled("PAPER", "PAPER")
