#!/usr/bin/env bash
# Legt einen neuen Kunden (Betrieb) an:  sudo bash neuer_kunde.sh mueller-sanitaer
# Danach die Datei bearbeiten (Name, Leistungen, Preise, PLZ, Telefon) - kein Neustart nötig.
set -euo pipefail
ZIEL=/opt/auftragsassistent
KURZ="${1:-}"
[[ "$KURZ" =~ ^[a-z0-9-]{1,40}$ ]] || { echo "Kurzname nur aus a-z, 0-9 und - (z. B. mueller-sanitaer)"; exit 1; }
DATEI="$ZIEL/betriebe/$KURZ.json"
[ -e "$DATEI" ] && { echo "Gibt es schon: $DATEI"; exit 1; }
set -a; . "$ZIEL/.env"; set +a
TOKEN=$(openssl rand -hex 16)
TOPIC="anfragen-$KURZ-$(openssl rand -hex 4)"
python3 - "$ZIEL/betriebe/demo.json" "$DATEI" "$TOKEN" "$TOPIC" <<'PY'
import json, sys
b = json.load(open(sys.argv[1], encoding="utf-8"))
b["name"] = "NAME DES BETRIEBS"
b["token"] = sys.argv[3]
b["ntfy_topic"] = sys.argv[4]
json.dump(b, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
chown auftrag:auftrag "$DATEI"
echo "Angelegt: $DATEI"
echo
echo "1) Anpassen:   sudo nano $DATEI"
echo "2) Auf der Website des Kunden einbinden:"
echo "   <iframe src=\"https://${DOMAIN}/formular/${KURZ}\" style=\"width:100%;height:640px;border:0\" title=\"Anfrage\"></iframe>"
echo "3) Link für den Kunden (zeigt nur seine Anfragen):"
echo "   https://${DOMAIN}/admin/${KURZ}?token=${TOKEN}"
echo "4) Push aufs Handy des Kunden: ntfy-App installieren, Topic abonnieren: ${TOPIC}"
echo "   (Du bekommst alle Anfragen zusätzlich auf dein Topic ${NTFY_TOPIC})"
