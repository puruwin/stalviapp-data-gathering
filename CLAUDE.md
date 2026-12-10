# CLAUDE.md — Stalvi

Guía para trabajar en este repositorio.

## Qué es
App para recopilar precios de supermercados y ofrecer al usuario una lista de la
compra con el gasto estimado. **Conectadas: Mercadona, Consum, Hiperber, Masymas, Aldi y Dia.**

## Arquitectura (objetivo)
```
APIs de catálogo → Scraper (Python) → normaliza → upsert → Postgres + pgvector
                                       │                     │
                 embeddings locales ───┘   catalogación en cascada
                 (multilingual-e5)         (keyword → kNN → revisión)
                                                             │
   App Expo (web + iOS + Android) ← Supabase Auth + RLS + RPC ┘
```

### Decisiones fijadas
- **Datos:** Postgres + pgvector como fuente de verdad única. Dev local con `docker-compose`; cloud con **Supabase** (a partir de F3, por su Auth).
- **Scrapers:** Mercadona y Consum. Consum unifica por SKU todas las zonas reales publicadas, conserva la procedencia del precio y verifica las imágenes de galería. Ver `docs/consum.md`. Hiperber y Masymas (plataforma Aktios, como Consum) guardan precio por tienda con `--province`; Aldi lee el JSON embebido de Next.js; Dia usa `curl_cffi` (Akamai) y aborta con `blocked` si le bloquean. Ver `docs/cadenas-alicante.md`.
- **Embeddings:** modelo **local multilingüe** `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (dim 384, vía fastembed/ONNX). Se usan prefijos estilo e5 (`query:` / `passage:`) para evitar el efecto "hub" en consultas cortas; la búsqueda es asimétrica (query vs passage). *(Nota: `intfloat/multilingual-e5-small` no está disponible en fastembed; se usa MiniLM como equivalente 384-dim.)*
- **Frontend:** **Expo** (React Native + RN Web) para una sola base de código web + móvil.

## Estructura
```
scraper/          # Python: scrapers Mercadona/Consum, taxonomía y catalogación (ex scripts/)
  main.py         # CLI: scrape / categories (Mercadona y Consum admiten --all-zones --province)
  daily.py        # Orquestador diario (scrape-alicante): una cadena por proceso, alertas, retención
  consum_catalogue.py # Descubrimiento, descarga reanudable, unión y fotos por zona
  embed.py        # CLI: embeddings / prototipos / classify / eval / search
  db.py           # persistencia a Postgres (psycopg3)
  scrapers/       # BaseScraper + mercadona/ + categories/ + http_client + models + validators
  embeddings/     # modelo (fastembed), pipeline, búsqueda semántica, evaluación
  tests/          # pytest
db/               # Esquema Postgres: init/ (extensiones) + migrations/ (F1+)
docs/roadmap/     # Hoja de ruta por fases (00-reset … 05-calidad)
app/              # (F4) App Expo — aún no creada
supabase/         # (F3) Config Supabase — aún no creada
deploy/           # systemd (servicio + timer del scrape diario) y guía de despliegue en la VPS
docker-compose.yml
docker-compose.prod.yml  # VPS: Postgres solo en 127.0.0.1
requirements.txt
```

## Comandos
```bash
# Base de datos local
docker compose up -d

# Entorno Python
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Esquema de la BD
bash db/migrate.sh                                         # aplica db/migrations/*.sql

# Scraper (desde la raíz del repo)
python scraper/main.py scrape mercadona --test --dry-run   # prueba rápida
python scraper/main.py scrape mercadona                    # completo (persiste en Postgres)
python scraper/main.py categories stats mercadona          # estado de mapeos

# Scrape diario de Alicante (F6), el mismo que lanza el timer de systemd
python scraper/daily.py --dry-run                          # todas las cadenas de DAILY_CHAINS
python scraper/daily.py --chains consum                    # solo una

# Embeddings y catalogación (F2)
python scraper/embed.py all                                # embeddings + prototipos + kNN
python scraper/embed.py search "chocolate negro"           # búsqueda semántica
python scraper/embed.py eval                               # métricas de catalogación
python scraper/search_vectors.py                           # vectores OpenAI de búsqueda (0010), incremental
python scraper/search_categories.py --escribir             # tipo de producto del buscador por LLM (0011), incremental
python -m api.eval.relevancia --province 03 --openai       # banco de relevancia del buscador (P@5)

# Emparejado entre cadenas (F7): idéntico / equivalente
python scraper/match.py categorias                        # cobertura del mapeo de categorías
python scraper/match.py emparejar --salida /tmp/f7         # en seco: muestras para revisar
python scraper/match.py emparejar --escribir --openai candidatos   # guarda product_groups
python scraper/match.py feedback                          # F8: pares de usuarios por semana y cobertura de listas

# Tests
python -m pytest scraper/tests/
```
La persistencia a Postgres (upsert idempotente + histórico de precios) está en
`scraper/db.py`. Requiere `.env` con `DATABASE_URL` y la BD levantada.

## Datos y roles
- **Catálogo público** (`products`, `price_history`, `categories`, `category_prototypes`): sin RLS.
- **Datos de usuario** (`profiles`, `shopping_lists`, `shopping_list_items`): con **RLS**.
- Dos roles: `stalvi` (owner/superusuario, `DATABASE_URL`) para el scraper —salta la RLS—,
  y `app_user` (`APP_DATABASE_URL`) para la app —la RLS sí aplica—. La identidad de sesión
  es `current_app_user()` (local: `SET app.user_id`; Supabase: `auth.uid()`). Ver `supabase/README.md`.

## Convenciones
- Código y comentarios en **español** (coherente con el existente).
- Cada nuevo scraper hereda de `scrapers/base.py:BaseScraper`.
- La hoja de ruta manda: antes de una tarea grande, mira el archivo de `docs/roadmap/`
  correspondiente. Hechos: F0 (reset), F1 (scraper→Postgres), F2 (embeddings +
  catalogación), F3 (usuarios + listas + RLS), F6 (scrape diario en la VPS), F7 (emparejado
  entre cadenas: `scraper/matching/`; idéntico = misma marca, producto y variante en cualquier
  tamaño; equivalente = marca blanca/sin marca del mismo tipo y variante). En curso: F9 (API
  endurecido, CI, portada pública, beta por invitación; despliegue con el Caddy del sistema:
  `deploy/F9-beta.md`).
