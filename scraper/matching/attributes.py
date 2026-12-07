"""Atributos comparables de un producto para el emparejado entre cadenas (F7).

Saca del nombre (y de precio ÷ €/ud) el formato y la variante. La variante
sirve de veto: dos productos con el mismo coseno pero distinta variante
("entera" frente a "desnatada", "sin lactosa" frente a normal) no son el
mismo producto ni equivalentes.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Tuple

# Unidad del nombre → (unidad base, factor a la base). Base: kg, l, ud.
UNITS = {
    "kg": ("kg", 1.0), "kilo": ("kg", 1.0), "kilos": ("kg", 1.0),
    "g": ("kg", 0.001), "gr": ("kg", 0.001), "grs": ("kg", 0.001), "gramos": ("kg", 0.001),
    "l": ("l", 1.0), "lt": ("l", 1.0), "litro": ("l", 1.0), "litros": ("l", 1.0),
    "ml": ("l", 0.001), "cl": ("l", 0.01),
    "ud": ("ud", 1.0), "uds": ("ud", 1.0), "u": ("ud", 1.0), "unidad": ("ud", 1.0),
    "unidades": ("ud", 1.0), "do": ("ud", 1.0), "dosis": ("ud", 1.0),
    "lv": ("lavado", 1.0), "lavado": ("lavado", 1.0), "lavados": ("lavado", 1.0),
}
_UNIT = r"(kg|kilos?|grs?|gramos|g|litros?|lt|l|ml|cl|uds?|unidades|unidad|u|dosis|do|lavados?|lv)"
_NUM = r"(\d+(?:[.,]\d+)?)"
# "6 x 1 L", "pack 6x200ml", "4 x 125 g"
_PACK_SIZE = re.compile(rf"\b{_NUM}\s*x\s*{_NUM}\s*{_UNIT}\b")
# "1,5 L", "500g", "75 cl"
_SIZE = re.compile(rf"\b{_NUM}\s*{_UNIT}\b")
# "18+11 ud" (promoción con unidades de regalo) = 29 ud
_SUM = re.compile(rf"\b(\d+) ?\+ ?(\d+)(?=\s*{_UNIT}\b)")
# "pack 6", "pack de 4", "6 uds" ya lo recoge _SIZE como ud
_PACK = re.compile(r"\bpack\s*(?:de\s*)?(\d+)\b|\b(\d+)\s*(?:latas|botellas|briks?|bricks?|botes|tarros|sobres|bolsas)\b")

# Unidad de €/ud tal como la guardan los conectores ("L", "1 U", "100 ml.",
# "100 Gr", "lv", "1 Dc"…) → (base, cantidad de base que cubre ese €/ud).
REFERENCE_UNITS = {
    "kg": ("kg", 1.0), "g": ("kg", 0.001), "gr": ("kg", 0.001),
    "l": ("l", 1.0), "ml": ("l", 0.001), "cl": ("l", 0.01),
    "u": ("ud", 1.0), "ud": ("ud", 1.0),
    "docena": ("ud", 12.0), "dc": ("ud", 12.0), "dz": ("ud", 12.0),  # Mercadona usa dc y dz
    "do": ("ud", 1.0), "dosis": ("ud", 1.0),  # Consum: "1 Do" = dosis (Fairy, Finish), no docena
    "lavado": ("lavado", 1.0), "lv": ("lavado", 1.0),
}
_REFERENCE = re.compile(r"(\d+(?:[.,]\d+)?)?\s*([a-z]+)\.?")


def reference_unit(unit: Optional[str]) -> Optional[Tuple[str, float]]:
    """Normaliza la unidad del €/ud de cualquier cadena: "100 Gr" → ("kg", 0.1)."""
    match = _REFERENCE.fullmatch(plain(unit))
    if not match or match[2] not in REFERENCE_UNITS:
        return None
    base, factor = REFERENCE_UNITS[match[2]]
    return base, factor * (_num(match[1]) if match[1] else 1.0)

# Grupos de variante. Cada grupo es excluyente: dos productos que declaran
# valores distintos del mismo grupo no son equivalentes. Las claves son
# expresiones sobre texto ya normalizado (sin tildes, minúsculas).
VARIANT_GROUPS: Dict[str, Dict[str, str]] = {
    "grasa": {
        r"\bsemi[ -]?desnatad[ao]s?\b": "semidesnatada",
        r"\bdesnatad[ao]s?\b|\b0 ?% ?(m\.? ?g|materia grasa)": "desnatada",
        r"\bentera?s?\b": "entera",
    },
    "lactosa": {r"\bsin lactosa\b|\bs/ ?lactosa\b": "sin", r"\b0 ?% lactosa\b": "sin"},
    "gluten": {r"\bsin gluten\b": "sin"},
    "azucar": {
        r"\bsin azucar(es)?( anadidos?)?\b": "sin", r"\bzero\b": "sin", r"\b0 ?% azucar": "sin",
        r"\blight\b": "sin", r"\blibre\b(?! de)": "sin",
    },
    "cafeina": {r"\bdescafein(ad[ao]|\.)|\bdescaffeinato\b|\bzero zero\b|\bzero cafeina\b": "sin", r"\bsin cafeina\b": "sin"},
    "sal": {r"\bsin sal\b": "sin", r"\bbaj[oa]s? en sal\b|\breducid[oa]s? (en )?sal\b|\bmenos sal\b": "baja"},
    "cascara": {r"\bsin cascara\b|\bpelad[oa]s?\b": "sin", r"\bcon cascara\b": "con"},
    "fiambre": {r"\bfiambre\b": "si"},
    "acetona": {r"\bsin acetona\b": "sin", r"\bcon acetona\b|\bacetona\b": "con"},
    "jamon_extra": {r"\bcon jamon\b": "si"},
    "pipa": {r"\bgirasol\b": "girasol", r"\bcalabaza\b": "calabaza"},
    "cebolla": {r"\bsin cebolla\b": "sin", r"\bcon cebolla\b": "con"},
    "pastilla": {r"\bpastillas?\b|\bcubitos?\b": "si"},
    "filete": {r"\bfiletes?\b": "si"},
    "liquido": {r"\bliquid[oa]s?\b|\bpara beber\b": "si"},
    "oliva_variedad": {r"\barbequina\b": "arbequina", r"\bpicual\b": "picual", r"\bhojiblanca\b": "hojiblanca",
                       r"\bcornicabra\b": "cornicabra"},
    "casero": {r"\bcaser[oa]s?\b": "si"},
    "antical": {r"\bantical\b": "si"},
    "dulzor": {r"\bsemi ?(dulce|seco)\b": "semi"},
    "corteza": {r"\bsin corteza\b": "sin"},
    "braseado": {r"\bbrasead[oa]s?\b|\basad[oa]s?\b": "si"},
    "avena": {r"\bavena\b": "si"},
    "gas": {r"\bcon gas\b": "con", r"\bsin gas\b": "sin"},
    "integral": {r"\bintegral(es)?\b": "si"},
    "ecologico": {r"\b(ecologic[ao]s?|eco|bio)\b": "si"},
    "recambio": {r"\baparat?o\b|\baparto\b|\brecipiente\b": "aparato", r"\brecambios?\b|\bcuchillas\b|\bhojas de afeitar\b": "si"},
    "picante": {r"\bpicantes?\b": "si"},
    "proteina": {r"protein(a|as|e)?\b|\bproteic[oa]s?\b|\bprot\b|\byopro\b|\boptipro\b": "si"},
    "atun_tipo": {r"\bventresca\b(?!.*merluza)": "ventresca", r"bonito del norte": "bonito"},
    "cerdo_tipo": {r"\biberic[oa]\b": "iberico", r"\bduroc\b": "duroc"},
    "calcio": {r"\bcalcio\b": "si"},
    "chocolate": {r"chocolate blanco": "blanco", r"chocolate negro|\bnegro \d+ ?%": "negro",
                  r"chocolate con leche": "leche"},
    "ligero": {r"\b(ligera?|light|lite)\b": "si"},
    "vino_color": {r"\btint[oa]s?\b": "tinto", r"\bblanc[oa]s?\b": "blanco", r"\brosad[oa]s?\b": "rosado"},
    "vino_estilo": {r"\baguja\b|\bfrizzante\b|\bespumos[oa]\b": "burbuja", r"\bbrut\b": "brut"},
    # Líneas y versiones que la marca vende como otro producto.
    "linea": {r"\bthins\b": "thins", r"\bdoble crema\b": "doble crema",
              r"\bblanqueante\b": "blanqueante", r"\bipa\b": "ipa", r"\btostada\b": "tostada", r"\bpink\b": "pink",
              r"\baqua\b": "aqua", r"\bsalvaje\b": "salvaje", r"\brosso\b": "rosso",
              r"\bexpress\b": "express", r"\bkumato\b": "kumato", r"\bradler\b": "radler", r"\bbicapa\b": "bicapa"},
    "mini": {r"\bmini": "si"},
    "relleno": {r"\brellen[oa]s?\b": "si"},
    "alcohol": {r"\b0[.,]0([.,]0)?\b|\b000\b|\bsin alcohol\b|\bcero alcohol\b|\btostada 0\b": "sin"},
    "hueso": {r"\b(sin|s/) ?hueso\b|\bdeshuesad[ao]s?\b": "sin", r"\b(con|c/) ?hueso\b|\bhueso\b": "con"},
    "crianza": {r"\bgran reserva\b": "gran reserva", r"\breserva\b": "reserva", r"\bcrianza\b": "crianza",
                r"\broble\b": "roble", r"\bbarrica\b": "barrica", r"\bjoven\b": "joven"},
    "uva": {r"\bverdejo\b": "verdejo", r"\bsauvignon\b": "sauvignon", r"\btempranillo\b": "tempranillo",
            r"\bgarnacha\b": "garnacha", r"\balbarino\b": "albarino", r"\bgodello\b": "godello",
            r"\bmacabeo\b": "macabeo", r"\bmonastrell\b": "monastrell", r"\bbobal\b": "bobal",
            r"\bchardonnay\b": "chardonnay", r"\bmoscatel\b": "moscatel", r"\bcabernet\b": "cabernet",
            r"\bmerlot\b": "merlot", r"\bsyrah\b": "syrah"},
    "ahumado": {r"\bahumad[oa]s?\b": "si"},
    "alinado": {r"\balinad[oa]s?\b": "si"},
    "pulpa": {r"\bsin pulpa\b": "sin", r"\bcon (mucha )?pulpa\b": "con"},
    "anchoa": {r"\bcantabrico\b": "cantabrico", r"\banchoa suave\b|\bsuave\b.*\banchoa": "suave"},
    "aceite_oliva": {
        r"\bvirgen extra\b": "virgen_extra",
        r"\bvirgen\b": "virgen",
        r"\borujo\b": "orujo",
        r"\b0[.,]4 ?o\b|\bsuave\b": "suave",
        r"\b1 ?o\b|\bintenso\b": "intenso",
    },
}
# Grupos binarios: si un lado lo declara y el otro no, tampoco son lo mismo
# ("leche sin lactosa" ≠ "leche"). En los demás grupos la ausencia es "no consta".
PRESENCE_GROUPS = frozenset({"jamon_extra", "pastilla", "filete", "cero", "liquido", "oliva_variedad", "casero", "crianza", "antical", "fiambre", "dulzor", "corteza", "braseado", "avena", "mini", "relleno", "alcohol", "linea", "ahumado", "alinado", "sabor", "lactosa", "gluten", "azucar", "cafeina", "integral", "ecologico", "sal", "calcio", "recambio",
                             "picante", "proteina", "atun_tipo", "cerdo_tipo"})


def plain(text: Optional[str]) -> str:
    """Minúsculas, sin tildes y con espacios simples."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("º", "o").replace("ª", "a")
    return re.sub(r"\s+", " ", text).strip()


def _num(value: str) -> float:
    return float(value.replace(",", "."))


@dataclass(frozen=True)
class Format:
    """Formato de venta: total en unidad base y número de envases."""

    base: str            # "kg" | "l" | "ud"
    total: float         # cantidad total en la unidad base
    pack: int = 1        # envases en el pack (1 si es suelto)
    source: str = "name"  # "name" | "price" (precio ÷ €/ud)

    def close_to(self, other: "Format", tolerance: float = 0.05) -> bool:
        if self.base != other.base or not self.total or not other.total:
            return False
        return abs(self.total - other.total) / max(self.total, other.total) <= tolerance


def _name_candidates(name: str) -> List[Format]:
    """Lecturas posibles del formato del nombre, la más probable primero.

    "3 latas 156 g" es ambiguo (156 g por lata o en total); se devuelven las
    dos y decide el precio ÷ €/ud en resolve_format.
    """
    text = _SUM.sub(lambda m: str(int(m[1]) + int(m[2])), plain(name))
    match = _PACK_SIZE.search(text)
    if match:
        count, size, unit = int(_num(match[1])), _num(match[2]), match[3]
        base, factor = UNITS[unit]
        return [Format(base, round(count * size * factor, 6), count)]
    sizes = [m for m in _SIZE.finditer(text) if UNITS[m[2]][0] in ("kg", "l")]
    match = sizes[-1] if sizes else _SIZE.search(text)
    pack = _PACK.search(text)
    count = int(pack[1] or pack[2]) if pack else 1
    if match:
        base, factor = UNITS[match[2]]
        size = _num(match[1]) * factor
        if base in ("ud", "lavado"):
            return [Format(base, size, int(size) if base == "ud" else 1)]
        candidates = [Format(base, round(size * count, 6), count)]
        if count > 1:
            candidates.append(Format(base, round(size, 6), count))
        return candidates
    if pack:
        return [Format("ud", float(count), count)]
    return []


def format_from_name(name: str) -> Optional[Format]:
    """Formato declarado en el nombre ("pack 6 x 1 L", "1,5L", "500 g")."""
    candidates = _name_candidates(name)
    return candidates[0] if candidates else None


def format_from_price(price: Optional[float], price_per_unit: Optional[float],
                      unit: Optional[str]) -> Optional[Format]:
    """Cantidad deducida de precio ÷ €/ud. Ruidosa por el redondeo a céntimos."""
    reference = reference_unit(unit)
    if not reference or not price or not price_per_unit or price_per_unit <= 0:
        return None
    base, factor = reference
    return Format(base, round(price / price_per_unit * factor, 4), 1, "price")


def resolve_format(name: str, price=None, price_per_unit=None, unit=None) -> Tuple[Optional[Format], bool]:
    """Formato del producto y si es fiable (nombre y precio coinciden o solo hay uno)."""
    candidates = _name_candidates(name)
    by_price = format_from_price(price, price_per_unit, unit)
    by_name = candidates[0] if candidates else None
    if by_price:
        for candidate in candidates:
            if candidate.close_to(by_price, tolerance=0.08):
                return candidate, True
    if by_name and by_price:
        if by_name.base == by_price.base:
            # Tolerancia amplia: un €/ud redondeado a céntimos en envases pequeños
            # desvía varios puntos. Si cuadran, gana el nombre (es exacto).
            return by_name, by_name.close_to(by_price, tolerance=0.08)
        return by_name, False
    return (by_name or by_price), bool(by_name or by_price)


# Cosas que se cuentan: "25 bolsitas" es cantidad, no tono.
_COUNTED = r"(bolsitas?|sobres?|capsulas?|pastillas?|toallitas?|rollos?|piezas?|filtros?|lavados?|uds?|unidades|pa[nñ]ales)"
_TONE = re.compile(
    r"\bn[o°]\.? ?(\d+(?:[.,]\d+)?)\b|(?<=[a-z]{3})(\d{2,3})\b(?!\s*(?:%|" + _UNIT[1:-1] + r")\b)"
    r"|(?<![\d.,x/+])\b(\d{2,3}(?:[.,]\d{1,2})?|\d[.,]\d{1,2})\b"
    r"(?!\s*(?:%|\+|/|(?:x|" + _UNIT[1:-1] + r"|" + _COUNTED + r")\b))"
)


def _tone_key(value: str) -> str:
    """Nº2 = 02 = 002, 7.0 = 7, 2.10 = 2.1."""
    return f"{float(value.replace(',', '.')):g}"


def tones(name: str) -> FrozenSet[str]:
    """Números de tono o referencia ("Nº5", "Plump 110", "Tinte 6.15"), sin cantidades ni %."""
    text = plain(name)
    found = set()
    for m in _TONE.finditer(text):
        found.add(_tone_key(m[1] or m[2] or m[3]))
    return frozenset(found)


_FLAVOUR = re.compile(r"\b(fresas?|platanos?|arandanos?|naranjas?|limon|limones|manzanas?|melocoton|frambuesas?"
                      r"|mango|pina|coco|avellanas?|almendras?|vainilla|pistachos?|cerezas?|uvas?|peras?|kiwi"
                      r"|maracuya|caramelo|menta|frutos rojos|frutos del bosque|tropical|multifrutas?|sandia|melon|lima"
                      r"|mandarina|pomelo|granada|cherry|strawberry)\b")
_FLAVOUR_KEY = {"fresas": "fresa", "platanos": "platano", "arandanos": "arandano", "naranjas": "naranja",
                "limones": "limon", "manzanas": "manzana", "frambuesas": "frambuesa", "avellanas": "avellana",
                "almendras": "almendra", "pistachos": "pistacho", "cerezas": "cereza", "uvas": "uva",
                "peras": "pera", "cherry": "cereza", "strawberry": "fresa", "multifruta": "multifrutas", "frutos del bosque": "frutos rojos"}


def variants(name: str) -> Dict[str, str]:
    """Variante declarada en el nombre, por grupo (el primer valor que case)."""
    text = plain(name)
    found: Dict[str, str] = {}
    for group, patterns in VARIANT_GROUPS.items():
        if group == "aceite_oliva" and "oliva" not in text:
            continue  # "virgen extra" de coco o de alcachofa no es una categoría de aceite
        for pattern, value in patterns.items():
            if re.search(pattern, text):
                found[group] = value
                break
    # Sabores: el conjunto declarado debe coincidir (fresa ≠ fresa y plátano,
    # Danacol natural ≠ fresa). Chocolate y cacao no cuentan: son la base de
    # muchos productos.
    flavours = sorted({_FLAVOUR_KEY.get(m, m) for m in _FLAVOUR.findall(text)})
    if flavours:
        found["sabor"] = "+".join(flavours)
    # Años de crianza (ron 3 años ≠ ron añejo; whisky 12 años ≠ 18).
    years = re.search(r"\b(\d{1,2}) anos\b", text)
    if years:
        found["anos"] = years[1]
    # % de cacao: 55 % y 85 % no se sustituyen. Grupo de valor: si un lado no
    # lo dice, no consta.
    # Porcentaje que define el producto: cacao 55/72/85 %, pavo 93/95 %,
    # integral 50/100 %. Grupo de valor: si un lado no lo dice, no consta.
    pct = re.search(r"(?<![\d+])\b([1-9]\d{1,2}) ?%(?! ?(?:mg|materia grasa|menos|mas|azucar|gratis|extra|de regalo))", text)
    if pct:
        found["porcentaje"] = pct[1]
    # "0 %" / "00 %" / "0% 0%": versión sin azúcar o desnatada, otro producto.
    if (re.search(r"(?<![\d.,])\b0{1,2} ?%(?! ?(m\.? ?g|materia grasa))", text)
            and "azucar" not in text and "grasa" not in found):
        found["cero"] = "si"
    # Talla (pañales, compresas): T4 ≠ T5.
    size = re.search(r"\btalla ?(\d|xs|s|m|l|xl|g|p)\b|\bt ?(\d)\b(?! ?(?:ud|u)\b)", text)
    if size:
        found["talla"] = size[1] or size[2]
    # Fresco frente a conserva (alcachofa a granel / corazones en tarro).
    if re.search(r"\b(latas?|frascos?|tarros?|conservas?|en aceite|al natural|en almibar)\b", text):
        found["presentacion"] = "conserva"
    elif re.search(r"\b(fresc[oa]s?|granel|bandeja|manojo)\b", text):
        found["presentacion"] = "fresco"
    # "Sabor fresa" (aroma) frente a "con fresa" (trozos): otro producto.
    if re.search(r"\bsabor\b", text):
        found["forma_sabor"] = "sabor"
    elif re.search(r"\bcon (trozos|" + _FLAVOUR.pattern[3:-3] + r")\b", text):
        found["forma_sabor"] = "con"
    # Compresas con o sin alas ("alas de pollo" no cuenta).
    if "compresa" in text:
        found["alas"] = "sin" if re.search(r"\bsin alas\b", text) else (
            "con" if re.search(r"\balas\b", text) else None)
        if found["alas"] is None:
            del found["alas"]
    # Tueste del café: mezcla (50/50) ≠ natural ≠ torrefacto.
    if re.search(r"\bcafe\b", text):
        roast = re.search(r"\b(50 ?/ ?50|mezcla|natural|torrefacto)\b", text)
        if roast:
            found["tueste"] = "mezcla" if roast[1] in ("mezcla",) or "/" in roast[1] else roast[1]
    # Capas (pañuelos, papel): 3 capas ≠ 4 capas.
    layers = re.search(r"\b(\d) capas\b", text)
    if layers:
        found["capas"] = layers[1]
    # Edad en cosmética: Expert 45+ ≠ 55+.
    age = re.search(r"\b([2-7]\d) ?\+", text)
    if age:
        found["edad"] = age[1]
    # "Gallina Blanca" no es vino blanco: el color solo cuenta en vinos.
    if "vino_color" in found and not re.search(r"\b(vinos?|cava|sangria|lambrusco|verdejo|albarino|rioja|ribera)\b", text):
        del found["vino_color"]
    return found


def variant_conflicts(a: Dict[str, str], b: Dict[str, str]) -> FrozenSet[str]:
    """Grupos en los que dos productos declaran variantes incompatibles."""
    conflicts = set()
    for group in set(a) | set(b):
        if group in a and group in b:
            if a[group] != b[group]:
                conflicts.add(group)
        elif group in PRESENCE_GROUPS:
            conflicts.add(group)
    return frozenset(conflicts)


# Palabras que no dicen qué es el producto: envase, conectores, cantidades.
STOPWORDS = frozenset("""
de del la las el los y con sin en al a para por e o u x
brik brick botella botellin lata latas pack paquete bote tarro bolsa caja bandeja malla
unidad unidades ud uds u g gr kg ml cl l lt litro litros aprox granel formato
refresco bebida lactea original peso aproximado manojo doypack frasco set d
""".split())


def core_tokens(name: str, brand: Optional[str] = None) -> FrozenSet[str]:
    """Palabras que describen el producto, sin marca, envase ni cantidades."""
    text = re.sub(r"[^a-z0-9 ]+", " ", plain(name)).replace("zero azucar zero cafeina", "zero zero")
    brand_words = set(plain(brand).split()) if brand else set()
    words = set()
    for word in text.split():
        if word in STOPWORDS or word in brand_words or any(c.isdigit() for c in word):
            continue
        # Plural simple: "aceitunas" ≈ "aceituna", "yogures" ≈ "yogur".
        if len(word) > 4 and word.endswith("es") and word[-3] in "rlnd":
            word = word[:-2]
        elif len(word) > 3 and word.endswith("s"):
            word = word[:-1]
        # "extracrujientes" = "extra crujientes"
        if word.startswith("extra") and len(word) > 8:
            words.add("extra")
            word = word[5:]
        words.add(word)
    return frozenset(words)


def token_jaccard(a: FrozenSet[str], b: FrozenSet[str]) -> float:
    """Jaccard: penaliza las palabras que solo tiene un lado (sabor, variedad).
    Dos nombres que son solo la marca ("Refresco Coca-Cola") son iguales."""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def token_overlap(a: FrozenSet[str], b: FrozenSet[str]) -> float:
    """Solapamiento sobre el conjunto menor (1.0 si uno contiene al otro)."""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


@dataclass(frozen=True)
class Attributes:
    """Lo que el emparejado compara de cada producto."""

    format: Optional[Format]
    format_reliable: bool
    variants: Dict[str, str] = field(default_factory=dict)
    ean: Optional[str] = None
    tokens: FrozenSet[str] = frozenset()
    tones: FrozenSet[str] = frozenset()


def extract(name: str, price=None, price_per_unit=None, unit=None,
            source_metadata: Optional[dict] = None, brand: Optional[str] = None) -> Attributes:
    fmt, reliable = resolve_format(name, price, price_per_unit, unit)
    ean = (source_metadata or {}).get("ean")
    ean = re.sub(r"\D", "", str(ean)) if ean else None
    return Attributes(fmt, reliable, variants(name), ean or None, core_tokens(name, brand), tones(name))
