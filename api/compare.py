"""Comparación entre cadenas (F8): buscador unificado y lista repartida por súper.

Se apoya en los grupos del emparejado nocturno (F7, ``product_groups``) y en el
feedback de los usuarios (``match_feedback``), que se aplica al momento: un
"no es equivalente" quita el par de las sugerencias y un "es lo mismo" lo añade,
sin esperar a que el job lo recoja por la noche.

Todas las funciones reciben un cursor de ``app_conn`` (rol app_user, RLS activa).
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

_SCRAPER_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scraper")
if _SCRAPER_DIR not in sys.path:
    sys.path.insert(0, _SCRAPER_DIR)

from matching.attributes import format_from_name, plain, reference_unit, resolve_format  # noqa: E402

from .catalogue import _source  # noqa: E402

IDENTICO, EQUIVALENTE = "identico", "equivalente"
# Una sugerencia tiene que ahorrar al menos esto por unidad de medida (ruido de céntimos).
MIN_SAVING_RATIO = 0.02
MAX_EQUIVALENTS = 6

_BASE_LABEL = {"kg": "€/kg", "l": "€/l", "ud": "€/ud", "lavado": "€/lavado"}


# --- Precio por unidad normalizado --------------------------------------------

def unit_prices(name: str, price, price_per_unit, unit) -> Dict[str, float]:
    """€ por unidad base (kg, l, ud, lavado) con las lecturas disponibles.

    Primero el €/ud que publica la cadena, normalizado ("100 Gr" → €/kg, "1 U"
    → €/ud). Después precio ÷ formato del nombre, que cubre a Hiperber (sin
    unidad) y deja comparar cuando la cadena usa otra base (leche en "kg").
    """
    out: Dict[str, float] = {}
    reference = reference_unit(unit)
    if reference and price_per_unit and float(price_per_unit) > 0:
        base, factor = reference
        out[base] = round(float(price_per_unit) / factor, 4)
    fmt = format_from_name(name or "")
    if fmt and price and fmt.total > 0 and fmt.base not in out:
        out[fmt.base] = round(float(price) / fmt.total, 4)
    return out


def size_label(name: str, price, price_per_unit, unit) -> Optional[str]:
    """Formato legible ("500 g", "1,5 l", "6 ud") para elegir entre formatos."""
    fmt, _ = resolve_format(name or "", price, price_per_unit, unit)
    if not fmt or not fmt.total:
        return None
    total, base = fmt.total, fmt.base
    if base == "kg" and total < 1:
        total, base = total * 1000, "g"
    elif base == "l" and total < 1:
        total, base = total * 1000, "ml"
    elif base == "lavado":
        base = "lavados"
    text = f"{total:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{text} {base}"


@dataclass
class Offer:
    id: str
    name: str
    supermarket: str
    price: Optional[float]
    price_per_unit: Optional[float]
    unit: Optional[str]
    brand: Optional[str]
    image_url: Optional[str]
    unit_prices: Dict[str, float] = field(default_factory=dict)
    size: Optional[str] = None

    @classmethod
    def from_row(cls, r: dict) -> "Offer":
        price = float(r["price"]) if r.get("price") is not None else None
        ppu = float(r["price_per_unit"]) if r.get("price_per_unit") is not None else None
        return cls(r["id"], r["name"], r["supermarket"], price, ppu, r.get("unit"), r.get("brand"),
                   r.get("image_url"), unit_prices(r["name"], price, ppu, r.get("unit")),
                   size_label(r["name"], price, ppu, r.get("unit")))

    @property
    def main(self) -> Tuple[Optional[str], Optional[float]]:
        """Base y €/base que se muestran: el de la cadena si lo hay."""
        if not self.unit_prices:
            return None, None
        base = next(iter(self.unit_prices))
        return base, self.unit_prices[base]

    def as_dict(self, **extra) -> dict:
        base, value = self.main
        return {"id": self.id, "name": self.name, "supermarket": self.supermarket,
                "price": self.price, "price_per_unit": self.price_per_unit, "unit": self.unit,
                "brand": self.brand, "image_url": self.image_url, "size": self.size,
                "unit_price": value, "unit_price_label": _BASE_LABEL.get(base) if base else None,
                **extra}


def compare(a: Offer, b: Offer) -> Optional[Tuple[str, float, float]]:
    """(base, €/base de a, €/base de b) en una base común, o None."""
    for base, value in a.unit_prices.items():
        if base in b.unit_prices:
            return base, value, b.unit_prices[base]
    return None


# --- Relaciones: grupos del job + feedback de usuarios ------------------------

@dataclass
class Relations:
    identico: Dict[str, Set[str]] = field(default_factory=dict)
    equivalente: Dict[str, Set[str]] = field(default_factory=dict)
    confirmed: Set[frozenset] = field(default_factory=set)
    vetoed: Set[frozenset] = field(default_factory=set)

    def of(self, pid: str, tier: str) -> Set[str]:
        return (self.identico if tier == IDENTICO else self.equivalente).get(pid, set())


def load_relations(cur, ids: Iterable[str]) -> Relations:
    ids = sorted(set(ids))
    rel = Relations()
    if not ids:
        return rel
    cur.execute("""SELECT m.product_id AS src, o.product_id AS other, m.tier
        FROM product_group_members m
        JOIN product_group_members o ON o.group_id = m.group_id AND o.product_id <> m.product_id
        WHERE m.product_id = ANY(%s)""", (ids,))
    for r in cur.fetchall():
        bucket = rel.identico if r["tier"] == IDENTICO else rel.equivalente
        bucket.setdefault(r["src"], set()).add(r["other"])
    cur.execute("""SELECT product_a, product_b, verdict FROM match_feedback
        WHERE product_a = ANY(%s) OR product_b = ANY(%s)""", (ids, ids))
    wanted = set(ids)
    for r in cur.fetchall():
        a, b, verdict = r["product_a"], r["product_b"], r["verdict"]
        pair = frozenset((a, b))
        if verdict == "distinto":
            rel.vetoed.add(pair)
            for x, y in ((a, b), (b, a)):
                rel.identico.get(x, set()).discard(y)
                rel.equivalente.get(x, set()).discard(y)
            continue
        rel.confirmed.add(pair)
        for x, y in ((a, b), (b, a)):
            if x in wanted:
                rel.equivalente.setdefault(x, set()).add(y)
                if verdict == IDENTICO:
                    rel.identico.setdefault(x, set()).add(y)
    # El grupo equivalente incluye a los idénticos; aquí "equivalente" es solo lo que añade.
    for pid, same in rel.identico.items():
        if pid in rel.equivalente:
            rel.equivalente[pid] -= same
    return rel


def load_offers(cur, ids: Iterable[str], province: str = "") -> Dict[str, Offer]:
    """Ofertas de los productos, con el precio de la provincia si se pide.

    Con provincia solo salen los productos disponibles en ella (como /search).
    """
    ids = sorted(set(ids))
    if not ids:
        return {}
    source, params, _ = _source(province)
    cur.execute(f"""SELECT p.id, p.name, p.supermarket, p.price, p.price_per_unit, p.unit,
        p.brand, p.image_url FROM {source} WHERE p.id = ANY(%s)""", [*params, ids])
    return {r["id"]: Offer.from_row(r) for r in cur.fetchall()}


def _name_key(offer: Offer) -> Tuple[str, str]:
    """Mercadona repite el nombre en cada formato: mismo nombre y cadena = mismo producto."""
    text = re.sub(r"\s+", " ", plain(offer.name)).strip()
    return offer.supermarket, text


def _offer_key(reference: Offer):
    """Orden por €/base comparable con ``reference``; lo no comparable, al final por precio."""
    def key(o: Offer):
        common = compare(reference, o)
        return (common is None, common[2] if common else 0.0, o.price if o.price is not None else 1e9, o.id)
    return key


def _sort_offers(offers: List[Offer], reference: Offer) -> List[Offer]:
    return sorted(offers, key=_offer_key(reference))


# --- Buscador unificado --------------------------------------------------------

def unified_search(cur, hits: List[dict], province: str = "", k: int = 20) -> List[dict]:
    """Agrupa los resultados de /search por producto, con una fila por cadena.

    ``hits``: salida de search_products, en orden de relevancia. Cada resultado
    lleva las cadenas que venden el mismo producto (grupo idéntico + mismo
    nombre en la misma cadena = formatos de Mercadona), ordenadas por €/kg-l-ud,
    y aparte los equivalentes más baratos (uno por cadena).

    Los resultados igual de relevantes salen del más barato al más caro por
    €/kg-l-ud (ver ``rank_results``); la relevancia manda sobre el precio.
    """
    hit_ids = [h["id"] for h in hits]
    relevance = {h["id"]: (int(h.get("text_rank", 1 if h.get("text_match", True) else 0)),
                           float(h.get("score", h.get("similarity")) or 0.0)) for h in hits}
    rel = load_relations(cur, hit_ids)
    wanted = set(hit_ids)
    for pid in hit_ids:
        wanted |= rel.of(pid, IDENTICO) | rel.of(pid, EQUIVALENTE)
    offers = load_offers(cur, wanted, province)
    by_name: Dict[Tuple[str, str], List[str]] = {}
    for pid in hit_ids:
        if pid in offers:
            by_name.setdefault(_name_key(offers[pid]), []).append(pid)

    results, used = [], set()
    for pid in hit_ids:
        if pid in used or pid not in offers:
            continue
        hit = offers[pid]
        members = {pid} | set(by_name.get(_name_key(hit), []))
        for m in list(members):
            members |= rel.of(m, IDENTICO)
        members = {m for m in members if m in offers
                   and not any(frozenset((m, x)) in rel.vetoed for x in members if x != m)}
        members.add(pid)
        used |= members
        chains: Dict[str, List[Offer]] = {}
        for m in members:
            chains.setdefault(offers[m].supermarket, []).append(offers[m])
        ranked = sorted((_sort_offers(chain_offers, hit) for chain_offers in chains.values()),
                        key=lambda ordered: _offer_key(hit)(ordered[0]))
        chain_rows = [{"supermarket": ordered[0].supermarket,
                       "offers": [o.as_dict(tier="busqueda" if o.id == pid else IDENTICO) for o in ordered]}
                      for ordered in ranked]
        equivalents: Dict[str, Offer] = {}
        for m in members:
            for e in rel.of(m, EQUIVALENTE):
                if e in offers and e not in members and frozenset((pid, e)) not in rel.vetoed:
                    o = offers[e]
                    best = equivalents.get(o.supermarket)
                    if best is None or _offer_key(hit)(o) < _offer_key(hit)(best):
                        equivalents[o.supermarket] = o
        equiv_rows = [o.as_dict(tier=EQUIVALENTE) for o in _sort_offers(list(equivalents.values()), hit)]
        results.append({"id": pid, "name": hit.name, "brand": hit.brand, "image_url": hit.image_url,
                        "chains": chain_rows, "equivalents": equiv_rows[:MAX_EQUIVALENTS],
                        "_relevance": relevance.get(pid, (1, 1.0))})
    return rank_results(results)[:k]


# Dos resultados con todas las palabras buscadas son igual de relevantes si su
# parecido semántico no se separa más que esto del primero de su bloque.
RELEVANCE_BAND = 0.05


def _best_unit_price(result: dict) -> Tuple[Optional[str], float]:
    """(etiqueta, €/base) de la cadena más barata del resultado; sin precio, infinito."""
    for chain in result["chains"]:
        offer = chain["offers"][0]
        if offer.get("unit_price") is not None:
            return offer["unit_price_label"], offer["unit_price"]
    return None, float("inf")


def rank_results(results: List[dict]) -> List[dict]:
    """Bloques de relevancia y, dentro de cada bloque, del más barato al más caro.

    Un bloque empieza en el resultado más relevante que queda y recoge los
    siguientes con el mismo ``text_rank`` de search_products (3 categoría buscada
    y empieza por lo buscado, 2 categoría buscada, 1 solo texto, 0 nada) y un parecido a menos de ``RELEVANCE_BAND``. Así un
    producto barato pero que no es lo buscado nunca adelanta a uno que sí lo es.
    Dentro del bloque se compara en la base del resultado más relevante que tenga
    precio (€/l, €/kg…); lo que va en otra base o sin precio queda detrás, en su
    orden de relevancia.

    Cada resultado lleva ``relevance_tier`` (0, 1, …) y ``tier_unit`` (la base del
    bloque) para que la app reordene igual con «mis súpers» y para que «lo más
    barato» no compare pan (€/kg) con leche (€/l).
    """
    ordered = sorted(enumerate(results), key=lambda e: (-e[1]["_relevance"][0], -e[1]["_relevance"][1], e[0]))
    out: List[dict] = []
    tier, i = 0, 0
    while i < len(ordered):
        lead_text, lead_sim = ordered[i][1]["_relevance"]
        j = i
        while (j < len(ordered) and ordered[j][1]["_relevance"][0] == lead_text
               and ordered[j][1]["_relevance"][1] >= lead_sim - RELEVANCE_BAND):
            j += 1
        block = ordered[i:j]
        # La base la marca el más relevante con precio, no la mayoría: buscando
        # «leche de cabra», tres quesos (€/kg) no deben pasar por delante de la leche (€/l).
        common = next((label for label, _ in (_best_unit_price(r) for _, r in block) if label), None)

        def key(entry, common=common):
            label, value = _best_unit_price(entry[1])
            return (label != common, value if label == common else 0.0, entry[0])

        for _, r in sorted(block, key=key):
            r.pop("_relevance")
            r["relevance_tier"] = tier
            r["tier_unit"] = common
            out.append(r)
        tier, i = tier + 1, j
    return out


# --- Lista repartida por súper -------------------------------------------------

# Dos envases se comparan en euros si uno no lleva más de 1,5 veces producto que el otro.
COMPARABLE_SIZE_RATIO = 1.5


def _suggestion(current: Offer, quantity: float, candidates: List[Tuple[Offer, str]],
                rel: Relations) -> Optional[dict]:
    """La alternativa más barata por €/kg-l-ud, si ahorra algo de verdad.

    El ahorro en euros es lo que cambia el ticket: los mismos envases en la otra
    cadena, y solo si los envases son de tamaño parecido. Si no lo son (1 l
    frente a un pack de 6 l), ``saving`` es None y se da solo la diferencia por
    unidad (``unit_saving_pct``): decir "ahorras X €" sería falso.
    """
    with_euros, per_unit = [], []
    for offer, tier in candidates:
        if offer.id == current.id or frozenset((current.id, offer.id)) in rel.vetoed:
            continue
        common = compare(current, offer)
        if not common or current.price is None or offer.price is None:
            continue
        base, mine, theirs = common
        if mine <= 0 or theirs <= 0 or theirs >= mine * (1 - MIN_SAVING_RATIO):
            continue
        size_ratio = (offer.price / theirs) / (current.price / mine)
        saving = round(quantity * (current.price - offer.price), 2)
        comparable = 1 / COMPARABLE_SIZE_RATIO <= size_ratio <= COMPARABLE_SIZE_RATIO
        entry = offer.as_dict(
            tier=tier, compared_on=_BASE_LABEL.get(base),
            saving=saving if comparable and saving > 0 else None,
            unit_saving_pct=round(100 * (1 - theirs / mine)),
            confirmed=frozenset((current.id, offer.id)) in rel.confirmed)
        (with_euros if entry["saving"] is not None else per_unit).append((theirs, entry))
    # Primero lo que ahorra euros de verdad; si nada, lo más barato por unidad.
    if with_euros:
        return max(with_euros, key=lambda e: (e[1]["saving"], -e[0]))[1]
    if per_unit:
        return min(per_unit, key=lambda e: e[0])[1]
    return None


def _store_cost(current: Offer, quantity: float, market: str, candidates: List[Tuple[Offer, str]],
                rel: Relations) -> Optional[Tuple[float, str, bool]]:
    """Lo que costaría este artículo en ``market``: (coste, producto, estimado) o None.

    Se toma el idéntico de esa cadena si lo hay; si no, el equivalente más barato
    por €/kg-l-ud. Con envases de tamaño parecido se cuenta su precio tal cual;
    si no, la misma cantidad de producto a su €/base (``estimado``), para no
    comparar 1 l con un pack de 6.
    """
    for tier in (IDENTICO, EQUIVALENTE):
        best = None
        for offer, t in candidates:
            if t != tier or offer.supermarket != market or offer.price is None or current.price is None:
                continue
            if frozenset((current.id, offer.id)) in rel.vetoed:
                continue
            common = compare(current, offer)
            if not common or common[1] <= 0 or common[2] <= 0:
                continue
            _, mine, theirs = common
            size_ratio = (offer.price / theirs) / (current.price / mine)
            if 1 / COMPARABLE_SIZE_RATIO <= size_ratio <= COMPARABLE_SIZE_RATIO:
                cost, estimated = quantity * offer.price, False
            else:
                cost, estimated = quantity * (current.price / mine) * theirs, True
            if best is None or cost < best[0]:
                best = (round(cost, 2), offer.id, estimated)
        if best:
            return best
    return None


def list_plan(cur, list_id: str, province: str = "", chains: Optional[List[str]] = None) -> dict:
    """Artículos de la lista agrupados por súper, con subtotales y sugerencias.

    ``chains`` son los súpers a los que va el usuario: las sugerencias solo
    proponen productos de ellos, y ``store_totals`` dice cuánto costaría la
    lista entera en cada uno (comprar en un solo sitio, sin desplazarse).
    Sin ``chains`` se consideran todas las cadenas con algún producto en juego.
    """
    cur.execute("""SELECT i.id, i.product_id, i.quantity, i.checked FROM shopping_list_items i
        WHERE i.list_id = %s ORDER BY i.added_at, i.id""", (list_id,))
    items = cur.fetchall()
    ids = [i["product_id"] for i in items]
    current = load_offers(cur, ids, province)
    missing = [pid for pid in ids if pid not in current]
    fallback = load_offers(cur, missing, "") if missing else {}
    rel = load_relations(cur, ids)
    alt_ids = set()
    for pid in ids:
        alt_ids |= rel.of(pid, IDENTICO) | rel.of(pid, EQUIVALENTE)
    alternatives = load_offers(cur, alt_ids, province)

    wanted = set(chains or [])
    stores: Dict[str, dict] = {}
    priced: List[Tuple[dict, Offer, float, List[Tuple[Offer, str]]]] = []
    total = saving = 0.0
    split: Set[str] = set()  # súpers donde se compra si se aceptan las sugerencias con ahorro
    for it in items:
        pid, qty = it["product_id"], float(it["quantity"])
        offer = current.get(pid) or fallback.get(pid)
        if offer is None:
            continue
        candidates = [(alternatives[x], IDENTICO) for x in sorted(rel.of(pid, IDENTICO)) if x in alternatives]
        candidates += [(alternatives[x], EQUIVALENTE) for x in sorted(rel.of(pid, EQUIVALENTE)) if x in alternatives]
        priced.append((it, offer, qty, candidates))
        mine = [c for c in candidates if c[0].supermarket in wanted] if wanted else candidates
        suggestion = _suggestion(offer, qty, mine, rel)
        line = round(qty * offer.price, 2) if offer.price is not None else None
        row = offer.as_dict(item_id=str(it["id"]), product_id=pid, quantity=qty, checked=it["checked"],
                            line_total=line, available=pid in current or not province,
                            suggestion=suggestion)
        store = stores.setdefault(offer.supermarket, {"supermarket": offer.supermarket, "subtotal": 0.0,
                                                      "items": []})
        store["items"].append(row)
        if line is not None:
            store["subtotal"] = round(store["subtotal"] + line, 2)
            total += line
        if suggestion and suggestion["saving"]:
            saving += suggestion["saving"]
            split.add(suggestion["supermarket"])
        else:
            split.add(offer.supermarket)
    ordered = sorted(stores.values(), key=lambda s: (-len(s["items"]), s["supermarket"]))

    # La lista entera en cada súper.
    markets = wanted or ({o.supermarket for _, o, _, _ in priced}
                         | {c[0].supermarket for *_, cands in priced for c in cands})
    store_totals = []
    for market in sorted(markets):
        cost, missing, swaps, estimated = 0.0, [], [], False
        for it, offer, qty, cands in priced:
            if offer.price is None:
                continue
            if offer.supermarket == market:
                cost += qty * offer.price
                continue
            found = _store_cost(offer, qty, market, cands, rel)
            if found is None:
                missing.append(str(it["id"]))
                continue
            cost += found[0]
            estimated |= found[2]
            swaps.append({"item_id": str(it["id"]), "product_id": found[1]})
        store_totals.append({"supermarket": market, "total": round(cost, 2), "missing": missing,
                             "swaps": swaps, "estimated": estimated})
    store_totals.sort(key=lambda s: (len(s["missing"]), s["total"], s["supermarket"]))

    return {"province": province or None, "total": round(total, 2), "potential_saving": round(saving, 2),
            "store_totals": store_totals,
            "split_store_count": len(split),
            "prices_as_of": prices_as_of(cur, [s["supermarket"] for s in ordered]),
            "stores": ordered}


def prices_as_of(cur, markets: Iterable[str]) -> Optional[str]:
    """Fecha de los precios más antiguos entre esas cadenas (último scrape de cada una).

    El scrape es diario: la app lo dice ("precios del 7 dic") en vez de prometer
    tiempo real.
    """
    markets = sorted(set(markets))
    if not markets:
        return None
    cur.execute("""SELECT min(seen) AS oldest FROM (
        SELECT max(last_seen) AS seen FROM products WHERE supermarket = ANY(%s) GROUP BY supermarket) s""",
                (markets,))
    row = cur.fetchone()
    return row["oldest"].isoformat() if row and row["oldest"] else None
