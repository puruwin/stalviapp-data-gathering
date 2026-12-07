"""
F9: cesta de ejemplo con precios reales, para la portada y la lista de ejemplo.

Una cesta fija de básicos. Para cada básico y cadena se toma el producto más
barato por €/kg-l-ud de su categoría F7 (``match_category``) cuyo nombre
encaja con el patrón; el coste es ese precio por la cantidad de referencia
(1 l de leche, 12 huevos...). Así se compara lo mismo en todas las cadenas,
normalmente su marca blanca, sin depender de que el emparejado F7 acierte.

Solo cuentan productos vistos en los últimos días: un precio viejo no sirve.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .catalogue import _source
from .compare import _BASE_LABEL, Offer

# Productos que no se han visto en este tiempo no entran (el scrape es diario).
FRESH_DAYS = 3
CACHE_SECONDS = 3600
# Cadenas que se muestran en la portada, en este orden si empatan.
CHAINS = ["mercadona", "consum", "hiperber", "masymas", "aldi", "dia"]
DEFAULT_PROVINCE = "03"


@dataclass(frozen=True)
class Basic:
    key: str
    label: str
    # Categorías F7 donde buscar. None = todo el catálogo por nombre (``like``),
    # para básicos que alguna cadena clasifica en otro sitio (la pasta de Mercadona,
    # el tomate de Dia e Hiperber).
    categories: Optional[Tuple[str, ...]]
    include: str          # regex sobre el nombre en minúsculas y sin tildes
    exclude: str
    base: str             # kg, l, ud
    amount: float         # cantidad de referencia en la base
    amount_label: str
    like: Tuple[str, ...] = ()  # filtro SQL previo (LIKE) cuando no hay categorías
    # Envase máximo en la base: un saco de 25 kg de azúcar es más barato por kilo,
    # pero no es lo que compra una casa.
    max_pack: float = 6


BASKET: List[Basic] = [
    Basic("leche", "Leche entera", ("lacteos.leche",), r"\bentera\b",
          r"sin lactosa|cabra|oveja|polvo|calcio|batido|chocolate|cacao|fresca|evaporada|condensada|ecologic|\bbio\b",
          "l", 1, "1 l"),
    Basic("huevos", "Huevos", ("lacteos.huevos",), r"huevo",
          r"codorniz|liquid|clara|cocid|chocolate|pasta|camper|ecologic|\bxl\b", "ud", 12, "12 ud", max_pack=30),
    Basic("aceite", "Aceite de oliva virgen extra", ("aceites.aceites",), r"virgen extra",
          r"spray|arbequina|picual|hojiblanca|cornicabra|ecologic|aromatiz|trufa|\bajo\b|guindilla|excelentum|premium|seleccion|gran ",
          "l", 1, "1 l"),
    Basic("arroz", "Arroz redondo", ("despensa.arroz",), r"\bredondo\b",
          r"vasito|tarrina|microondas|cocido|integral|bomba|vaporizado|ecologic", "kg", 1, "1 kg"),
    Basic("macarrones", "Macarrones", None, r"^(pasta )?macarr",
          r"integral|sin gluten|lenteja|garbanzo|guisante|espelta|fresc|ecologic|gratinad|queso|carne|bolo[gn]esa|tomate|"
          r"atun|chorizo|plato|preparad|congelad|cocinad|con |mini|infantil|proteina",
          "kg", 0.5, "500 g", like=("%macarr%",)),
    Basic("tomate", "Tomate triturado", None, r"^tomate triturado",
          r"frito|ecologic|albahaca|cebolla|ajo|especias|salsa|pizza|gazpacho|picante|organic|bio\b",
          "kg", 0.8, "800 g", like=("%tomate%triturad%",)),
    Basic("pan_molde", "Pan de molde blanco", ("panaderia.pan_molde",), r"molde|sandwich",
          r"integral|sin gluten|sin corteza|centeno|semillas|cereales|avena|brioche|espelta|proteina|hamburguesa|perrito|"
          r"sin azucar|rebanada gruesa|xxl|multicereal|trigo sarraceno|leche|mantequilla",
          "kg", 0.5, "500 g"),
    # Por nombre: Mercadona y Aldi no tienen el azúcar en dulces.azucar.
    Basic("azucar", "Azúcar blanco", None, r"^azucar\b",
          r"moreno|morena|panela|cana|glas|glace|stick|stevia|edulcorante|sobre|terron|caramel|vainill|ecologic|integral|"
          r"sin azucar|liquid|perlado|dulce|mascabado|coco|abedul|gelificante|invertido",
          "kg", 1, "1 kg", like=("azucar%", "azúcar%")),
]


def _plain(text: str) -> str:
    text = (text or "").lower()
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"), ("ü", "u")):
        text = text.replace(a, b)
    return text


def _cheapest(rows: List[dict], basic: Basic) -> Dict[str, Offer]:
    """El más barato por €/base de cada cadena para este básico."""
    inc, exc = re.compile(basic.include), re.compile(basic.exclude)
    best: Dict[str, Offer] = {}
    for r in rows:
        name = _plain(r["name"])
        if not inc.search(name) or exc.search(name):
            continue
        offer = Offer.from_row(r)
        value = offer.unit_prices.get(basic.base)
        if not value or offer.price is None or offer.price / value > basic.max_pack * 1.001:
            continue
        current = best.get(offer.supermarket)
        if current is None or value < current.unit_prices[basic.base]:
            best[offer.supermarket] = offer
    return best


def compute(cur, province: str = DEFAULT_PROVINCE) -> dict:
    """La cesta por cadena con totales. Lee solo el catálogo público."""
    source, params, _ = _source(province)
    categories = sorted({c for b in BASKET if b.categories for c in b.categories})
    likes = [pattern for b in BASKET if b.categories is None for pattern in b.like]
    cur.execute(f"""SELECT p.id, p.name, p.supermarket, p.price, p.price_per_unit, p.unit,
            p.brand, p.image_url, p.last_seen, m.match_category
        FROM {source} JOIN products m ON m.id = p.id
        WHERE (m.match_category = ANY(%s) OR lower(p.name) LIKE ANY(%s)) AND p.price IS NOT NULL
          AND p.last_seen > now() - make_interval(days => %s)""",
                [*params, categories, likes, FRESH_DAYS])
    rows = cur.fetchall()
    seen: Dict[str, object] = {}
    for r in rows:
        if r["supermarket"] not in seen or r["last_seen"] > seen[r["supermarket"]]:
            seen[r["supermarket"]] = r["last_seen"]

    items, totals = [], {c: {"supermarket": c, "total": 0.0, "missing": []} for c in CHAINS}
    split_total = 0.0
    for basic in BASKET:
        pool = rows if basic.categories is None else [r for r in rows if r["match_category"] in basic.categories]
        best = _cheapest(pool, basic)
        offers = {}
        for chain in CHAINS:
            offer = best.get(chain)
            if offer is None:
                totals[chain]["missing"].append(basic.label)
                continue
            cost = round(offer.unit_prices[basic.base] * basic.amount, 2)
            offers[chain] = offer.as_dict(cost=cost)
            totals[chain]["total"] = round(totals[chain]["total"] + cost, 2)
        cheapest = min(offers.values(), key=lambda o: o["cost"]) if offers else None
        if cheapest:
            split_total = round(split_total + cheapest["cost"], 2)
        items.append({"key": basic.key, "label": basic.label, "amount_label": basic.amount_label,
                      "unit_price_label": _BASE_LABEL[basic.base], "offers": offers,
                      "cheapest": cheapest["supermarket"] if cheapest else None})

    # Solo se comparan cadenas que tienen la cesta entera: un total con huecos engaña.
    complete = sorted((t for t in totals.values() if not t["missing"]), key=lambda t: t["total"])
    incomplete = [t for t in totals.values() if t["missing"]]
    covered = all(it["cheapest"] for it in items)
    return {
        "province": province or None,
        "items": items,
        "totals": complete + incomplete,
        "split_total": split_total if covered else None,
        "prices_as_of": {k: v.isoformat() for k, v in seen.items()},
        "oldest_prices": min(seen.values()).isoformat() if seen else None,
    }


# --- Caché de la portada (un proceso, se recalcula cada hora) -------------------
_cache: Dict[str, tuple] = {}
_lock = threading.Lock()


def cached(cur_factory, province: str = DEFAULT_PROVINCE) -> dict:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(province)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    with cur_factory() as cur:
        data = compute(cur, province)
    with _lock:
        _cache[province] = (now, data)
    return data


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def example_products(cur, province: str = DEFAULT_PROVINCE, prefer: str = "mercadona") -> List[str]:
    """Productos de la lista de ejemplo: un básico por línea, de Mercadona (la
    cadena que más gente usa) si lo tiene; si no, de la primera cadena que lo
    tenga. El plan de la lista enseña entonces dónde sale más barato."""
    data = compute(cur, province)
    ids: List[str] = []
    for item in data["items"]:
        offers = item["offers"]
        pick: Optional[dict] = offers.get(prefer) or next(
            (offers[c] for c in CHAINS if c in offers), None)
        if pick:
            ids.append(pick["id"])
    return ids
