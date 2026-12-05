# Hiperber, Masymas, Aldi y Dia

Conectores de la fase F6b. Cada cadena es un proceso independiente de
`scraper/main.py`; un fallo de una no afecta a las demás.

```sh
# Hiperber / Masymas: todas las tiendas publicadas en la provincia (precio por tienda)
.venv/bin/python scraper/main.py scrape hiperber --province 03 --report runs/hiperber.json
.venv/bin/python scraper/main.py scrape masymas  --province 03 --report runs/masymas.json
# Sin --province: una sola tienda (la que sirve el CP 03001), recorrido por categorías.
.venv/bin/python scraper/main.py scrape masymas --test --dry-run

.venv/bin/python scraper/main.py scrape aldi --report runs/aldi.json
.venv/bin/python scraper/main.py scrape dia  --report runs/dia.json
```

| Cadena | Fuente | Ámbito del precio | EAN | Notas |
|---|---|---|---|---|
| Hiperber, Masymas | API Aktios (`/api/rest/V1.0/...`), igual que Consum | por tienda (`X-TOL-ZONE`) | sí | `robots.txt` prohíbe `/api/`; David aceptó una pasada diaria a 1 req/s |
| Aldi | `__NEXT_DATA__` de cada categoría (resultado de Algolia, ≤1000 hits) | nacional Península | no | categorías = hojas `/productos/` del sitemap, sin `marcas`/temporada |
| Dia | API JSON (`menu-data`, `plp-back/reduced`) con `curl_cffi` | nacional (sin CP) | no | Akamai: frágil |

## Reglas comunes

- Una categoría (o tienda) fallida deja el run en `status: failed`, sale con
  código ≠ 0 y **no se persiste** ese recorrido. En `--province`, las tiendas
  completas sí se importan con `regional_catalogue.import_snapshot`.
- Precio comparado: el que paga cualquiera. Las ofertas inmediatas se aplican;
  el precio Club de Dia y los cupones/multicompra no (quedan en `source_metadata`).
- Unidades normalizadas: `kg`, `l`, `ud` (más `lavado`, `docena`, `m`, `dosis`).

## Dia y el antibot

`DiaHttpClient` usa `curl_cffi` (huella TLS de Chrome) y visita la portada para
las cookies de Akamai. Un 403/429 persistente o una respuesta HTML en vez de JSON
se trata como bloqueo: se aborta el recorrido entero, el informe lleva
`blocked: true` y el orquestador diario (`scraper/daily.py`) emite la alerta.
`curl_cffi` se importa solo al usar Dia: si falta, el resto de cadenas funciona.
