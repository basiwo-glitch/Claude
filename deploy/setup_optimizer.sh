#!/usr/bin/env bash
# Wöchentliche Selbst-Optimierung der Strategien (systemd-Timer, So 03:17 Uhr).
#   bash /opt/ai-trader/deploy/setup_optimizer.sh        Timer einrichten/aktualisieren
#   bash /opt/ai-trader/deploy/setup_optimizer.sh --now  ... und sofort einmal laufen lassen
set -euo pipefail
APP=/opt/ai-trader
cat > /etc/systemd/system/ai-trader-optimize.service <<UNIT
[Unit]
Description=AI Trader - Strategie-Optimierung (Walk-Forward, Krypto + Aktien)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=aitrader
WorkingDirectory=$APP
EnvironmentFile=$APP/.env
ExecStart=$APP/venv/bin/python -m app.research auto
Nice=15
MemoryMax=1200M
TimeoutStartSec=3h
UNIT
cat > /etc/systemd/system/ai-trader-optimize.timer <<'UNIT'
[Unit]
Description=AI Trader - wöchentliche Strategie-Optimierung

[Timer]
OnCalendar=Sun *-*-* 03:17:00 Europe/Berlin
Persistent=true
RandomizedDelaySec=10m

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable -q --now ai-trader-optimize.timer
echo ">> Timer aktiv: $(systemctl list-timers ai-trader-optimize.timer --no-legend | awk '{print $1, $2, $3}')"
if [ "${1:-}" = "--now" ]; then
  systemctl start --no-block ai-trader-optimize.service
  echo ">> Optimierung läuft jetzt im Hintergrund (ca. 10-20 min). Ergebnis kommt per Push."
  echo "   Mitlesen: journalctl -u ai-trader-optimize -f   (Beenden mit Strg+C, die Optimierung läuft weiter)"
fi
