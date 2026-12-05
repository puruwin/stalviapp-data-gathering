#!/usr/bin/env bash
# Instala el servicio y el timer de systemd del scrape diario.
# Uso:
#   bash deploy/install-scrape-timer.sh                     # con tu usuario y sudo
#   sudo STALVI_USER=stalvi bash deploy/install-scrape-timer.sh   # usuario dedicado sin sudo
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="${STALVI_USER:-${SUDO_USER:-$(id -un)}}"
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

if [ "$RUN_USER" = "root" ]; then
    echo "El scrape no debe correr como root: define STALVI_USER=<usuario sin privilegios>." >&2
    exit 1
fi
if [ "$(stat -c %U "$REPO")" != "$RUN_USER" ]; then
    echo "$REPO debe pertenecer a $RUN_USER (el servicio escribe en runs/)." >&2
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

for unit in stalvi-scrape.service stalvi-scrape.timer stalvi-backup.service stalvi-backup.timer; do
    sed -e "s|@USER@|$RUN_USER|g" -e "s|@REPO@|$REPO|g" "$REPO/deploy/systemd/$unit" \
        | $SUDO tee "/etc/systemd/system/$unit" > /dev/null
done
$SUDO systemctl daemon-reload
$SUDO systemctl enable --now stalvi-scrape.timer
if [ -f "$REPO/.config/rclone.conf" ]; then
    $SUDO systemctl enable --now stalvi-backup.timer
else
    echo "Backup: falta $REPO/.config/rclone.conf (ver deploy/README.md); el timer de backup queda sin activar."
fi
systemctl list-timers 'stalvi-*' --no-pager
echo "Instalado. Lanzar ahora: sudo systemctl start --no-block stalvi-scrape.service"
echo "Ver el progreso:        journalctl -u stalvi-scrape.service -f"
