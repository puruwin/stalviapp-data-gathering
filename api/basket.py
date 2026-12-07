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
from typing import Dict, List, Optional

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
    category: str
    include: str          # regex sobre el nombre en minúsculas y sin tildes
    exclude: str
    base: str             # kg, l, ud
    amount: float         # cantidad de referencia en la base
    amount_label: str


BASKET: List[Basic] = [
    Basic("leche", "Leche entera", "lacteos.leche", r"\bentera\b",
          r"sin lactosa|cabra|oveja|polvo|calcio|batido|chocolate|cacao|fresca|evaporada|condensada|ecologic|bio\b",
          "l", 1, "1 l"),
    Basic("huevos", "Huevos", "lacteos.huevos", r"huevo",
          r"codorniz|liquid|clara|cocid|chocolate|pasta|camper|ecologic|gallinas libres|suelo", "ud", 12, "12 ud"),
    Basic("aceite", "Aceite de oliva virgen extra", "aceites.aceites", r"virgen extra",
          r"spray|arbequina|picual|hojiblanca|ecologic|aromatiz|trufa|ajo|guindilla", "l", 1, "1 l"),
    Basic("arroz", "Arroz redondo", "despensa.arroz", r"\bredondo\b",
          r"vasito|microondas|cocido|integral|bomba|vaporizado|ecologic", "kg", 1, "1 kg"),
    Basic("macarrones", "Macarrones", "despensa.pasta_seca", r"macarron",
          r"integral|sin gluten|lenteja|garbanzo|espelta|fresc|ecologic", "kg", 0.5, "500 g"),
    Basic("tomate", "Tomate triturado", "aceites.tomate", r"triturado",
          r"frito|ecologic|albahaca|cebolla", "kg", 0.8, "800 g"),
    Basic("pan_molde", "Pan de molde blanco", "panaderia.pan_molde", r"molde|sandwich",
          r"integral|sin gluten|sin corteza|centeno|semillas|cereales|avena|brioche|espelta|proteina|hamburguesa|perrito", "kg", 0.5, "500 g"),
    Basic("platanos", "Plátanos", "frutas.platanos", r"platano|banana",
          r"chips|deshidrat|frito|macho|ecologic", "kg", 1, "1 kg"),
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
        if not value or offer.price is None:
            continue
        current = best.get(offer.supermarket)
        if current is None or value < current.unit_prices[basic.base]:
            best[offer.supermarket] = offer
    return best


def compute(cur, province: str = DEFAULT_PROVINCE) -> dict:
    """La cesta por cadena con totales. Lee solo el catálogo público."""
    source, params, _ = _source(province)
    cur.execute(f"""SELECT p.id, p.name, p.supermarket, p.price, p.price_per_unit, p.unit,
            p.brand, p.image_url, p.last_seen, m.match_category
        FROM {source} JOIN products m ON m.id = p.id
        WHERE m.match_category = ANY(%s) AND p.price IS NOT NULL
          AND p.last_seen > now() - make_interval(days => %s)""",
                [*params, [b.category for b in BASKET], FRESH_DAYS])
    by_category: Dict[str, List[dict]] = {}
    seen: Dict[str, object] = {}
    for r in cur.fetchall():
        by_category.setdefault(r["match_category"], []).append(r)
        if r["supermarket"] not in seen or r["last_seen"] > seen[r["supermarket"]]:
            seen[r["supermarket"]] = r["last_seen"]

    items, totals = [], {c: {"supermarket": c, "total": 0.0, "missing": []} for c in CHAINS}
    split_total = 0.0
    for basic in BASKET:
        best = _cheapest(by_category.get(basic.category, []), basic)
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
