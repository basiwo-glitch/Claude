#!/usr/bin/env bash
# Wöchentliche Selbst-Optimierung der Strategien. STANDARD: AUS.
# Der Langzeittest (docs/langzeittest-2026-12.md) hat gezeigt, dass so ausgewählte Regeln in der Folgewoche
# im Schnitt Geld verlieren. Ohne Argument schaltet dieses Skript den Timer deshalb ab.
#   bash /opt/ai-trader/deploy/setup_optimizer.sh            Timer abschalten (macht auch update_native.sh)
#   bash /opt/ai-trader/deploy/setup_optimizer.sh --enable   wieder einschalten (braucht ACTIVE_RULES=all in .env)
set -euo pipefail
APP=/opt/ai-trader
if [ "${1:-}" != "--enable" ]; then
  systemctl disable -q --now ai-trader-optimize.timer 2>/dev/null || true
  echo ">> Wöchentliche Selbst-Optimierung ist aus. Es handeln nur die festen Regeln."
  exit 0
fi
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
