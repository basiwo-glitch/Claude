#!/usr/bin/env bash
# LIFE//OS Live-Connector einrichten: Token erzeugen (falls nötig), API neu starten, URL ausgeben.
# Aufruf auf dem Server:  cd /opt/ai-trader && git pull --ff-only && bash deploy/setup_lifeos.sh
set -euo pipefail
APP="${APP:-/opt/ai-trader}"
ENV="$APP/.env"
[ -f "$ENV" ] || { echo "!! $ENV fehlt – erst deploy/install_native.sh ausführen"; exit 1; }
if ! grep -q '^LIFEOS_MCP_TOKEN=..*' "$ENV"; then
  TOKEN="$(openssl rand -hex 24)"
  if grep -q '^LIFEOS_MCP_TOKEN=' "$ENV"; then sed -i "s|^LIFEOS_MCP_TOKEN=.*|LIFEOS_MCP_TOKEN=${TOKEN}|" "$ENV"
  else printf '\nLIFEOS_MCP_TOKEN=%s\n' "$TOKEN" >> "$ENV"; fi
  echo ">> neuer Token erzeugt"
fi
TOKEN="$(grep '^LIFEOS_MCP_TOKEN=' "$ENV" | tail -1 | cut -d= -f2-)"
DOMAIN="$(grep '^DOMAIN=' "$ENV" | tail -1 | cut -d= -f2-)"
PORT="${AI_TRADER_PORT:-8090}"
if systemctl list-units --type=service 2>/dev/null | grep -q ai-trader-api; then
  "$APP/venv/bin/pip" install -q -r "$APP/requirements.txt" || true
  systemctl restart ai-trader-api; sleep 3
  BASE="http://127.0.0.1:${PORT}"
else
  (cd "$APP" && docker compose up -d --build api >/dev/null); sleep 5
  BASE="https://${DOMAIN}"
fi
echo ">> Selbsttest"
INIT='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"setup","version":"1"}}}'
CALL='{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"trader_live_status","arguments":{}}}'
if curl -fsS -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d "$INIT" "$BASE/mcp/$TOKEN" | grep -q protocolVersion \
 && curl -fsS -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d "$CALL" "$BASE/mcp/$TOKEN" | grep -q '"isError": *false'; then
  echo "   OK – Connector antwortet mit Live-Daten"
else
  echo "!! Selbsttest fehlgeschlagen – Logs: journalctl -u ai-trader-api -n 50"; exit 1
fi
echo
echo "=================================================================="
echo " In Claude: Einstellungen → Connectors → Hinzufügen → Custom → Web"
echo " Name:  LIFE OS Live"
echo " URL:   https://${DOMAIN}/mcp/${TOKEN}"
echo " Authentifizierung: keine (der Token in der URL ist das Passwort)"
echo "=================================================================="
