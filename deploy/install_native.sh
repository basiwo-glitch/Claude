#!/usr/bin/env bash
# Installation OHNE Docker, neben anderen Diensten auf demselben Server
# (getestet für Debian 12/13 und Ubuntu 22.04/24.04 mit vorhandenem Caddy).
#
#   bash /opt/ai-trader/deploy/install_native.sh
#
# * eigener Systembenutzer "aitrader", Python-venv, SQLite in /opt/ai-trader/data
# * systemd-Dienste ai-trader-worker (24/7) und ai-trader-api (nur 127.0.0.1:8090)
# * Caddy: es wird nur ein zusätzlicher Block angehängt (bestehende Seiten bleiben),
#   Domain <ip-mit-bindestrichen>.sslip.io, HTTPS-Zertifikat automatisch
# * Danach: Marktdaten-Check, Tests, kontrollierter Selbsttest
set -euo pipefail
APP=/opt/ai-trader
PORT="${AI_TRADER_PORT:-8090}"
cd "$APP"

echo ">> Pakete"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git curl openssl >/dev/null

echo ">> Benutzer und Verzeichnisse"
id aitrader >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin aitrader
mkdir -p "$APP/data/logs"

echo ">> Python-Umgebung (dauert einige Minuten)"
[ -d "$APP/venv" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
if ! "$APP/venv/bin/pip" install -q -r requirements-dev.txt; then
  echo "!! Exakte Versionen nicht verfügbar - installiere kompatible Versionen"
  "$APP/venv/bin/pip" install -q fastapi uvicorn pydantic "SQLAlchemy>=2,<2.1" "psycopg[binary]" requests numpy \
      python-dotenv pytest pandas httpx
fi

if [ ! -f "$APP/.env" ]; then
  echo ">> .env erzeugen"
  IP=$(curl -4 -fsS https://api.ipify.org || hostname -I | awk '{print $1}')
  DOMAIN="${DOMAIN:-$(echo "$IP" | tr '.' '-').sslip.io}"
  cp .env.example .env
  sed -i "s|^DASHBOARD_PASSWORD=.*|DASHBOARD_PASSWORD=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20)|" .env
  sed -i "s|^POSTGRES_PASSWORD=.*|# (nicht genutzt: SQLite)|" .env
  sed -i "s|^DOMAIN=.*|DOMAIN=${DOMAIN}|" .env
  cat >> .env <<EOF

# ---- native Installation ----
DATABASE_URL=sqlite:///$APP/data/trader.db
LOG_DIR=$APP/data/logs
EOF
fi
chmod 600 .env
chown -R aitrader:aitrader "$APP"
set -a; . "$APP/.env"; set +a

echo ">> systemd-Dienste"
cat > /etc/systemd/system/ai-trader-worker.service <<EOF
[Unit]
Description=AI Trader - Hintergrund-Worker (Agenten, Paper-Trading)
After=network-online.target
Wants=network-online.target

[Service]
User=aitrader
WorkingDirectory=$APP
EnvironmentFile=$APP/.env
ExecStart=$APP/venv/bin/python -m app.worker
Restart=always
RestartSec=10
Nice=10
MemoryMax=1500M

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/ai-trader-api.service <<EOF
[Unit]
Description=AI Trader - Dashboard/API
After=network-online.target

[Service]
User=aitrader
WorkingDirectory=$APP
EnvironmentFile=$APP/.env
ExecStart=$APP/venv/bin/uvicorn app.api.main:app --host 127.0.0.1 --port $PORT --proxy-headers
Restart=always
RestartSec=5
Nice=5
MemoryMax=700M

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable -q --now ai-trader-worker ai-trader-api
systemctl restart ai-trader-worker ai-trader-api

echo ">> Caddy: zusätzlichen Block für ${DOMAIN} anhängen"
if command -v caddy >/dev/null 2>&1; then
  if ! grep -q "^${DOMAIN} " /etc/caddy/Caddyfile 2>/dev/null; then
    cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.bak-$(date +%Y%m%d%H%M%S)"
    cat >> /etc/caddy/Caddyfile <<EOF

# AI Trader (angehängt von install_native.sh)
${DOMAIN} {
	encode gzip
	reverse_proxy 127.0.0.1:${PORT}
}
EOF
  fi
  if caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
    systemctl reload caddy
  else
    echo "!! Caddyfile ungültig - Sicherung wird zurückgespielt"
    cp "$(ls -t /etc/caddy/Caddyfile.bak-* | head -1)" /etc/caddy/Caddyfile
    systemctl reload caddy
  fi
else
  echo "!! Caddy nicht installiert - Dashboard nur lokal auf Port ${PORT}"
fi

echo ">> Warten bis die API antwortet"
for i in $(seq 1 30); do curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1 && break; sleep 2; done

run() { runuser -u aitrader -- bash -c 'set -a; . /opt/ai-trader/.env; set +a; exec "$@"' _ "$@"; }
echo ">> Echte Marktdaten prüfen"
run "$APP/venv/bin/python" -m app.datacheck || echo "!! Marktdaten-Check fehlgeschlagen"
echo ">> Tests (ca. 2-3 Minuten)"
run "$APP/venv/bin/python" -m pytest -q -p no:cacheprovider tests || echo "!! Tests fehlgeschlagen"
echo ">> Kontrollierter Selbsttest (künstlicher Datensatz, Konto SELFTEST)"
run "$APP/venv/bin/python" -m app.selftest | grep -E '"ok"|"name"' | head -14 || true

echo
echo "Dienste:"
systemctl is-active ai-trader-worker ai-trader-api | paste -sd' ' | sed 's/^/  worker, api: /'
echo "============================================================"
echo " Dashboard:  https://${DOMAIN}"
echo " Benutzer:   admin"
echo " Passwort:   ${DASHBOARD_PASSWORD}"
echo " Logs:       journalctl -u ai-trader-worker -f"
echo " Update:     bash $APP/deploy/update_native.sh"
echo "============================================================"
