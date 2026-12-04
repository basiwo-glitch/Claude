"""Push notifications via ntfy (free iPhone/Android app, https://ntfy.sh).

Configured with NTFY_TOPIC (a long random name = the "password" of the channel) and
optionally NTFY_SERVER. Without a topic nothing is sent. Sending never blocks or breaks
trading: messages go out in a background thread and errors are only logged.

NTFY_TRADES: "main" (default: trades of the main account), "all" (every account), "off".
"""
from __future__ import annotations

import logging
import os
import threading

import requests

log = logging.getLogger("notify")


def _topic() -> str | None:
    return os.getenv("NTFY_TOPIC") or None


def enabled() -> bool:
    return _topic() is not None


def send(title: str, message: str, priority: str = "default", tags: str = "", wait: bool = False) -> bool:
    topic = _topic()
    if not topic:
        return False
    server = (os.getenv("NTFY_SERVER") or "https://ntfy.sh").rstrip("/")

    def _post() -> bool:
        try:
            r = requests.post(f"{server}/{topic}", data=message.encode("utf-8"), timeout=10,
                              headers={"Title": title.encode("utf-8"), "Priority": priority, "Tags": tags})
            if r.status_code >= 300:
                log.warning("ntfy answered %s: %s", r.status_code, r.text[:200])
                return False
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("ntfy not reachable: %s", e)
            return False

    if wait:
        return _post()
    threading.Thread(target=_post, daemon=True).start()
    return True


def trade_enabled(account: str, main_account: str) -> bool:
    mode = (os.getenv("NTFY_TRADES") or "main").lower()
    if mode == "off":
        return False
    return mode == "all" or account == main_account


def main() -> int:
    """`python -m app.notify test` sends a test message."""
    if not enabled():
        print("NTFY_TOPIC ist nicht gesetzt.")
        return 1
    ok = send("AI Trader", "Test: Benachrichtigungen funktionieren.", tags="white_check_mark", wait=True)
    print("gesendet" if ok else "Senden fehlgeschlagen")
    return 0 if ok else 1


if __name__ == "__main__":
    import sys

    sys.exit(main())
