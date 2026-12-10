# Despliegue del API y la web en la VPS (F9)

La web (estática, `expo export`) y el API (FastAPI con uvicorn, servicio systemd)
van detrás del **Caddy del sistema**, que ya sirve otros dominios en 80/443. No se
añade un Caddy en Docker porque chocaría con esos puertos. Postgres sigue en
Docker (`docker-compose.prod.yml`), solo en 127.0.0.1.

```
https://stalvi.es ── Caddy (sistema) ──┬─ /api/*  → 127.0.0.1:8000  stalvi-api.service (usuario stalvi)
                                       └─ resto   → /srv/stalvi/web  (expo export)
```

Todo se ejecuta en la VPS. `[root]` significa como root; `[stalvi]`, con
`sudo -iu stalvi`. El repo del servicio está en `/home/stalvi/stalviapp-data-gathering`.
No lo hagas entre las 04:30 y las 05:30 (hora de Madrid), que es cuando corre el scrape.

## 0. Dominio

Con `stalvi.es` comprado, crea en el registrador registros **A** para `stalvi.es` y
`www.stalvi.es` con la IP de la VPS (y AAAA si la VPS tiene IPv6). Comprueba:

```bash
dig +short stalvi.es www.stalvi.es      # debe salir la IP de la VPS
```

Si usas otro dominio, cámbialo en `deploy/caddy/stalvi.caddy` y en `API_CORS_ORIGINS`.

## 1. Código, dependencias y migración `[stalvi]`

```bash
cd ~/stalviapp-data-gathering
git pull
.venv/bin/pip install -r requirements.txt -r api/requirements.txt
set -a; . ./.env; set +a
psql "$DATABASE_URL" -f db/migrations/0009_beta.sql      # db/migrate.sh no vale en la VPS
ss -ltnp | grep -q ':8000 ' && echo "OJO: el puerto 8000 ya está ocupado"
```

## 2. Configuración del API en `.env` `[stalvi]`

Añade al `.env` (no lo subas a git):

```bash
python3 -c 'import secrets; print("API_JWT_SECRET=" + secrets.token_urlsafe(48))' >> .env
cat >> .env <<'ENV'
API_INVITE_CODES=codigo-ana,codigo-luis,codigo-marta
API_CORS_ORIGINS=https://stalvi.es,https://www.stalvi.es
ENV
```

Un código por amigo: así sabes quién se ha registrado, y puedes quitar uno sin
afectar a los demás (se borra de la lista y se reinicia el API).

`APP_DATABASE_URL` ya está. Si su contraseña es todavía la de por defecto
(`app_user`, que está en el repo público), cámbiala:

```bash
grep -q 'app_user:app_user@' .env && echo "Cambia la contraseña de app_user"
# NUEVA=$(openssl rand -hex 24)
# psql "$DATABASE_URL" -c "ALTER ROLE app_user PASSWORD '$NUEVA'"
# sed -i "s|app_user:app_user@|app_user:$NUEVA@|" .env
```

## 3. Servicio del API `[root]`

```bash
cd /home/stalvi/stalviapp-data-gathering
STALVI_USER=stalvi bash deploy/install-api.sh      # termina con {"status":"ok"}
```

Logs: `journalctl -u stalvi-api -f`. El servicio usa el modelo de embeddings ya
descargado en `.cache/fastembed` (sin red) y tiene un techo de 1 GB de RAM.

## 4. Web `[root]` una vez, luego `[stalvi]`

```bash
# [root] carpeta pública, de stalvi y legible por Caddy
mkdir -p /srv/stalvi/web && chown stalvi: /srv/stalvi/web && chmod 755 /srv/stalvi /srv/stalvi/web

# [stalvi] compilar (unos minutos con 1 vCPU) y publicar
cd ~/stalviapp-data-gathering/app
npm ci --no-audit --no-fund
EXPO_PUBLIC_API_URL=/api EXPO_NO_TELEMETRY=1 npx expo export --platform web --output-dir dist
rsync -a --delete dist/ /srv/stalvi/web/
```

## 5. Caddy `[root]`

```bash
cp /home/stalvi/stalviapp-data-gathering/deploy/caddy/stalvi.caddy /etc/caddy/sites/stalvi.caddy
caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy
```

Con el DNS apuntando a la VPS, Caddy pide el certificado en unos segundos. Para
deshacer: `rm /etc/caddy/sites/stalvi.caddy && systemctl reload caddy`. No toca
los demás sitios.

## 6. Comprobar

```bash
curl -s https://stalvi.es/api/health                 # {"status":"ok"}
curl -s https://stalvi.es/api/public/basket | head -c 300
curl -sI https://stalvi.es | head -3                 # 200
```

En el navegador: la portada con la cesta, «Tengo una invitación», registro con un
código y la «Lista de ejemplo» ya creada.

## Actualizar después

```bash
# [stalvi]
cd ~/stalviapp-data-gathering && git pull
# si cambió algo en db/migrations/: psql "$DATABASE_URL" -f db/migrations/<nueva>.sql
cd app && npm ci --no-audit --no-fund \
  && EXPO_PUBLIC_API_URL=/api EXPO_NO_TELEMETRY=1 npx expo export --platform web --output-dir dist \
  && rsync -a --delete dist/ /srv/stalvi/web/
# [root]
systemctl restart stalvi-api
```

## Búsqueda híbrida (0010), una sola vez

```bash
# [stalvi] migración + vectores de búsqueda desde la caché de F7 (casi todo ya está pagado)
set -a; . ./.env; set +a
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/migrations/0010_search_openai.sql
.venv/bin/python scraper/search_vectors.py
# [root]
systemctl restart stalvi-api
```
Después, el scrape diario mantiene los vectores (`DAILY_SEARCH_OPENAI=0` lo apaga).
El API usa `OPENAI_API_KEY` del `.env`; sin clave o si OpenAI falla, busca con las
reglas de texto + MiniLM. Medir: `python -m api.eval.relevancia --province 03 --juicio <tsv>`.

## Tipo de producto para el buscador (0011), una sola vez

```bash
# [stalvi] migración ANTES de desplegar el código que la usa; luego clasificar todo
set -a; . ./.env; set +a
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/migrations/0011_search_category.sql
.venv/bin/python scraper/search_categories.py --escribir   # ~40.000 productos, < 1 USD
# [root]
systemctl restart stalvi-api
```
El scrape diario clasifica lo nuevo (mismo interruptor `DAILY_SEARCH_OPENAI`). Solo lo usa
el buscador; F7 y la cesta siguen con `match_category`. Donde falte, el buscador usa
`match_category`.

## Beta: qué medir

```bash
# [stalvi] quién se registra, si crea lista propia y cuánto tarda, votos de emparejado
.venv/bin/python -m api.beta_report
.venv/bin/python scraper/match.py feedback      # pares "es lo mismo" por semana (criterio: ≥20 en 4 semanas)
```

Las 4 semanas del criterio del feedback cuentan desde el primer día de la beta.
