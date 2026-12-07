"""Marcas para el emparejado (F7).

Mercadona no publica la marca (brand es NULL en todo su catálogo) y la lleva
dentro del nombre: "Leche semidesnatada Asturiana". Se detecta buscando en el
nombre las marcas conocidas del resto de cadenas más las propias de Mercadona.

Marca blanca: lista explícita por cadena (Hacendado, Consum, Kyrey, Dia…,
Alteza y Selex en el grupo Aktios). Deducirla de los datos ("solo la vende una
cadena") falla: muchas bodegas y marcas pequeñas solo están en una cadena y no
son marca blanca (Roixela frente a un Albariño). En Aldi casi todo es marca
propia, así que allí sí vale "marca que solo vende Aldi".
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Iterable, Optional, Set, Tuple

from .attributes import plain

# Marcas propias que no se pueden deducir de los datos porque Mercadona no
# rellena brand. Hiperber y Masymas son el mismo grupo: cuentan como una cadena.
MERCADONA_OWN = ("hacendado", "deliplus", "bosque verde", "compy", "solcare", "steinburg", "sisbela")
CHAIN_GROUP = {"hiperber": "aktios", "masymas": "aktios"}
# Marcas propias por grupo de cadenas (revisado con las 25 marcas más
# frecuentes de cada cadena, 2026-12-06). Dia usa submarcas "dia …".
OWN_LABELS = {
    "mercadona": set(MERCADONA_OWN),
    "consum": {"consum", "consum kids", "consum bio", "kyrey"},
    "dia": {"imaqe", "gran dia", "seleccion de dia", "el molino de dia", "dia", "alina tu dia", "esos dias",
            "secretisima"},
    "aktios": {"alteza", "selex"},
}
ALIASES = {"g blanca": "gallina blanca", "centra line": "centraline pharma", "j walker": "johnnie walker",
           "alambra": "alhambra", "colacao": "cola cao", "monster energy": "monster", "d simon": "don simon"}
# Fabricante → marcas comerciales. Hiperber suele poner el fabricante y Consum
# o Masymas la marca del producto (revisado con EAN compartidos, 2026-12-06).
MAKERS = {
    "purina": {"gourmet", "felix", "dentalife", "adventuros", "friskies", "one"},
    "matutano": {"doritos", "cheetos", "ruffles", "lay's", "lays", "sunbites", "bocabits"},
    "lu": {"oreo", "tuc", "chips ahoy", "fontaneda", "principe", "mikado"},
    "dr oetker": {"ristorante", "casa di mama", "rustica", "pannini"},
    "gallina blanca": {"yatekomo", "avecrem", "sopinstant"},
    "nestle": {"kit kat", "nativa", "nidina", "yogolino", "nescafe", "dolce gusto", "maggi", "buitoni",
               "milkybar", "dolca", "maxibon", "nesquik", "ideal"},
    "lacasa": {"lacasitos"},
    "artiach": {"dinosaurus"},
    "grefusa": {"mix5", "papadelta", "gublins"},
    "viver": {"kefrutas"},
    "kellogg's": {"special k"},
    "elpozo": {"bienstar", "legado"},
    "danone": {"danet", "danacol", "activia", "actimel", "yopro", "yopro danone", "oikos", "alpro"},
    "pascual": {"bifrutas"},
    "ferrero": {"kinder", "raffaello", "nutella"},
    "frigo": {"solero", "magnum", "cornetto", "carte d'or"},
    "mars": {"m&m", "m m", "twix", "snickers", "catisfactions"},
    "huggies": {"little swimmers"},
    "freixenet": {"carta nevada"},
    "codorniu": {"anna"},
    "l'oreal": {"magic retouch", "magic retouc", "elvive", "casting creme gloss"},
    "garnier": {"color sensation", "garnier color sensation", "fructis"},
}
_MAKER_OF = {brand: maker for maker, brands in MAKERS.items() for brand in brands}
# Ruido en brand que no es una marca.
NOT_BRANDS = {"", "varios", "generico", "sin marca", "otros", "granel"}


def normalize_brand(brand: Optional[str]) -> Optional[str]:
    text = plain(brand)
    text = re.sub(r"[^\w' ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = ALIASES.get(text, text)
    return None if text in NOT_BRANDS else text


def chain_group(market: str) -> str:
    return CHAIN_GROUP.get(market, market)


@dataclass
class BrandIndex:
    """Marcas conocidas y qué grupos de cadenas venden cada una."""

    chains: Dict[str, Set[str]] = field(default_factory=lambda: defaultdict(set))

    @classmethod
    def build(cls, rows: Iterable[Tuple[str, Optional[str]]]) -> "BrandIndex":
        """rows: (market, brand) de todos los productos con marca."""
        index = cls()
        for market, brand in rows:
            key = normalize_brand(brand)
            if key and len(key) >= 2:
                index.chains[key].add(chain_group(market))
        for own in MERCADONA_OWN:
            index.chains[own].add("mercadona")
        return index

    def is_own_label(self, brand: Optional[str], market: str) -> bool:
        """Marca blanca de la cadena (lista explícita; en Aldi, exclusiva de Aldi)."""
        key = normalize_brand(brand)
        if not key:
            return False
        group = chain_group(market)
        if key in OWN_LABELS.get(group, ()):
            return True
        if group == "dia" and key.startswith("dia "):
            return True
        return group == "aldi" and self.chains.get(key, set()) == {"aldi"}

    def from_name(self, name: str) -> Optional[str]:
        """Marca más larga (en palabras) que aparece entera en el nombre."""
        text = f" {re.sub(r'[^\w ]+', ' ', plain(name))} "
        text = re.sub(r"\s+", " ", text)
        best = None
        for brand in self.chains:
            # Marcas de una palabra corta ("la", "el") dan falsos positivos.
            if len(brand) < 3:
                continue
            if f" {brand} " in text and (best is None or len(brand) > len(best)):
                best = brand
        return best

    def resolve(self, market: str, brand: Optional[str], name: str) -> Optional[str]:
        """Marca normalizada del producto: la publicada o, si no hay, la del nombre."""
        return normalize_brand(brand) or self.from_name(name)


def same_maker(a: Optional[str], b: Optional[str]) -> bool:
    """Marca y fabricante (o dos marcas del mismo fabricante): "lu" y "oreo"."""
    if not a or not b:
        return False
    return _MAKER_OF.get(a, a) == _MAKER_OF.get(b, b)


def brand_family(brand: str) -> Tuple[str, FrozenSet[str]]:
    """(fabricante, palabras de todas sus marcas): "danacol" → ("danone", {danone, danacol, …})."""
    maker = _MAKER_OF.get(brand, brand)
    names = {maker} | MAKERS.get(maker, set())
    return maker, frozenset(w for n in names for w in n.split())


def same_brand(a: Optional[str], b: Optional[str]) -> bool:
    """La misma marca, o marca y su fabricante ("danacol"/"danone"); no dos
    marcas hermanas (Activia y Danet no son el mismo producto)."""
    if not a or not b:
        return False
    return a == b or _MAKER_OF.get(a) == b or _MAKER_OF.get(b) == a


def initials_match(a: Optional[str], b: Optional[str]) -> bool:
    """Abreviatura por inicial: "e galicia" ≈ "estrella galicia", "j walker" ≈ "johnnie walker"."""
    if not a or not b:
        return False
    ta, tb = a.split(), b.split()
    if len(ta) != len(tb) or ta == tb:
        return False
    return all(x == y or (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y))
               for x, y in zip(ta, tb))
