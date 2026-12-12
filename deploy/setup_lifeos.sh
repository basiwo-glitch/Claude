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
# Quotenradar (falls auf diesem Server installiert): Port + Passwort aus /etc/quotenradar.env übernehmen
if [ -f /etc/quotenradar.env ]; then
  python3 - /etc/quotenradar.env "$ENV" <<'PY'
import base64, sys
src, dst = sys.argv[1], sys.argv[2]
d = {}
for line in open(src, encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] == '"':
            v = v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        d[k.strip()] = v
port = d.get("PORT") or "8095"
pw = d.get("APP_PASSWORD", "")
lines = [l for l in open(dst, encoding="utf-8").read().splitlines()
         if not l.startswith(("QUOTEN_URL=", "QUOTEN_PASSWORD_B64="))]
lines += [f"QUOTEN_URL=http://127.0.0.1:{port}", f"QUOTEN_PASSWORD_B64={base64.b64encode(pw.encode()).decode()}"]
open(dst, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print(f">> Quotenradar gefunden (Port {port}, Passwort {'übernommen' if pw else 'keins gesetzt'})")
PY
fi
TOKEN="$(grep '^LIFEOS_MCP_TOKEN=' "$ENV" | tail -1 | cut -d= -f2-)"
DOMAIN="$(grep '^DOMAIN=' "$ENV" | tail -1 | cut -d= -f2-)"
PORT="${AI_TRADER_PORT:-8090}"
if [ -f /etc/systemd/system/ai-trader-api.service ]; then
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
  echo "   OK – AI Trader antwortet mit Live-Daten"
  if grep -q '^QUOTEN_URL=' "$ENV"; then
    QCALL='{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"quoten_live_status","arguments":{}}}'
    if curl -fsS -H 'Content-Type: application/json' -d "$QCALL" "$BASE/mcp/$TOKEN" | grep -q '"isError": *false'; then
      echo "   OK – Quotenradar antwortet mit Live-Daten"
    else
      echo "!! Quotenradar antwortet nicht: $(curl -fsS -H 'Content-Type: application/json' -d "$QCALL" "$BASE/mcp/$TOKEN" | head -c 300)"
    fi
  fi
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
