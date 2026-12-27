#!/usr/bin/env bash
# Eigene LIFE//OS-Baukasten-Version für eine weitere Person auf diesem Server einrichten.
# Getrennter Dienst, getrennte Daten, eigenes Passwort, eigene Push-Erinnerungen und eigene Adresse.
# Aufruf:  sudo bash /opt/ai-trader/lifeos/install_friend.sh NAME      (z. B. max)
# Erneut ausführen = aktualisieren (Passwort bleibt). Neues Passwort: Zeile LIFEOS_PASSWORD in /etc/lifeos-NAME.env löschen.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Bitte zuerst 'sudo -i' eingeben und dann den Befehl noch einmal einfügen."; exit 1; }
NAME="$(echo "${1:-}" | tr 'A-Z' 'a-z' | tr -cd 'a-z0-9')"
[ -n "$NAME" ] && [ ${#NAME} -le 20 ] || { echo "Aufruf: sudo bash $0 NAME   (nur Buchstaben/Ziffern, z. B. max)"; exit 1; }
[ "$NAME" != "life" ] || { echo "Den Namen 'life' benutzt schon deine eigene App."; exit 1; }
DIR="$(cd "$(dirname "$0")" && pwd)"
SVC="lifeos-$NAME"
ENVF="/etc/$SVC.env"
[ -f "$DIR/server.py" ] && [ -f "$DIR/static/index.html" ] || { echo "server.py oder static/index.html fehlt in $DIR"; exit 1; }
chmod 755 "$DIR" "$DIR/static"; chmod 644 "$DIR/server.py" "$DIR"/static/*
d="$DIR"; while [ "$d" != "/" ]; do chmod o+x "$d" 2>/dev/null || true; d="$(dirname "$d")"; done

IP="$(hostname -I | tr ' ' '\n' | grep -E '^[0-9]+\.' | grep -vE '^(10|127|172\.(1[6-9]|2[0-9]|3[01])|192\.168)\.' | head -n1)"
[ -n "$IP" ] || { echo "Öffentliche IP nicht gefunden."; exit 1; }
HOST="${NAME}.${IP//./-}.sslip.io"

# Port: vorhandenen behalten, sonst den ersten freien ab 8101
PORT="$(grep '^PORT=' "$ENVF" 2>/dev/null | cut -d= -f2- | tr -d '"' || true)"
if [ -z "$PORT" ]; then
  PORT=8101
  while ss -ltn | grep -q ":$PORT " || grep -qs "^PORT=\"\?$PORT\"\?$" /etc/lifeos*.env; do PORT=$((PORT + 1)); done
fi

echo "1/4  Einstellungen ($ENVF, nur für root lesbar)"
umask 077
touch "$ENVF"
NEWPW="$(HOST="$HOST" PORT="$PORT" python3 - "$ENVF" <<'PY'
import os, secrets, sys
path = sys.argv[1]
d = {}
for line in open(path, encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] == '"':
            v = v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        d[k.strip()] = v
new = ""
if not d.get("LIFEOS_PASSWORD"):
    alpha = "abcdefghjkmnpqrstuvwxyz23456789"
    new = "-".join("".join(secrets.choice(alpha) for _ in range(4)) for _ in range(3))
    d["LIFEOS_PASSWORD"] = new
d["PORT"] = os.environ["PORT"]
d["SITE_URL"] = "https://" + os.environ["HOST"]
d["EDITION"] = "baukasten"
d["MONITOR"] = "0"
d["LANDING"] = "0"
d.setdefault("NTFY_TOPIC", "lifeos-" + secrets.token_hex(6))
d.setdefault("CAL_TOKEN", secrets.token_hex(16))
for k in ("TRADER_MCP_URL", "QUOTEN_URL", "INTERNAL_TOKEN"):
    d.pop(k, None)  # keine Verbindung zu deinen Projekten oder zum Claude-Connector
q = lambda v: '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
open(path, "w", encoding="utf-8").write("".join(f"{k}={q(v)}\n" for k, v in d.items()))
print(new)
PY
)"
chmod 600 "$ENVF"

echo "2/4  Dienst $SVC (Port $PORT)"
cat > "/etc/systemd/system/$SVC.service" <<EOF2
[Unit]
Description=LIFE//OS Baukasten ($NAME)
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=$ENVF
WorkingDirectory=$DIR
ExecStart=/usr/bin/python3 $DIR/server.py
DynamicUser=yes
StateDirectory=$SVC
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF2
systemctl daemon-reload
systemctl enable --now "$SVC" >/dev/null 2>&1
systemctl restart "$SVC"

echo "3/4  HTTPS-Adresse über Caddy"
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

echo "4/4  Test"
sleep 3
OK=1; curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null || OK=0
TOPIC="$(grep '^NTFY_TOPIC=' "$ENVF" | cut -d= -f2- | tr -d '"')"
echo
echo "==================================================================="
if [ "$OK" = 1 ] && [ "$(systemctl is-active "$SVC")" = "active" ]; then echo " LIFE//OS Baukasten für '$NAME' läuft."; else echo " Problem! Bitte Screenshot schicken:"; journalctl -u "$SVC" -n 15 --no-pager; fi
echo
echo " Das schickst du $NAME:"
echo "   App:       https://$HOST"
if [ -n "$NEWPW" ]; then echo "   Passwort:  $NEWPW"; else echo "   Passwort:  unverändert (steht in $ENVF)"; fi
echo "   iPhone:    in SAFARI öffnen → Passwort → Teilen → „Zum Home-Bildschirm“"
echo "   Push:      App „ntfy“ → + → Thema abonnieren:  $TOPIC"
echo
echo " Updates kommen automatisch mit:  cd /opt/ai-trader && git pull --ff-only && sudo systemctl restart $SVC"
echo " Hinweis: Die Daten liegen auf deinem Server. Sag $NAME ehrlich, dass du als Admin technisch Zugriff hättest."
echo "==================================================================="
