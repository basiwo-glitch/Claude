#!/usr/bin/env bash
# LIFE//OS als eigene App auf diesem Server einrichten (Homescreen-App, Sync, Push, Kalender).
# Aufruf:  sudo bash /opt/ai-trader/lifeos/install.sh      (erneut ausführen = aktualisieren)
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Bitte zuerst 'sudo -i' eingeben und dann den Befehl noch einmal einfügen."; exit 1; }
DIR="$(cd "$(dirname "$0")" && pwd)"
ENVF=/etc/lifeos.env
TRADER=/opt/ai-trader
PORT=8097
[ -f "$DIR/server.py" ] && [ -f "$DIR/static/index.html" ] || { echo "server.py oder static/index.html fehlt in $DIR"; exit 1; }
chmod 755 "$DIR" "$DIR/static"; chmod 644 "$DIR/server.py" "$DIR"/static/*
d="$DIR"; while [ "$d" != "/" ]; do chmod o+x "$d" 2>/dev/null || true; d="$(dirname "$d")"; done

IP="$(hostname -I | tr ' ' '\n' | grep -E '^[0-9]+\.' | grep -vE '^(10|127|172\.(1[6-9]|2[0-9]|3[01])|192\.168)\.' | head -n1)"
[ -n "$IP" ] || { echo "Öffentliche IP nicht gefunden."; exit 1; }
HOST="life.${IP//./-}.sslip.io"

PW=""
if ! grep -q '^LIFEOS_PASSWORD=..*' "$ENVF" 2>/dev/null; then
  echo; echo "Passwort für LIFE//OS festlegen (beim Tippen siehst du nichts – das ist normal):"
  read -rsp "Passwort: " PW </dev/tty; echo
  [ -n "$PW" ] || { echo "Ohne Passwort geht es nicht."; exit 1; }
fi

echo "1/5  Einstellungen (/etc/lifeos.env, nur für root lesbar)"
umask 077
touch "$ENVF"
PW="$PW" HOST="$HOST" PORT="$PORT" TRADER="$TRADER" python3 - "$ENVF" <<'PY'
import os, secrets, sys
path = sys.argv[1]
def read(p):
    d = {}
    try:
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] == '"':
                    v = v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
                d[k.strip()] = v
    except FileNotFoundError:
        pass
    return d
d = read(path)
if os.environ["PW"]:
    d["LIFEOS_PASSWORD"] = os.environ["PW"]
d["PORT"] = os.environ["PORT"]
d["SITE_URL"] = "https://" + os.environ["HOST"]
d.setdefault("NTFY_TOPIC", "lifeos-" + secrets.token_hex(6))
d.setdefault("CAL_TOKEN", secrets.token_hex(16))
d.setdefault("INTERNAL_TOKEN", secrets.token_hex(24))
t = read(os.path.join(os.environ["TRADER"], ".env"))
if t.get("LIFEOS_MCP_TOKEN"):
    d["TRADER_MCP_URL"] = f'http://127.0.0.1:{t.get("AI_TRADER_PORT") or "8090"}/mcp/{t["LIFEOS_MCP_TOKEN"]}'
q = lambda v: '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
open(path, "w", encoding="utf-8").write("".join(f"{k}={q(v)}\n" for k, v in d.items()))
print("     Live-Daten vom AI Trader:", "an" if d.get("TRADER_MCP_URL") else "aus (erst deploy/setup_lifeos.sh ausführen)")
PY
chmod 600 "$ENVF"

echo "2/5  Dienst einrichten"
cat > /etc/systemd/system/lifeos.service <<EOF2
[Unit]
Description=LIFE//OS
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=$ENVF
WorkingDirectory=$DIR
ExecStart=/usr/bin/python3 $DIR/server.py
DynamicUser=yes
StateDirectory=lifeos
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF2
systemctl daemon-reload
systemctl enable --now lifeos >/dev/null 2>&1
systemctl restart lifeos

echo "3/5  HTTPS-Adresse über Caddy"
if command -v caddy >/dev/null && [ -f /etc/caddy/Caddyfile ]; then
  if ! grep -q "$HOST" /etc/caddy/Caddyfile; then
    cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.bak.$(date +%s)"
    printf '\n%s {\n    reverse_proxy localhost:%s\n}\n' "$HOST" "$PORT" >> /etc/caddy/Caddyfile
  fi
  if caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then systemctl reload caddy
  else echo "!! Caddyfile ungültig – Sicherung zurück"; cp "$(ls -t /etc/caddy/Caddyfile.bak.* | head -1)" /etc/caddy/Caddyfile; systemctl reload caddy; fi
else
  echo "!! Caddy nicht gefunden – App nur lokal auf Port $PORT"
fi

echo "4/5  Claude-Connector: Lesezugriff auf deine LIFE//OS-Daten"
if [ -f "$TRADER/.env" ]; then
  INT="$(grep '^INTERNAL_TOKEN=' "$ENVF" | cut -d= -f2- | tr -d '"')"
  sed -i '/^LIFEOS_APP_URL=/d;/^LIFEOS_INTERNAL_TOKEN=/d' "$TRADER/.env"
  printf 'LIFEOS_APP_URL=http://127.0.0.1:%s\nLIFEOS_INTERNAL_TOKEN=%s\n' "$PORT" "$INT" >> "$TRADER/.env"
  systemctl restart ai-trader-api 2>/dev/null || true
  echo "     an (Werkzeug lifeos_overview im Connector „LIFE OS Live“)"
fi

echo "5/5  Test"
sleep 3
OK=1
curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null || OK=0
TOPIC="$(grep '^NTFY_TOPIC=' "$ENVF" | cut -d= -f2- | tr -d '"')"
python3 - "$TOPIC" <<'PY'
import json, sys, urllib.request
body = {"topic": sys.argv[1], "title": "LIFE//OS verbunden", "message": "Ab jetzt kommen hier deine Erinnerungen an.", "tags": ["white_check_mark"]}
try:
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}), timeout=15)
except Exception as e:
    print("     Test-Push fehlgeschlagen:", e)
PY
echo
echo "==================================================================="
if [ "$OK" = 1 ] && [ "$(systemctl is-active lifeos)" = "active" ]; then echo " LIFE//OS läuft."; else echo " Problem! Bitte Screenshot schicken:"; journalctl -u lifeos -n 15 --no-pager; fi
journalctl -u lifeos -n 1 --no-pager -o cat | sed 's/^/ /'
echo
echo " APP:  https://$HOST"
echo "   iPhone/iPad: in SAFARI öffnen → Passwort → Teilen → „Zum Home-Bildschirm“"
echo
echo " PUSH: App „ntfy“ → + → Thema abonnieren:  $TOPIC"
echo "   (Test-Nachricht wurde gerade gesendet)"
echo
echo " KALENDER: in der App unter System → Erinnerungen & Kalender → „Kalender abonnieren“"
echo "==================================================================="
