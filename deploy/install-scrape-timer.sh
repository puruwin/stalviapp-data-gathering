#!/usr/bin/env bash
# Instala el servicio y el timer de systemd del scrape diario.
# Uso (como el usuario que ejecutará el scrape, con sudo disponible):
#   bash deploy/install-scrape-timer.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="${SUDO_USER:-$(id -un)}"

if [ "$RUN_USER" = "root" ]; then
    echo "Ejecuta este script con tu usuario normal (no root); usará sudo para instalar." >&2
    exit 1
fi
if [ ! -x "$REPO/.venv/bin/python" ]; then
    echo "Falta $REPO/.venv. Crea el entorno: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi
if [ ! -f "$REPO/.env" ]; then
    echo "Falta $REPO/.env (DATABASE_URL, TELEGRAM_*). Ver deploy/README.md." >&2
    exit 1
fi

for unit in stalvi-scrape.service stalvi-scrape.timer; do
    sed -e "s|@USER@|$RUN_USER|g" -e "s|@REPO@|$REPO|g" "$REPO/deploy/systemd/$unit" \
        | sudo tee "/etc/systemd/system/$unit" > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now stalvi-scrape.timer
systemctl list-timers stalvi-scrape.timer --no-pager
echo "Instalado. Lanzar ahora: sudo systemctl start --no-block stalvi-scrape.service"
echo "Ver el progreso:        journalctl -u stalvi-scrape.service -f"
