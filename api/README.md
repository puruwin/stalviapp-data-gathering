# api/ — API FastAPI del MVP (F4)

API fino en Python que la app Expo consume. Reutiliza el backend F0–F3:

- **Búsqueda semántica** (F2): embebe la query con `scraper/embeddings/model.py`
  (fastembed, Python) — por eso hace falta este servicio y el front NO puede
  calcular el embedding en JS.
- **Datos y RLS** (F3): se conecta como `app_user` (`APP_DATABASE_URL`) y fija la
  identidad con `set_config('app.user_id', <uuid>)` para que la RLS aplique.
- **Auth**: JWT propio (login simple contra `profiles`). Ver decisión en
  `docs/roadmap/04-frontend-expo.md`. Al desplegar se sustituye por Supabase Auth.

## Arranque

```bash
docker compose up -d                     # Postgres con datos
source .venv/bin/activate
pip install -r requirements.txt          # deps del scraper (embeddings)
pip install -r api/requirements.txt      # deps del API
uvicorn api.main:app --reload            # desde la raíz del repo → http://127.0.0.1:8000
```

Requiere en `.env`: `DATABASE_URL`, `APP_DATABASE_URL` y `API_JWT_SECRET` (obligatorio,
≥ 32 caracteres: sin él no arranca). Para registrarse hace falta un código de
`API_INVITE_CODES` (separados por comas; vacío = registro cerrado). Ver `.env.example`.

### Endurecimiento (F9)
- **CORS** solo para `API_CORS_ORIGINS`. En la VPS web y API comparten dominio (`/api`).
- **Rate limit** en memoria (`api/ratelimit.py`): login/registro por IP, todo lo
  autenticado por usuario, búsqueda aparte (embebe la query). Un solo worker.
- **Pool** de conexiones por rol (`psycopg_pool`), y la identidad con
  `set_config('app.user_id', …, true)`: local a la transacción, no pasa de una
  petición a otra.
- Despliegue: [deploy/F9-beta.md](../deploy/F9-beta.md). Métrica de la beta:
  `python -m api.beta_report`.
Docs interactivas en `http://127.0.0.1:8000/docs`.

## Endpoints

| Método | Ruta | Auth | Descripción |
|--------|------|------|-------------|
| POST | `/auth/register` | — | Registro (email + password + `invite_code`) → JWT; crea la «Lista de ejemplo» |
| GET | `/public/basket?province=03` | — | F9: cesta de básicos con el más barato por €/kg-l-ud de cada cadena (portada; caché 1 h) |
| POST | `/auth/login` | — | Login → JWT |
| GET | `/auth/me` | ✔ | Perfil del token |
| GET | `/search?q=&k=` | ✔ | Búsqueda semántica de productos |
| GET | `/search/unified?q=&k=&province=` | ✔ | F8: un resultado por producto con una fila por cadena (grupo idéntico y formatos de Mercadona) y sus equivalentes, por €/kg-l-ud |
| POST | `/match-feedback` | ✔ | F8: `{product_id, other_id, verdict}` con `identico`/`equivalente` ("es lo mismo") o `distinto` ("no es equivalente"); se aplica al momento y el job nocturno lo respeta |
| GET | `/lists` | ✔ | Listas del usuario (con nº items y total) |
| POST | `/lists` | ✔ | Crear lista |
| GET | `/lists/{id}` | ✔ | Lista + items (con datos de producto) |
| PATCH | `/lists/{id}` | ✔ | Renombrar lista |
| DELETE | `/lists/{id}` | ✔ | Borrar lista |
| DELETE | `/lists/{id}/items` | ✔ | Vaciar lista (borra todos los items) |
| POST | `/lists/{id}/items` | ✔ | Añadir/actualizar item (upsert por producto) |
| PATCH | `/lists/{id}/items/{iid}` | ✔ | Cambiar cantidad / marcar comprado |
| DELETE | `/lists/{id}/items/{iid}` | ✔ | Quitar item |
| GET | `/lists/{id}/total?province=` | ✔ | Gasto total (RPC `list_total`, con precios de la provincia) |
| GET | `/lists/{id}/plan?province=&chains=` | ✔ | F8: items por súper con subtotales, total regional y la alternativa más barata de cada uno. F9: `saving` es el ahorro por envase y solo si los tamaños son parecidos (≤ 1,5×); si no, `null` y `unit_saving_pct`. Incluye `split_store_count` y `prices_as_of`. Beta: `chains` (p. ej. `mercadona,aldi`) son los súpers del usuario: las sugerencias solo salen de ellos y `store_totals` da la lista entera en cada uno (`total`, `missing` = items sin equivalente, `swaps` para pasarla a ese súper, `estimated` si algún envase se contó por cantidad) |
| POST | `/lists/{id}/items/{iid}/swap` | ✔ | F8: cambia el producto de un item (p. ej. por la sugerencia) |

La auth va por header `Authorization: Bearer <token>`.

## Notas

- Los endpoints de auth (`register`/`login`) usan la conexión **owner** porque
  aún no hay sesión y la RLS de `profiles` bloquearía. El resto usa `app_user`.
- **Búsqueda:** los embeddings de F2 están afectados por un cambio de pooling de
  fastembed (CLS → mean); la relevancia es baja hasta re-embeber el catálogo con
  el modelo/pooling correctos (tarea de F2/F5, ver roadmap).

## Backoffice del catálogo

Consultas autenticadas de solo lectura: `/catalogue/summary`,
`/catalogue/products` (paginación y filtros), `/catalogue/products/{id}` y
`/catalogue/products/{id}/history?days=90`. Consumen productos e histórico
existentes, sin embeddings ni cambios de esquema. Detalle en
[docs/backoffice.md](../docs/backoffice.md).
