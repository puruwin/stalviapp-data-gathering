"""Tests del parser de atributos para el emparejado (F7)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from matching.attributes import (
    extract, format_from_name, format_from_price, resolve_format, variant_conflicts, variants,
)


@pytest.mark.parametrize("name, base, total, pack", [
    ("Leche semidesnatada Dia Láctea pack 6 x 1 L", "l", 6.0, 6),
    ("Agua Mineral Natural Botella 1,5L", "l", 1.5, 1),
    ("Yogur natural 4 x 125 g", "kg", 0.5, 4),
    ("Cerveza lata 33 cl pack 12", "l", 3.96, 12),
    ("Huevos camperos 12 uds", "ud", 12.0, 12),
    ("Atún claro en aceite de oliva pack 3 x 80 g", "kg", 0.24, 3),
    ("Arroz redondo 1 kg", "kg", 1.0, 1),
    ("Pechuga de Pollo Loncha Fina 180G", "kg", 0.18, 1),
    ("Vino Tinto Reserva Cariñena 750ML", "l", 0.75, 1),
    ("Café Cápsula Espresso Colombia 20UD", "ud", 20.0, 20),
    ("Detergente 42Lv", "lavado", 42.0, 1),
    ("Suavizante concentrado 80 Lavados", "lavado", 80.0, 1),
    ("Atún Claro Al Natural, 3 Latas 156 g", "kg", 0.468, 3),
    ("Leche Desnatada Botella 1,50 L", "l", 1.5, 1),
])
def test_formato_desde_nombre(name, base, total, pack):
    fmt = format_from_name(name)
    assert (fmt.base, pack) == (base, fmt.pack)
    assert fmt.total == pytest.approx(total)


def test_sin_formato_en_nombre():
    assert format_from_name("Leche entera Hacendado") is None


def test_formato_desde_precio_y_docena():
    assert format_from_price(5.34, 0.89, "L").total == pytest.approx(6.0)
    assert format_from_price(2.4, 2.4, "docena").total == pytest.approx(12.0)
    assert format_from_price(1.0, None, "kg") is None
    # Unidades de €/ud tal como llegan de cada cadena.
    assert format_from_price(3.65, 0.61, "100 ml.").total == pytest.approx(0.598, abs=0.01)
    assert format_from_price(1.39, 0.556, "100 Gr").total == pytest.approx(0.25)
    assert format_from_price(5.34, 0.89, "L").base == "l"
    assert format_from_price(3.80, 3.80, "1 U").total == pytest.approx(1.0)
    assert format_from_price(1.90, 0.02375, "lv").total == pytest.approx(80.0)
    assert format_from_price(2.4, 2.4, "1 Dc").total == pytest.approx(12.0)
    # Consum "1 Do" = dosis: Fairy 35 dosis a 0,41 €/dosis.
    assert format_from_price(14.45, 0.4129, "1 Do").total == pytest.approx(35.0, abs=0.1)
    assert format_from_name("Fairy Máquina 35 Do").total == 35.0
    # Hiperber: sin unidad o €/ud a 0 → no se deduce nada.
    assert format_from_price(13.95, 13.95, None) is None
    assert format_from_price(1.5, 0.0, "l") is None


def test_resolver_formato_marca_discrepancia():
    fmt, fiable = resolve_format("Leche entera 1 L", 5.34, 0.89, "l")
    assert fmt.total == 1.0 and not fiable
    fmt, fiable = resolve_format("Leche entera pack 6 x 1 L", 5.34, 0.89, "l")
    assert fiable
    # "3 latas 156 g": el €/ud dice que 156 g es el total.
    fmt, fiable = resolve_format("Atún Claro, 3 Latas 156 g", 3.49, 22.37, "kg")
    assert fmt.total == pytest.approx(0.156) and fmt.pack == 3 and fiable
    fmt, fiable = resolve_format("Leche entera Hacendado", 0.89, 0.89, "L")
    assert fmt.source == "price" and fiable


def test_variantes():
    assert variants("Leche semidesnatada sin lactosa")["grasa"] == "semidesnatada"
    assert variants("Leche Semi-desnatada")["grasa"] == "semidesnatada"
    assert variants("Leche desnatada")["grasa"] == "desnatada"
    assert variants("Aceite de oliva virgen extra")["aceite_oliva"] == "virgen_extra"
    assert variants("Aceite Oliva 0,4º Suave")["aceite_oliva"] == "suave"
    assert variants("Aceite de Oliva 1º Intenso")["aceite_oliva"] == "intenso"
    assert "aceite_oliva" not in variants("Aceite de oliva 1 L")
    assert variants("Café molido descafeinado")["cafeina"] == "sin"
    assert variants("Coca-Cola Zero")["azucar"] == "sin"
    assert variants("Barrita Corny Protein")["proteina"] == "si"
    assert "atun_tipo" not in variants("Ventresca de merluza Pescanova")
    assert variants("Ventresca de atún claro")["atun_tipo"] == "ventresca"


def test_conflictos_de_variante():
    entera, desnatada = variants("Leche entera"), variants("Leche desnatada")
    assert variant_conflicts(entera, desnatada) == {"grasa"}
    # Presencia: "sin lactosa" frente a leche normal es otro producto.
    assert "lactosa" in variant_conflicts(variants("Leche entera sin lactosa"), entera)
    # Grupo no binario sin declarar en un lado: no consta, no veta.
    assert variant_conflicts(variants("Leche Hacendado"), entera) == frozenset()


def test_extract_ean():
    attrs = extract("Agua 1,5L", 0.5, 0.33, "l", {"ean": " 8410128000011 "})
    assert attrs.ean == "8410128000011"
    assert extract("Agua 1,5L").ean is None


# --- Marcas -------------------------------------------------------------------

from matching.brands import BrandIndex, normalize_brand  # noqa: E402

ROWS = [
    ("consum", "ASTURIANA"), ("masymas", "Asturiana"), ("dia", "Asturiana"),
    ("consum", "CONSUM"), ("hiperber", "ALTEZA"), ("masymas", "Alteza"),
    ("aldi", "MILSANI"), ("dia", "Dia Láctea"), ("consum", "PULEVA"), ("dia", "Puleva"),
    ("consum", "VARIOS"),
]


def test_marca_normalizada():
    assert normalize_brand("L'OR") == "l'or"
    assert normalize_brand("Varios") is None


def test_marca_propia_por_datos():
    index = BrandIndex.build(ROWS)
    assert index.is_own_label("Milsani", "aldi")
    assert index.is_own_label("ALTEZA", "hiperber")  # Hiperber y Masymas = un grupo
    assert index.is_own_label("Hacendado", "mercadona")
    assert index.is_own_label("Dia Láctea", "dia")
    assert not index.is_own_label("Asturiana", "consum")
    # Marca que solo vende una cadena pero no es suya (bodega pequeña).
    assert not BrandIndex.build(ROWS + [("consum", "Roixela")]).is_own_label("Roixela", "consum")


def test_marca_desde_nombre_mercadona():
    index = BrandIndex.build(ROWS)
    assert index.resolve("mercadona", None, "Leche semidesnatada Asturiana") == "asturiana"
    assert index.resolve("mercadona", None, "Leche desnatada Hacendado") == "hacendado"
    assert index.resolve("mercadona", None, "Coles de bruselas") is None
    assert index.resolve("dia", "Dia Láctea", "Leche entera") == "dia lactea"


def test_mapeador_no_casa_subcadenas():
    """Bug de F2: "Té" casaba como subcadena con "detergente" (cafe.te)."""
    from scrapers.categories.mapper import CategoryMapper
    from scrapers.models import Category
    mapper = CategoryMapper("pruebas")  # _infer_category no escribe nada
    for name, parent in (("Detergente líquido", "Limpieza"), ("Chorizo y salchichón", "Charcutería")):
        master, _, _ = mapper._infer_category(Category("1", name, parent, ""))
        assert master != "cafe.te"


def test_tonos():
    from matching.attributes import tones
    assert tones("Lifter Plump&Glow 110 Labial") == {"110"}
    assert tones("Tinte Color Sensation 6.15") == {"6.15"}
    assert tones("Tinte 6.35") != tones("Tinte 6.15")
    assert tones("Lifter Gloss Plump nº5 Rellenador") == {"5"}
    assert tones("Leche entera 1 L") == frozenset()
    assert tones("Yogur 4 x 125 g") == frozenset()
    assert tones("Chocolate negro 70% 100 g") == frozenset()
    assert tones("Pan de molde 460G") == frozenset()
    assert tones("Garnier Olia 7.0") == tones("Olia Nº7 Rubio") == {"7"}
    assert tones("Lifter Lipstick 004") == {"4"}
    assert tones("Color Sensation 2.10") == {"2.1"}
    assert tones("Finish Quantum 34+34") == frozenset()
    assert tones("Té verde 25 bolsitas") == frozenset()
    assert tones("Palette 1/00") == frozenset()


def test_variantes_abreviadas():
    from matching.attributes import variants
    assert variants("Choco Chocoprotein 200 g")["proteina"] == "si"
    assert variants("Café Descafein. 250 g")["cafeina"] == "sin"
    assert variants("Coca-Cola Zero Zero 33 cl")["cafeina"] == "sin"


def test_cacao_y_aceite_virgen():
    from matching.attributes import variant_conflicts, variants
    assert variant_conflicts(variants("Chocolate negro 55% 150 g"), variants("Chocolate negro 72% 100 g"))
    assert not variant_conflicts(variants("Chocolate negro 72%"), variants("Chocolate negro extrafino"))
    assert "aceite_oliva" not in variants("Aceite de coco virgen extra")
    assert variants("Yogur Yopro fresa")["proteina"] == "si"


def test_unidades_de_regalo_se_suman():
    from matching.attributes import format_from_name
    assert format_from_name("Fairy Cápsulas Lavavajillas 18+11UD").total == 29


def test_tono_pegado_al_nombre():
    from matching.attributes import tones
    assert tones("Lifter129 Plump&Glow") == {"129"}
    assert tones("Lifter Plump&Glow 110") == {"110"}


def test_variantes_ronda_12():
    from matching.attributes import variant_conflicts, variants
    assert variant_conflicts(variants("Cerveza Radler sin alcohol 33 cl"), variants("Cerveza 0,0% lata 330 ml"))
    assert variant_conflicts(variants("Ron añejo cubano 3 años"), variants("Ron añejo cubano 7 años"))
    assert variants("Cerveza Tostada 0,0,0")["alcohol"] == "sin"
    assert variants("Postre proteico natillas")["proteina"] == "si"
    assert variants("Ambientador recipiente + recambio")["recambio"] == "aparato"
    assert not variant_conflicts(variants("Vino rosado aguja espumoso"), variants("Vino rosado espumoso"))
    assert variant_conflicts(variants("Aceitunas negras c/hueso"), variants("Aceitunas negras s/hueso"))


def test_variantes_ronda_13():
    from matching.attributes import variant_conflicts, variants
    assert variant_conflicts(variants("Pistachos tostados sin cáscara 100 g"), variants("Pistacho tostado con cáscara"))
    assert variants("Jamón cocido extra reducido sal")["sal"] == "baja"
    assert variant_conflicts(variants("Aceitunas negras hueso 185 g"), variants("Aceitunas negras sin hueso"))
    assert variant_conflicts(variants("Vino blanco semi dulce Rioja"), variants("Vino blanco Rioja"))
    assert variant_conflicts(variants("Fiambre pechuga de pavo"), variants("Pechuga de pavo lonchas"))


def test_variantes_ronda_17():
    from matching.attributes import variant_conflicts, variants
    assert variant_conflicts(variants("Mermelada de fresa 0%"), variants("Mermelada de fresa"))
    assert variant_conflicts(variants("Pechuga de pavo 93%"), variants("Pechuga de pavo 95%"))
    assert variant_conflicts(variants("Crema Expert 45+"), variants("Crema Expert 55+"))
    assert "vino_color" not in variants("Caldo de pollo Gallina Blanca")
    assert variants("Vino blanco Rioja")["vino_color"] == "blanco"
    assert variants("Leche 0% MG")["grasa"] == "desnatada"
    assert "cero" not in variants("Leche 0% MG")
    assert variant_conflicts(variants("Cerveza Artesana IPA"), variants("Cerveza Artesana"))


def test_variantes_ronda_18():
    from matching.attributes import variant_conflicts, variants
    assert variant_conflicts(variants("Yogur griego sabor fresa"), variants("Yogur griego con fresa"))
    assert variant_conflicts(variants("Pañal talla 4"), variants("Pañales T5"))
    assert variant_conflicts(variants("Tortilla mini con cebolla"), variants("Tortilla mini sin cebolla"))
    assert variant_conflicts(variants("Caldo de pescado 12 pastillas"), variants("Caldo de pescado brik 1 L"))


def test_variantes_ronda_19():
    from matching.attributes import variant_conflicts, variants
    assert variant_conflicts(variants("Champiñón laminado lata 185 g"), variants("Champiñón laminado bandeja 250 g"))
    assert not variant_conflicts(variants("Champiñón laminado lata"), variants("Champiñón laminado"))
    assert variant_conflicts(variants("Guantes nitrilo talla M"), variants("Guantes nitrilo talla G"))
    assert "pastilla" not in variants("Chocolate con leche tableta 100 g")


def test_variantes_ronda_20():
    from matching.attributes import variant_conflicts, variants
    assert variant_conflicts(variants("Compresas Cottonlike con alas"), variants("Compresas Cottonlike sin alas"))
    assert "alas" not in variants("Alas de pollo 500 g")
    assert variant_conflicts(variants("Café molido mezcla 250 g"), variants("Café molido natural 250 g"))
    assert "tueste" not in variants("Yogur natural")
    assert variant_conflicts(variants("Pañuelos 3 capas"), variants("Pañuelos 4 capas"))
    assert variant_conflicts(variants("Pesto Rosso Gallo"), variants("Pesto Gallo"))
