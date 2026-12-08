#!/usr/bin/env bash
# Installiert den Auftragsassistenten auf einem Debian/Ubuntu-Server, auch neben dem AI Trader.
#
#   curl -fsSL https://raw.githubusercontent.com/basiwo-glitch/Claude/main/auftragsassistent/deploy/install.sh -o install.sh
#   sudo DOMAIN=deine-domain.de bash install.sh
#
# * Code nach /opt/auftragsassistent (eigener git-Klon), Daten in /opt/auftragsassistent/daten
# * eigener Systembenutzer, Python-venv, systemd-Dienst nur auf 127.0.0.1:${PORT}
# * Caddy (wird installiert, falls nicht vorhanden): HTTPS-Zertifikat automatisch,
#   bestehende Seiten im Caddyfile bleiben unverändert, es wird nur ein Block angehängt
# * Ohne DOMAIN: Test-Adresse <ip-mit-bindestrichen>.sslip.io
# * Erneut ausführen = Update (git pull, Abhängigkeiten, Neustart). Die .env bleibt erhalten.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo ausführen."; exit 1; }

ZIEL=/opt/auftragsassistent
REPO="${REPO:-https://github.com/basiwo-glitch/Claude.git}"
PORT="${AA_PORT:-8091}"

echo ">> Pakete"
apt-get update -qq
apt-get install -y -qq python3 python3-venv git curl openssl debian-keyring debian-archive-keyring apt-transport-https gpg >/dev/null

echo ">> Code holen"
if [ -d "$ZIEL/code/.git" ]; then
  git -C "$ZIEL/code" pull -q --ff-only
else
  mkdir -p "$ZIEL"
  git clone -q --depth 1 "$REPO" "$ZIEL/code"
fi
id auftrag >/dev/null 2>&1 || useradd --system --home "$ZIEL" --shell /usr/sbin/nologin auftrag
mkdir -p "$ZIEL/daten" "$ZIEL/betriebe"
# Beispielbetrieb nur beim ersten Mal kopieren; eigene Kunden-JSONs liegen außerhalb des Codes
[ -f "$ZIEL/betriebe/demo.json" ] || cp "$ZIEL/code/auftragsassistent/betriebe/demo.json" "$ZIEL/betriebe/"

echo ">> Python-Umgebung"
[ -d "$ZIEL/venv" ] || python3 -m venv "$ZIEL/venv"
"$ZIEL/venv/bin/pip" install -q --upgrade pip
"$ZIEL/venv/bin/pip" install -q -r "$ZIEL/code/auftragsassistent/requirements.txt"

if [ ! -f "$ZIEL/.env" ]; then
  echo ">> .env anlegen"
  IP=$(curl -4 -fsS https://api.ipify.org || hostname -I | awk '{print $1}')
  cat > "$ZIEL/.env" <<EOF
# Auftragsassistent - Einstellungen. Nach Änderungen: sudo systemctl restart auftragsassistent
DOMAIN=${DOMAIN:-$(echo "$IP" | tr '.' '-').sslip.io}
DB_PFAD=$ZIEL/daten/daten.sqlite3
BETRIEBE_DIR=$ZIEL/betriebe
ADMIN_TOKEN=$(openssl rand -hex 16)
NTFY_TOPIC=auftrag-$(openssl rand -hex 6)
LIMIT_PRO_STUNDE=20

# KI: API-Key aus https://platform.claude.com eintragen (sonst Regeln, kostenlos)
ANTHROPIC_API_KEY=
CLAUDE_MODEL=claude-opus-5-5

# Impressum / Datenschutz (erscheinen öffentlich auf der Website)
IMPRESSUM_NAME=
# Zeilen mit | trennen, z. B.: Musterweg 1|12345 Musterstadt
IMPRESSUM_ANSCHRIFT=
IMPRESSUM_EMAIL=
IMPRESSUM_TELEFON=
IMPRESSUM_KLEINUNTERNEHMER=ja
IMPRESSUM_UST_ID=
IMPRESSUM_HOSTER=
EOF
elif [ -n "${DOMAIN:-}" ]; then
  sed -i "s|^DOMAIN=.*|DOMAIN=${DOMAIN}|" "$ZIEL/.env"
fi
chmod 600 "$ZIEL/.env"
chown -R auftrag:auftrag "$ZIEL"
set -a; . "$ZIEL/.env"; set +a

echo ">> systemd-Dienst"
cat > /etc/systemd/system/auftragsassistent.service <<EOF
[Unit]
Description=Auftragsassistent (Website + KI-Anfrage-Assistent)
After=network-online.target
Wants=network-online.target

[Service]
User=auftrag
WorkingDirectory=$ZIEL/code
EnvironmentFile=$ZIEL/.env
ExecStart=$ZIEL/venv/bin/uvicorn auftragsassistent.app:app --host 127.0.0.1 --port $PORT --proxy-headers --forwarded-allow-ips 127.0.0.1
Restart=always
RestartSec=5
MemoryMax=400M
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$ZIEL/daten
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable -q auftragsassistent
systemctl restart auftragsassistent

echo ">> Caddy"
if ! command -v caddy >/dev/null 2>&1; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -qq && apt-get install -y -qq caddy >/dev/null
fi
if ! grep -q "^${DOMAIN} {" /etc/caddy/Caddyfile 2>/dev/null; then
  cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.bak-$(date +%Y%m%d%H%M%S)" 2>/dev/null || true
  cat >> /etc/caddy/Caddyfile <<EOF

# Auftragsassistent (angehängt von install.sh)
${DOMAIN} {
	encode gzip
	reverse_proxy 127.0.0.1:${PORT}
	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options nosniff
		Referrer-Policy strict-origin-when-cross-origin
		-Server
	}
}
EOF
fi
if caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
  systemctl reload caddy || systemctl restart caddy
else
  echo "!! Caddyfile ungültig - Sicherung wird zurückgespielt"
  cp "$(ls -t /etc/caddy/Caddyfile.bak-* | head -1)" /etc/caddy/Caddyfile
  systemctl reload caddy
fi

echo ">> Prüfen"
for i in $(seq 1 20); do curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1 && break; sleep 1; done
LOKAL=$(curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1 && echo ok || echo FEHLER)
OEFFENTLICH=$(curl -fsS --max-time 20 "https://${DOMAIN}/health" >/dev/null 2>&1 && echo ok || echo "noch nicht (DNS/Zertifikat braucht evtl. ein paar Minuten)")

echo "============================================================"
echo " Dienst lokal:   $LOKAL"
echo " HTTPS:          $OEFFENTLICH"
echo " Website:        https://${DOMAIN}"
echo " Demo:           https://${DOMAIN}/demo"
echo " Push-Topic:     ${NTFY_TOPIC}   (in der ntfy-App abonnieren)"
echo " Anfragen-Liste: https://${DOMAIN}/api/anfragen/demo?token=${ADMIN_TOKEN}"
echo " Einstellungen:  sudo nano $ZIEL/.env  (Impressum, API-Key), danach"
echo "                 sudo systemctl restart auftragsassistent"
echo " Logs:           journalctl -u auftragsassistent -f"
echo " Update:         sudo bash $ZIEL/code/auftragsassistent/deploy/install.sh"
echo "============================================================"
