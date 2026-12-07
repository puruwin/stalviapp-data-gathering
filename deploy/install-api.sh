#!/usr/bin/env bash
# Instala el servicio systemd del API (F9). Como root:
#   STALVI_USER=stalvi bash deploy/install-api.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="${STALVI_USER:?Define STALVI_USER=<usuario sin privilegios>}"

[ "$(id -u)" -eq 0 ] || { echo "Ejecuta como root." >&2; exit 1; }
[ "$RUN_USER" != "root" ] || { echo "El API no debe correr como root." >&2; exit 1; }
[ -x "$REPO/.venv/bin/uvicorn" ] || { echo "Falta uvicorn: $REPO/.venv/bin/pip install -r api/requirements.txt" >&2; exit 1; }
for var in API_JWT_SECRET APP_DATABASE_URL DATABASE_URL API_INVITE_CODES API_CORS_ORIGINS; do
    grep -q "^$var=." "$REPO/.env" || { echo "Falta $var en $REPO/.env (ver deploy/F9-beta.md)." >&2; exit 1; }
done

sed -e "s|@USER@|$RUN_USER|g" -e "s|@REPO@|$REPO|g" "$REPO/deploy/systemd/stalvi-api.service" \
    > /etc/systemd/system/stalvi-api.service
systemctl daemon-reload
systemctl enable --now stalvi-api.service
sleep 3
systemctl --no-pager --lines 5 status stalvi-api.service || true
curl -fsS http://127.0.0.1:8000/health && echo "  ← API en marcha en 127.0.0.1:8000"
