"""Emparejado de productos entre cadenas (F7).

Dos niveles (decisión de David, 2026-12-06):
  - ``identico``: el mismo artículo (mismo EAN, o misma marca de fabricante,
    mismo formato y misma variante). Como mucho uno por cadena y grupo.
  - ``equivalente``: sustituto razonable, típicamente marca blanca frente a
    marca blanca (Hacendado ↔ Milsani ↔ Alteza): misma categoría, mismo tipo y
    misma variante. Se compara por €/kg-l-ud, así que el formato puede variar.

Los candidatos vienen de fuera (kNN por embedding dentro de la misma
categoría); aquí solo se decide qué pares valen y cómo se agrupan. El
agrupado es de enlace completo: un producto entra en un grupo solo si encaja
con TODOS sus miembros, para que A≈B y B≈C no arrastren C hasta A.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from .attributes import Attributes, plain, token_jaccard, token_overlap, variant_conflicts
from .brands import chain_group, initials_match, same_maker

IDENTICO = "identico"
EQUIVALENTE = "equivalente"

# Umbrales provisionales: se fijan con el conjunto de evaluación.
MIN_COSINE_IDENTICO = 0.80
MIN_COSINE_EQUIVALENTE = 0.85
FORMAT_TOLERANCE = 0.03   # 250 g frente a 262 g ya es otro formato
EAN_FORMAT_TOLERANCE = 0.08  # mismo EAN: catálogo desfasado (380/400 ml) sí; 640/700 g no
# En equivalentes se admite otro tamaño, pero no saltos absurdos (un sobre
# frente a un saco): como mucho este factor entre formatos.
MAX_FORMAT_RATIO = 6.0
# Parte del nombre (sin marca ni envase) que deben compartir: corta los
# falsos positivos del embedding ("Batido al cacao" frente a "Leche desnatada").
MIN_TOKEN_OVERLAP = 0.5
# Sustitutos sin el mismo artículo detrás: el nombre debe coincidir más
# ("vino blanco de mesa" frente a "vino blanco albariño": 0,5, fuera; "chocolate
# a la taza caramelo" frente a "… biscuit": 0,5, fuera).
MIN_TOKEN_JACCARD_EQUIVALENTE = 0.7
# Mismo artículo sin EAN: nombres de cadenas distintas varían más en la
# redacción, pero "Dream Long" frente a "Dream Liso" (0,5) no es lo mismo.
MIN_TOKEN_JACCARD_IDENTICO = 0.6


def family(category: str) -> str:
    """Familia de la taxonomía: "lacteos.leche" → "lacteos"."""
    return category.split(".", 1)[0]


@dataclass
class Item:
    id: str
    market: str
    name: str
    master_category: Optional[str]
    brand: Optional[str]          # normalizada (BrandIndex.resolve)
    own_label: bool
    attrs: Attributes
    embedding: Optional[Sequence[float]] = None  # normalizado (coseno = producto escalar)

    @property
    def chain(self) -> str:
        return chain_group(self.market)


@dataclass(frozen=True)
class Verdict:
    tier: Optional[str]           # IDENTICO | EQUIVALENTE | None
    reason: str


EAN_STRICT_PRESENCE = frozenset({"calcio", "proteina", "lactosa", "cafeina"})
_PROMO = re.compile(r"\+|gratis|regalo|\bmin\b|aprox|€/kg|e/kg|granel")


def brands_compatible(a: Optional[str], b: Optional[str]) -> bool:
    """Misma marca con otra grafía o submarca ("nat valley"/"nature valley")."""
    if not a or not b or a == b or a in b or b in a or same_maker(a, b) or initials_match(a, b):
        return True
    if a.split()[0] == b.split()[0]:
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.75


def _ean_clash(a: Item, b: Item, cosine: float) -> str:
    """Motivo por el que dos productos con el mismo EAN no parecen el mismo, o ""."""
    if not brands_compatible(a.brand, b.brand):
        return "marca"
    fa, fb = a.attrs.format, b.attrs.format
    if (fa and fb and fa.base == fb.base and a.attrs.format_reliable and b.attrs.format_reliable
            and not _PROMO.search(plain(a.name)) and not _PROMO.search(plain(b.name))
            and not fa.close_to(fb, EAN_FORMAT_TOLERANCE)):
        return "formato"
    # Con EAN, una variante declarada en un solo lado solo veta si cambia el
    # producto (con calcio, con proteína, sin lactosa…). Las alegaciones que
    # una cadena omite ("0 % azúcares", "eco", "sin gluten") no.
    va, vb = a.attrs.variants, b.attrs.variants
    if any(va[g] != vb[g] for g in set(va) & set(vb)):
        return "variante"
    if (set(va) ^ set(vb)) & EAN_STRICT_PRESENCE:
        return "variante"
    if _tone_clash(a, b):
        return "tono"
    # Nombres que no se parecen en nada con el mismo EAN: mayonesa chili y
    # vegana, pan hot-dog normal y brioche.
    # Pero misma marca y mismo tamaño fiable con otro nombre es lo normal
    # (Spray Airfryer / Freidora de aire, Colorvive / Color Vive).
    if cosine < 0.85 and token_jaccard(a.attrs.tokens, b.attrs.tokens) < 0.3:
        same_size = (fa and fb and a.attrs.format_reliable and b.attrs.format_reliable
                     and fa.base == fb.base and fa.close_to(fb, EAN_FORMAT_TOLERANCE))
        if not (a.brand and a.brand == b.brand and same_size):
            return "nombre"
    return ""


# Solo en estas categorías un número suelto es un tono o color (labial 110,
# tinte 6.15); en el resto suele ser cantidad (Finish 34+34, té 25 bolsitas).
_TONE_CATEGORIES = ("maquillaje", "higiene.tintes", "higiene.unas")


def _tone_clash(a: Item, b: Item) -> bool:
    cats = (a.master_category or "", b.master_category or "")
    if not any(c.startswith(_TONE_CATEGORIES) for c in cats):
        return False
    return bool(a.attrs.tones and b.attrs.tones and not (a.attrs.tones & b.attrs.tones))


def _generic(item: Item) -> bool:
    """Marca blanca de su cadena o sin marca."""
    return item.own_label or not item.brand


def _formats_compatible(a: Item, b: Item) -> Tuple[bool, bool]:
    """(misma base o desconocida, mismo tamaño)."""
    fa, fb = a.attrs.format, b.attrs.format
    if not fa or not fb or not a.attrs.format_reliable or not b.attrs.format_reliable:
        return True, False
    if fa.base != fb.base:
        return False, False
    same = fa.close_to(fb, FORMAT_TOLERANCE)
    ratio = max(fa.total, fb.total) / max(min(fa.total, fb.total), 1e-9)
    return ratio <= MAX_FORMAT_RATIO, same


def judge(a: Item, b: Item, cosine: float) -> Verdict:
    """Decide si dos productos de cadenas distintas son idénticos, equivalentes o nada."""
    if a.market == b.market:
        return Verdict(None, "misma cadena")
    same_ean = bool(a.attrs.ean) and a.attrs.ean.lstrip("0") == (b.attrs.ean or "").lstrip("0")
    if same_ean:
        # El EAN manda salvo contradicción clara: hay EAN repetidos entre
        # artículos distintos (Sanex 600/550 ml, avena normal/con calcio). Las
        # grafías de marca ("g baquero"/"garcia baquero"), las unidades
        # distintas (12 ud / 1,2 kg) y las promociones no cuentan como choque.
        clash = _ean_clash(a, b, cosine)
        if not clash:
            return Verdict(IDENTICO, "ean")
        rest = _judge_without_ean(a, b, cosine)
        if rest.tier == EQUIVALENTE:
            return rest
        # Si el EAN se contradice, como mucho son sustitutos: nunca "idéntico"
        # (Magnum Cookie frente a Bon Bon Cookies volvía a entrar por marca+formato).
        return Verdict(None, f"ean contradictorio:{clash}")
    return _judge_without_ean(a, b, cosine)


def _judge_without_ean(a: Item, b: Item, cosine: float) -> Verdict:
    """Veredicto por categoría, variante, nombre, marca y formato."""
    if not a.master_category or not b.master_category:
        return Verdict(None, "sin categoria")
    if family(a.master_category) != family(b.master_category):
        return Verdict(None, "categoria")
    # Hay cadenas que solo publican la familia ("Carnicería > Al corte") o
    # mezclan hojas ("Leche y bebidas vegetales"): para el mismo artículo basta
    # la familia, pero un sustituto de otra marca exige la misma hoja.
    same_leaf = (a.master_category == b.master_category
                 or "." not in a.master_category or "." not in b.master_category)
    conflicts = variant_conflicts(a.attrs.variants, b.attrs.variants)
    if conflicts:
        return Verdict(None, "variante:" + ",".join(sorted(conflicts)))
    if token_overlap(a.attrs.tokens, b.attrs.tokens) < MIN_TOKEN_OVERLAP:
        return Verdict(None, "nombre")
    if _tone_clash(a, b):
        return Verdict(None, "tono")
    compatible, same_size = _formats_compatible(a, b)
    if not compatible:
        return Verdict(None, "formato")
    same_brand = bool(a.brand) and a.brand == b.brand
    jaccard = token_jaccard(a.attrs.tokens, b.attrs.tokens)
    if (same_brand and not a.own_label and same_size and cosine >= MIN_COSINE_IDENTICO
            and jaccard >= MIN_TOKEN_JACCARD_IDENTICO):
        return Verdict(IDENTICO, "marca+formato")
    if jaccard < MIN_TOKEN_JACCARD_EQUIVALENTE:
        return Verdict(None, "nombre (equivalente)")
    if same_brand and not a.own_label and cosine >= MIN_COSINE_EQUIVALENTE:
        # Misma marca de fabricante en otro tamaño: comparable por €/ud.
        return Verdict(EQUIVALENTE, "marca, otro formato")
    if not (_generic(a) and _generic(b)):
        # Equivalente = marca blanca o producto sin marca (fruta, carne al
        # corte) frente a otro igual. Una marca de fabricante (Puleva, Pascual)
        # no se sustituye por otra ni por marca blanca: quien la pide la quiere.
        return Verdict(None, "marca de fabricante")
    if same_leaf and cosine >= MIN_COSINE_EQUIVALENTE:
        return Verdict(EQUIVALENTE, "tipo+variante")
    return Verdict(None, "similitud")


@dataclass
class Group:
    tier: str
    members: List[str] = field(default_factory=list)


def build_groups(items: Dict[str, Item], edges: Iterable[Tuple[str, str, float]],
                 tier: str, vetoes: Optional[Set[FrozenSet[str]]] = None) -> List[Group]:
    """Agrupa por enlace completo los pares que ``judge`` acepta en ``tier``.

    edges: (id_a, id_b, coseno) candidatos, en cualquier orden. Los pares con
    el mismo EAN deben venir también como arista, con su coseno real (el veto
    por nombre lo usa). Se procesan de
    mayor a menor coseno. En ``identico`` cada grupo tiene como mucho un
    producto por cadena (Hiperber y Masymas cuentan aparte: son tiendas
    distintas aunque compartan catálogo). ``vetoes``: pares marcados por los
    usuarios como "no es equivalente"; nunca acaban en el mismo grupo.
    """
    cosine: Dict[Tuple[str, str], float] = {}
    for a, b, c in edges:
        if a in items and b in items and a != b:
            key = (a, b) if a < b else (b, a)
            cosine[key] = max(c, cosine.get(key, -1.0))

    vetoes = vetoes or set()

    def accepted(a: str, b: str) -> bool:
        if frozenset((a, b)) in vetoes:
            return False
        key = (a, b) if a < b else (b, a)
        c = cosine.get(key)
        if c is None:
            ea, eb = items[a].embedding, items[b].embedding
            # Sin arista ni embeddings solo vale el EAN.
            c = float(sum(x * y for x, y in zip(ea, eb))) if ea is not None and eb is not None else -1.0
            cosine[key] = c
        verdict = judge(items[a], items[b], c)
        if tier == EQUIVALENTE:
            return verdict.tier in (IDENTICO, EQUIVALENTE)
        return verdict.tier == IDENTICO

    group_of: Dict[str, int] = {}
    groups: List[List[str]] = []
    for (a, b), _ in sorted(cosine.items(), key=lambda kv: -kv[1]):
        if not accepted(a, b):
            continue
        ga, gb = group_of.get(a), group_of.get(b)
        if ga is not None and ga == gb:
            continue
        left = groups[ga] if ga is not None else [a]
        right = groups[gb] if gb is not None else [b]
        if tier == IDENTICO:
            markets = [items[x].market for x in left + right]
            if len(markets) != len(set(markets)):
                continue
        if not all(accepted(x, y) for x in left for y in right):
            continue
        merged = left + right
        target = ga if ga is not None else gb
        if target is None:
            groups.append(merged)
            target = len(groups) - 1
        else:
            groups[target] = merged
        other = gb if target == ga else ga
        if other is not None and other != target:
            groups[other] = []
        for x in merged:
            group_of[x] = target
    return [Group(tier, sorted(g)) for g in groups if len(g) > 1]
