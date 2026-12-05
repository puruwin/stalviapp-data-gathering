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

El servicio tiene techo de memoria (`MemoryMax=3G`) y baja prioridad de CPU/IO para
no ahogar Postgres. Si se mata por memoria, `journalctl` lo indica y llega la alerta
del siguiente fallo o del healthcheck.
