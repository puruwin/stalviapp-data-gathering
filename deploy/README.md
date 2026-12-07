# Despliegue del scrape diario en la VPS (F6)

Recoge cada madrugada los precios de Alicante (provincia 03) de cada cadena, los
guarda en Postgres envía por Telegram un resumen de cada run (productos, nuevos y cambios de precio por cadena) y avisa si una cadena falla o pierde más de un 10 %
de productos respecto a su último run correcto. Cada cadena corre en su propio
proceso, en serie y con tiempo máximo: el fallo de una no impide las demás.

```
stalvi-scrape.timer (04:30 Europe/Madrid)
  └─ stalvi-scrape.service → scraper/daily.py
        ├─ main.py scrape mercadona --all-zones --province 03   (≤ 2 h)
        ├─ main.py scrape consum    --all-zones --province 03   (≤ 3 h)
        ├─ … hiperber, masymas, aldi, dia (cuando estén en master)
        ├─ embed.py products        (solo productos nuevos)
        ├─ runs/daily/<fecha>/summary.json + <cadena>/{run.log,report.json,data/}
        ├─ alerta Telegram si algo falla · ping a HEALTHCHECK_URL
        └─ borra runs/daily/<fecha> de más de 7 días
```

## Puesta en marcha (una vez)

El scrape corre con un usuario sin privilegios. En una VPS compartida, mejor uno
dedicado (`stalvi`) que no esté en `sudo`; los pasos de sistema se hacen como root.
Abajo, la variante con tu propio usuario con `sudo`; con usuario dedicado: crea
`sudo adduser --disabled-password stalvi`, ejecuta los pasos 2, 3 y 5 como ese usuario
(`sudo -iu stalvi`), el 4 como root (no metas a `stalvi` en el grupo `docker`: equivale a root) y el 6 como `sudo STALVI_USER=stalvi bash deploy/install-scrape-timer.sh`.

```bash
# 1. Docker y Python
sudo apt install -y docker.io docker-compose-v2 python3-venv git
sudo usermod -aG docker "$USER"   # cerrar sesión y volver a entrar

# 2. Código y entorno
git clone https://github.com/puruwin/stalviapp-data-gathering.git ~/stalviapp-data-gathering
cd ~/stalviapp-data-gathering
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 3. Configuración: .env a partir de .env.example
cp .env.example .env
#   POSTGRES_PASSWORD=<aleatoria: openssl rand -hex 24>
#   DATABASE_URL=postgresql://stalvi:<la misma>@127.0.0.1:5432/stalvi
#   TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID (ver abajo)
chmod 600 .env

# 4. Postgres (solo en 127.0.0.1) y esquema
docker compose -f docker-compose.prod.yml --env-file .env up -d
COMPOSE_FILE=docker-compose.prod.yml bash db/migrate.sh

# 5. Probar alertas y un run corto sin persistir
.venv/bin/python scraper/daily.py --test-alert
.venv/bin/python scraper/daily.py --chains consum --dry-run

# 5b. Descargar una vez el modelo de embeddings (~470 MB; desde la VPS va lento)
cd scraper && FASTEMBED_CACHE_PATH=../.cache/fastembed HF_HOME=../.cache/huggingface HF_HUB_DISABLE_XET=1 \
  ../.venv/bin/python -c "from embeddings.model import get_model; get_model()" && cd ..

# 6. Instalar el timer
bash deploy/install-scrape-timer.sh
sudo systemctl start --no-block stalvi-scrape.service   # primer run completo ahora
journalctl -u stalvi-scrape.service -f
```

Postgres publica el puerto solo en `127.0.0.1`. Docker se salta `ufw` con los puertos
publicados, así que no cambies ese binding a `5432:5432`.

## Alertas por Telegram

1. En Telegram, habla con `@BotFather` → `/newbot` → copia el token a `TELEGRAM_BOT_TOKEN`.
2. Escribe cualquier cosa a tu bot y abre
   `https://api.telegram.org/bot<TOKEN>/getUpdates`: el `chat.id` va a `TELEGRAM_CHAT_ID`.
3. `.venv/bin/python scraper/daily.py --test-alert` debe llegarte al móvil.

Sin Telegram configurado, la alerta solo queda en `journalctl -u stalvi-scrape`.

Opcional: crea un check gratuito en healthchecks.io con periodo de 1 día y gracia de
12 h y pon su URL en `HEALTHCHECK_URL`. Así te avisa también si el timer deja de
ejecutarse (VPS caída, servicio roto), que el propio script no puede detectar.

## Operación

```bash
systemctl list-timers stalvi-scrape.timer         # próximo run
journalctl -u stalvi-scrape.service --since today  # log del orquestador
cat runs/daily/$(date +%F)/summary.json             # resultado por cadena
less runs/daily/$(date +%F)/consum/run.log          # log de una cadena
.venv/bin/python scraper/daily.py --chains dia      # repetir solo una cadena
```

Repetir el mismo día reanuda las descargas de Mercadona y Consum desde sus
checkpoints (`runs/daily/<fecha>/<cadena>/data`), con las zonas y precios de la
primera descarga. Para descargar de cero añade `--fresh` (aparta los checkpoints
a `data-prev-<hora>`). Para activar cadenas nuevas,
añádelas a `DAILY_CHAINS` en `.env`; no hace falta reinstalar el timer.

### Emparejado entre cadenas (F7)

Con `DAILY_MATCH=1` en `.env`, tras los embeddings el run lanza
`scraper/match.py emparejar --escribir`: rehace `product_groups` (idéntico y
equivalente) y `products.match_category`. Requiere la migración `0007`. Si hay
`OPENAI_API_KEY`, añade candidatos con `text-embedding-3-small` (caché en
`.cache/openai_vectors.npz`: solo se pagan los productos nuevos; `DAILY_MATCH_OPENAI=0`
lo apaga). Tarda unos 2 min y usa ~1,5 GB. El resumen de Telegram añade los grupos.

El servicio tiene techo de memoria (`MemoryMax=3G`) y baja prioridad de CPU/IO para
no ahogar Postgres. Si se mata por memoria, `journalctl` lo indica y llega la alerta
del siguiente fallo o del healthcheck.

## Backup diario a Google Drive

`stalvi-backup.timer` (06:30 Europe/Madrid, después del scrape) lanza
`scraper/backup.py`: `pg_dump` comprimido, comprobación de que se puede leer,
subida a Drive con rclone, retención de 14 días en Drive y 2 en la VPS, y aviso
por Telegram (si falla siempre; si va bien, con `DAILY_REPORT≠0`).

### Instalación (una vez)

```bash
# 1. Como root: cliente de Postgres y rclone
apt install -y postgresql-client rclone

# 2. Como stalvi: crear el remoto "gdrive" (la VPS no tiene navegador)
sudo -iu stalvi
cd ~/stalviapp-data-gathering && mkdir -p .config
RCLONE_CONFIG=.config/rclone.conf rclone config
#   n (new remote) → name: gdrive → storage: drive
#   client_id / client_secret: vacío (Enter)
#   scope: 3  (drive.file: solo ve los ficheros que crea rclone)
#   service_account_file: vacío → Edit advanced config: n
#   Use web browser to automatically authenticate?: n
#   → te muestra un comando "rclone authorize "drive" "…"".

# 3. En TU ordenador (con navegador), con rclone instalado (https://rclone.org/downloads/):
rclone authorize "drive" "<lo que te mostró la VPS>"
#   Se abre el navegador, entras con tu cuenta de Google y aceptas.
#   La terminal imprime un token: cópialo entero y pégalo en la VPS (config_token>).
#   Configure as Shared Drive: n → y (keep) → q (quit)
chmod 600 .config/rclone.conf

# 4. Probar
RCLONE_CONFIG=.config/rclone.conf rclone mkdir gdrive:stalvi-backups
.venv/bin/python scraper/backup.py                 # primer backup (llega aviso a Telegram)
.venv/bin/python scraper/backup.py --restore-test  # restaura en una BD temporal y la borra
exit

# 5. Como root: activar el timer (reinstala también el del scrape, sin cambios)
cd /home/stalvi/stalviapp-data-gathering && STALVI_USER=stalvi bash deploy/install-scrape-timer.sh
```

Restaurar de verdad (p. ej. en otra máquina):

```bash
rclone copy gdrive:stalvi-backups/stalvi-<fecha>.dump .
# El cliente de Ubuntu 26.04 es Postgres 18 y el servidor 16: hay que quitar los SET
# que 16 no conoce (scraper/backup.py hace lo mismo en --restore-test).
pg_restore --no-owner --clean --if-exists -f - stalvi-<fecha>.dump \
  | grep -v '^SET transaction_timeout' | psql -v ON_ERROR_STOP=1 "$DATABASE_URL"
```

El dump incluye emails y hashes de contraseña de los usuarios: la carpeta de Drive
no debe compartirse.
