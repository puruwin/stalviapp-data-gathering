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

from .attributes import Attributes, _name_candidates, plain, token_jaccard, token_overlap, variant_conflicts
from .brands import chain_group, initials_match, same_brand, same_maker

IDENTICO = "identico"
EQUIVALENTE = "equivalente"

# Umbrales provisionales: se fijan con el conjunto de evaluación.
MIN_COSINE_IDENTICO = 0.80
MIN_COSINE_EQUIVALENTE = 0.85
# Umbrales del segundo vector (OpenAI text-embedding-3-small), calibrados en la
# ronda 20: percentil 5 de idénticos correctos 0,80; equivalentes correctos
# p25 0,75 y p50 0,79; rechazados por similitud p50 0,77.
MIN_ALT_IDENTICO = 0.85
MIN_ALT_EQUIVALENTE = 0.80
SAME_SIZE_TOLERANCE = 0.03  # 250 g frente a 262 g ya es otro formato
EAN_FORMAT_TOLERANCE = 0.08  # mismo EAN: catálogo desfasado (380/400 ml) sí; 640/700 g no
# Se admite otro tamaño, pero no saltos absurdos (un sobre frente a un saco):
# como mucho este factor entre formatos. Idéntico admite packs grandes
# (leche 1 L frente a 6 x 2,2 L).
MAX_FORMAT_RATIO = 6.0
MAX_FORMAT_RATIO_IDENTICO = 24.0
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
# Sin un nombre contenido en el otro, solo nombres casi iguales.
MIN_TOKEN_JACCARD_NESTED = 0.8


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
    # Segundo vector (OpenAI, en prueba). Su escala es más estrecha: se usa
    # como señal extra con sus propios umbrales, nunca en lugar del local.
    alt: Optional[Sequence[float]] = None

    @property
    def chain(self) -> str:
        return chain_group(self.market)


@dataclass(frozen=True)
class Verdict:
    tier: Optional[str]           # IDENTICO | EQUIVALENTE | None
    reason: str


EAN_STRICT_PRESENCE = frozenset({"calcio", "proteina", "cafeina", "linea"})
# Con EAN, estos grupos se comparan por inclusión: "Piña y uva" frente a
# "Piña, manzana y uva" es el mismo zumo con el nombre abreviado.
EAN_SUBSET_GROUPS = frozenset({"sabor"})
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
    if _name_sizes_differ(a, b):
        return "formato"
    # Con EAN, una variante declarada en un solo lado solo veta si cambia el
    # producto (con calcio, con proteína, sin lactosa…). Las alegaciones que
    # una cadena omite ("0 % azúcares", "eco", "sin gluten") no.
    va, vb = a.attrs.variants, b.attrs.variants
    for g in set(va) & set(vb):
        if g in EAN_SUBSET_GROUPS:
            sa, sb = set(va[g].split("+")), set(vb[g].split("+"))
            if not (sa <= sb or sb <= sa):
                return "variante"
        elif va[g] != vb[g]:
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
        # (la marca ya es compatible: se ha comprobado arriba)
        if not _name_sizes_match(a, b):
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


def _name_sizes(item: Item):
    return [] if _PROMO.search(plain(item.name)) else _name_candidates(item.name)


def _name_sizes_differ(a: Item, b: Item) -> bool:
    """Ambos nombres dan tamaño en la misma base y ninguna lectura cuadra
    (Hellmann's chili 250 ml y vegana 280 ml comparten EAN). El nombre es más
    fiable que el €/ud: Hiperber publica €/ud sin unidad."""
    ca, cb = _name_sizes(a), _name_sizes(b)
    pairs = [(x, y) for x in ca for y in cb if x.base == y.base]
    return bool(pairs) and not any(x.close_to(y, EAN_FORMAT_TOLERANCE) for x, y in pairs)


def _name_sizes_match(a: Item, b: Item) -> bool:
    """Mismo tamaño declarado en los dos nombres ("1 U" no cuenta: no dice nada)."""
    return any(x.base == y.base and x.close_to(y, EAN_FORMAT_TOLERANCE)
               and not (x.base == "ud" and x.total <= 1)
               for x in _name_sizes(a) for y in _name_sizes(b))


# Palabras que ya cuenta la variante: "Zero azúcar" frente a "Zero" no es otro nombre.
VARIANT_WORDS = frozenset({"azucar", "anadido", "cafeina", "lactosa", "gluten", "mg", "m", "grasa", "materia"})


def _tokens_without_brands(a: Item, b: Item):
    """Quita de ambos nombres las palabras de las dos marcas: Consum pone
    marca "danone" y "Danacol" en el nombre; Dia, marca "danacol"."""
    words = set((a.brand or "").split()) | set((b.brand or "").split()) | VARIANT_WORDS
    return a.attrs.tokens - words, b.attrs.tokens - words


def _semantic(a: Item, b: Item, cosine: float, local_min: float, alt_min: float) -> bool:
    """El coseno local llega, o el segundo vector lo confirma."""
    if cosine >= local_min:
        return True
    if a.alt is None or b.alt is None:
        return False
    return float(sum(x * y for x, y in zip(a.alt, b.alt))) >= alt_min


def _same_size(a: Item, b: Item) -> bool:
    fa, fb = a.attrs.format, b.attrs.format
    return bool(fa and fb and a.attrs.format_reliable and b.attrs.format_reliable
                and fa.close_to(fb, SAME_SIZE_TOLERANCE))


def _generic(item: Item) -> bool:
    """Marca blanca de su cadena o sin marca."""
    return item.own_label or not item.brand


def _formats_compatible(a: Item, b: Item, max_ratio: float = MAX_FORMAT_RATIO) -> bool:
    """Misma base (o desconocida) y sin saltos de tamaño absurdos."""
    fa, fb = a.attrs.format, b.attrs.format
    if not fa or not fb or not a.attrs.format_reliable or not b.attrs.format_reliable:
        return True
    if fa.base != fb.base:
        return False
    ratio = max(fa.total, fb.total) / max(min(fa.total, fb.total), 1e-9)
    return ratio <= max_ratio


def judge(a: Item, b: Item, cosine: float) -> Verdict:
    """Decide si dos productos son idénticos, equivalentes o nada.

    Idéntico = misma marca, producto y variante en cualquier tamaño o pack (se
    compara por €/kg-l; David, 2026-12-06). Por eso también se juzgan pares de
    la misma cadena: los formatos de un producto van al mismo grupo.
    """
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
        # El tamaño ya no separa: un EAN compartido entre formatos (Alteza)
        # puede ser idéntico si el nombre lo confirma.
        if rest.tier == EQUIVALENTE or (clash == "formato" and rest.tier == IDENTICO):
            return rest
        # Si el EAN se contradice, como mucho son sustitutos: nunca "idéntico"
        # (Magnum Cookie frente a Bon Bon Cookies volvía a entrar por marca+formato).
        return Verdict(None, f"ean contradictorio:{clash}")
    return _judge_without_ean(a, b, cosine)


def _judge_without_ean(a: Item, b: Item, cosine: float) -> Verdict:
    """Veredicto por categoría, variante, nombre, marca y formato."""
    ta, tb = _tokens_without_brands(a, b)
    brand_ok = same_brand(a.brand, b.brand) and (
        not (a.own_label or b.own_label) or chain_group(a.market) == chain_group(b.market))
    generic = _generic(a) and _generic(b)
    # Mismo nombre exacto: de la misma marca, o dos marcas blancas o sin marca.
    # (Con marca, dos nombres que son solo la marca también: "Refresco Coca-Cola".)
    exact = ta == tb and (brand_ok or (generic and bool(ta)))
    same_family = (bool(a.master_category) and bool(b.master_category)
                   and family(a.master_category) == family(b.master_category))
    if not same_family and not (exact and len(ta) >= 2):
        # Las cadenas clasifican distinto (lentejas cocidas en verduras o en
        # despensa; Hiperber sin categoría): con el mismo nombre de varias
        # palabras la categoría no veta.
        return Verdict(None, "categoria" if a.master_category and b.master_category else "sin categoria")
    # Hay cadenas que solo publican la familia ("Carnicería > Al corte") o
    # mezclan hojas ("Leche y bebidas vegetales"): para el mismo artículo basta
    # la familia, pero un sustituto de otra marca exige la misma hoja.
    same_leaf = (not same_family or a.master_category == b.master_category
                 or "." not in a.master_category or "." not in b.master_category)
    conflicts = variant_conflicts(a.attrs.variants, b.attrs.variants)
    if conflicts:
        return Verdict(None, "variante:" + ",".join(sorted(conflicts)))
    if token_overlap(ta, tb) < MIN_TOKEN_OVERLAP:
        return Verdict(None, "nombre")
    if _tone_clash(a, b):
        return Verdict(None, "tono")
    if not _formats_compatible(a, b, MAX_FORMAT_RATIO_IDENTICO):
        return Verdict(None, "formato")
    jaccard = token_jaccard(ta, tb)
    # (brand_ok: una marca blanca solo es "la misma" dentro de su cadena,
    # Hacendado con Hacendado, Alteza en Hiperber y Masymas.)
    # Las cadenas añaden palabras al nombre, pero no las cambian: "Verdejo"
    # frente a "Barrica", "Chorizo" frente a "Salchichón", "Multiusos" frente a
    # "Baño". Para el mismo artículo, un nombre debe contener al otro.
    nested = ta <= tb or tb <= ta or jaccard >= MIN_TOKEN_JACCARD_NESTED
    # Mismo nombre y marca (y variante, ya comprobada): el embedding no hace
    # falta. Danacol de Consum y de Dia, o Coca-Cola Zero de lata y de 2 L,
    # dan coseno 0,6-0,7 con los mismos datos. El tamaño no separa.
    if brand_ok and ta == tb:
        return Verdict(IDENTICO, "marca+nombre")
    if (brand_ok and nested and jaccard >= MIN_TOKEN_JACCARD_IDENTICO
            and _semantic(a, b, cosine, MIN_COSINE_IDENTICO, MIN_ALT_IDENTICO)):
        if _same_size(a, b):
            return Verdict(IDENTICO, "marca+formato")
        # En otro tamaño el nombre pesa más: "Milka con leche" frente a "con
        # leche y almendras" (0,67) no es el mismo producto.
        if jaccard >= MIN_TOKEN_JACCARD_EQUIVALENTE and _semantic(a, b, cosine, MIN_COSINE_EQUIVALENTE, MIN_ALT_IDENTICO):
            return Verdict(IDENTICO, "marca, otro formato")
    if not _formats_compatible(a, b):
        return Verdict(None, "formato")
    if jaccard < MIN_TOKEN_JACCARD_EQUIVALENTE:
        return Verdict(None, "nombre (equivalente)")
    if not (_generic(a) and _generic(b)):
        # Equivalente = marca blanca o producto sin marca (fruta, carne al
        # corte) frente a otro igual. Una marca de fabricante (Puleva, Pascual)
        # no se sustituye por otra ni por marca blanca: quien la pide la quiere.
        return Verdict(None, "marca de fabricante")
    if same_leaf and _semantic(a, b, cosine, MIN_COSINE_EQUIVALENTE, MIN_ALT_EQUIVALENTE):
        return Verdict(EQUIVALENTE, "tipo+variante")
    # Mismo nombre entre marcas blancas: el embedding separa "Leche desnatada"
    # de "Leche Desnatada Brik 1 L" (0,81) o "Kétchup" de "Ketchup Hacendado".
    if exact:
        return Verdict(EQUIVALENTE, "tipo+nombre")
    return Verdict(None, "similitud")


@dataclass
class Group:
    tier: str
    members: List[str] = field(default_factory=list)


def build_groups(items: Dict[str, Item], edges: Iterable[Tuple[str, str, float]],
                 tier: str, vetoes: Optional[Set[FrozenSet[str]]] = None,
                 forced: Optional[Set[FrozenSet[str]]] = None) -> List[Group]:
    """Agrupa por enlace completo los pares que ``judge`` acepta en ``tier``.

    edges: (id_a, id_b, coseno) candidatos, en cualquier orden. Los pares con
    el mismo EAN deben venir también como arista, con su coseno real (el veto
    por nombre lo usa). Se procesan de
    mayor a menor coseno. Un grupo puede tener varios productos de la misma
    cadena (los formatos de un mismo producto). ``vetoes``: pares marcados por los
    usuarios como "no es equivalente"; nunca acaban en el mismo grupo.
    ``forced``: pares que los usuarios han marcado como "es lo mismo" para este
    nivel; se aceptan sin pasar por ``judge`` y entran primero. El enlace completo
    sigue valiendo para el resto del grupo, y un veto gana a un par forzado.
    """
    cosine: Dict[Tuple[str, str], float] = {}
    for a, b, c in edges:
        if a in items and b in items and a != b:
            key = (a, b) if a < b else (b, a)
            cosine[key] = max(c, cosine.get(key, -1.0))

    vetoes = vetoes or set()
    forced = {p for p in (forced or set()) if len(p) == 2 and p <= items.keys() and p not in vetoes}
    for pair in forced:
        a, b = sorted(pair)
        cosine[(a, b)] = 2.0  # por delante de cualquier coseno real
    members_of: Dict[str, List[str]] = {}

    def accepted(a: str, b: str) -> bool:
        pairs = [frozenset((x, y)) for x in members_of.get(a, [a]) for y in members_of.get(b, [b])]
        if vetoes and any(p in vetoes for p in pairs):
            return False
        if forced and any(p in forced for p in pairs):
            return True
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

    # Los formatos de un mismo producto (misma marca, familia, nombre sin
    # cantidades, variante y tono) entran juntos: el enlace completo sobre 15
    # Coca-Colas partía el grupo en dos. Se juzga con un representante.
    rep: Dict[str, str] = {}
    bundle: Dict[str, List[str]] = {}
    for pid in sorted(items):
        it = items[pid]
        key = (it.brand, family(it.master_category or ""), it.attrs.tokens,
               tuple(sorted(it.attrs.variants.items())), it.attrs.tones) if it.brand else pid
        first = bundle.setdefault(key, [])
        first.append(pid)
        rep[pid] = first[0]
    members_of.update({ids[0]: ids for ids in bundle.values()})

    group_of: Dict[str, int] = {}
    groups: List[List[str]] = []
    for ids in bundle.values():
        if len(ids) > 1:
            group_of[ids[0]] = len(groups)
            groups.append([ids[0]])
    for (a, b), _ in sorted(cosine.items(), key=lambda kv: -kv[1]):
        a, b = rep[a], rep[b]
        if a == b or not accepted(a, b):
            continue
        ga, gb = group_of.get(a), group_of.get(b)
        if ga is not None and ga == gb:
            continue
        left = groups[ga] if ga is not None else [a]
        right = groups[gb] if gb is not None else [b]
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
    result = []
    for g in groups:
        expanded = sorted(m for r in g for m in members_of[r])
        # Solo interesa lo que cruza cadenas.
        if len({items[m].market for m in expanded}) > 1:
            result.append(Group(tier, expanded))
    return result
