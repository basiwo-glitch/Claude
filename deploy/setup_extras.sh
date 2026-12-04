#!/usr/bin/env bash
# Absicherung + Backups + Push-Benachrichtigungen (einmalig ausführen, als root):
#   bash /opt/ai-trader/deploy/setup_extras.sh
set -euo pipefail
APP=/opt/ai-trader
cd "$APP"

echo ">> 1/3 fail2ban: sperrt IP-Adressen nach 5 falschen SSH-Logins für 1 h (Wiederholungstäter länger)"
apt-get update -qq
apt-get install -y -qq fail2ban python3-systemd >/dev/null
cat > /etc/fail2ban/jail.d/ai-trader-sshd.local <<'JAIL'
[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
bantime.increment = true
bantime.maxtime = 1w
JAIL
systemctl enable -q fail2ban
systemctl restart fail2ban
sleep 2
fail2ban-client status sshd | sed -n '1,8p' || echo "!! fail2ban-Status nicht abrufbar"

echo ">> 2/3 Push-Benachrichtigungen (ntfy)"
if ! grep -q '^NTFY_TOPIC=.' .env; then
  sed -i '/^NTFY_TOPIC=$/d' .env
  echo "NTFY_TOPIC=aitrader-$(openssl rand -hex 8)" >> .env
fi
grep -q '^NTFY_TRADES=' .env || echo "NTFY_TRADES=main" >> .env
grep -q '^SUMMARY_HOUR=' .env || echo "SUMMARY_HOUR=21" >> .env
chown aitrader:aitrader .env && chmod 600 .env
systemctl restart ai-trader-worker ai-trader-api
TOPIC=$(grep '^NTFY_TOPIC=' .env | cut -d= -f2)

echo ">> 3/3 Datensicherung jetzt einmal ausführen (danach automatisch täglich)"
runuser -u aitrader -- bash -c 'set -a; . /opt/ai-trader/.env; set +a; cd /opt/ai-trader; venv/bin/python -c "
from app.db import init_db, session_scope, set_state; init_db()
from app import housekeeping
r = housekeeping.run_backup()
with session_scope() as s: set_state(s, \"backup\", r)
print(\"   Sicherung:\", r.get(\"file\"), r.get(\"size_mb\"), \"MB\")
"; venv/bin/python -m app.notify'

echo
echo "============================================================"
echo " ntfy-App öffnen -> + (Thema abonnieren) -> Thema eingeben:"
echo "     ${TOPIC}"
echo " Server bleibt https://ntfy.sh. Danach kommt eine Testnachricht,"
echo " wenn du diesen Befehl erneut ausführst:"
echo "     runuser -u aitrader -- bash -c 'set -a; . /opt/ai-trader/.env; set +a; cd /opt/ai-trader; venv/bin/python -m app.notify'"
echo " Das Thema ist wie ein Passwort: nicht weitergeben."
echo "============================================================"
