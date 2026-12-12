#!/usr/bin/env bash
# Update der nativen Installation: neuen Code holen, Abhängigkeiten, Dienste neu starten.
set -euo pipefail
APP=/opt/ai-trader
cd "$APP"
git config --global --add safe.directory "$APP" 2>/dev/null || true
git pull --ff-only
"$APP/venv/bin/pip" install -q -r requirements-dev.txt || true
chown -R aitrader:aitrader "$APP"
bash "$APP/deploy/setup_optimizer.sh" >/dev/null 2>&1 || true
systemctl restart ai-trader-worker ai-trader-api
systemctl restart lifeos 2>/dev/null || true
sleep 3
systemctl is-active ai-trader-worker ai-trader-api
