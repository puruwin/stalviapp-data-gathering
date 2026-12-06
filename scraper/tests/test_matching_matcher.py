"""Tests del emparejado entre cadenas (F7): veredictos y agrupado."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from matching.attributes import extract  # noqa: E402
from matching.brands import BrandIndex  # noqa: E402
from matching.matcher import EQUIVALENTE, IDENTICO, Item, build_groups, judge  # noqa: E402

BRANDS = BrandIndex.build([
    ("consum", "ASTURIANA"), ("dia", "Asturiana"), ("masymas", "Asturiana"),
    ("consum", "PULEVA"), ("dia", "Puleva"), ("aldi", "MILSANI"), ("consum", "CONSUM"),
    ("hiperber", "ALTEZA"), ("masymas", "Alteza"),
])
CAT = "lacteos.leche"


def item(pid, market, name, brand=None, price=None, ppu=None, unit=None, ean=None, cat=CAT):
    resolved = BRANDS.resolve(market, brand, name)
    return Item(pid, market, name, cat, resolved, BRANDS.is_own_label(resolved, market),
                extract(name, price, ppu, unit, {"ean": ean}, resolved))


ASTURIANA_MERCA = item("m1", "mercadona", "Leche desnatada Asturiana", None, 1.13, 1.13, "L")
ASTURIANA_DIA = item("d1", "dia", "Leche desnatada Asturiana 1 L", "Asturiana", 1.13, 1.13, "l")
ASTURIANA_DIA_6 = item("d2", "dia", "Leche desnatada Asturiana pack 6 x 1 L", "Asturiana", 6.78, 1.13, "l")
HACENDADO = item("m2", "mercadona", "Leche desnatada Hacendado", None, 0.81, 0.81, "L")
MILSANI = item("a1", "aldi", "Leche desnatada", "MILSANI", 0.81, 0.81, "l")
MILSANI_ENTERA = item("a2", "aldi", "Leche entera", "MILSANI", 0.96, 0.96, "l")
MILSANI_SL = item("a3", "aldi", "Leche desnatada sin lactosa", "MILSANI", 0.91, 0.91, "l")
PULEVA_CONSUM = item("c1", "consum", "Leche Desnatada Brik 1 L", "PULEVA", 0.95, 0.95, "l")
ALTEZA_H = item("h1", "hiperber", "Leche Desnatada Brik 1L", "ALTEZA", 0.86, 0.86, "kg", ean="8480024831101")
ALTEZA_M = item("s1", "masymas", "Leche Desnatada, Brick 1 L", "Alteza", 0.81, 0.81, "l", ean="8480024831101")


def test_ean_es_identico_aunque_la_unidad_este_mal():
    assert judge(ALTEZA_H, ALTEZA_M, 0.5).tier == IDENTICO


def test_misma_marca_y_formato_es_identico():
    assert judge(ASTURIANA_MERCA, ASTURIANA_DIA, 0.9).tier == IDENTICO


def test_misma_marca_otro_formato_es_equivalente():
    assert judge(ASTURIANA_MERCA, ASTURIANA_DIA_6, 0.9).tier == EQUIVALENTE


def test_marcas_blancas_son_equivalentes():
    assert judge(HACENDADO, MILSANI, 0.9).tier == EQUIVALENTE


def test_variante_veta():
    assert judge(HACENDADO, MILSANI_ENTERA, 0.95).tier is None
    assert judge(HACENDADO, MILSANI_SL, 0.95).tier is None


def test_marcas_de_fabricante_distintas_no_son_equivalentes():
    assert judge(ASTURIANA_DIA, PULEVA_CONSUM, 0.95).tier is None
    # Ni marca de fabricante frente a marca blanca.
    assert judge(ASTURIANA_DIA, MILSANI, 0.95).tier is None


def test_sin_marca_es_generico():
    a = item("f1", "mercadona", "Plátano de Canarias", None, 2.1, 2.1, "kg", cat="frutas.platanos")
    b = item("f2", "dia", "Plátano de Canarias granel 1 Kg aprox.", None, 2.3, 2.3, "kg", cat="frutas.platanos")
    assert judge(a, b, 0.92).tier == EQUIVALENTE


def test_otra_categoria_no_empareja():
    otro = item("x", "dia", "Chocolate con leche y almendras enteras", "Dia", cat="dulces.chocolate")
    assert judge(MILSANI_ENTERA, otro, 0.9).tier is None


def test_grupo_identico_uno_por_cadena():
    items = {i.id: i for i in (ASTURIANA_MERCA, ASTURIANA_DIA, ASTURIANA_DIA_6)}
    groups = build_groups(items, [("m1", "d1", 0.95), ("m1", "d2", 0.94)], IDENTICO)
    assert [g.members for g in groups] == [["d1", "m1"]]


def test_grupo_equivalente_enlace_completo():
    # Hacendado ≈ Milsani y Milsani ≈ Milsani sin lactosa (coseno alto), pero
    # la variante veta Hacendado ↔ sin lactosa: no se encadena.
    items = {i.id: i for i in (HACENDADO, MILSANI, MILSANI_SL, ALTEZA_H)}
    edges = [("m2", "a1", 0.96), ("a1", "a3", 0.97), ("m2", "h1", 0.93), ("a1", "h1", 0.92),
             ("m2", "a3", 0.91), ("h1", "a3", 0.9)]
    groups = build_groups(items, edges, EQUIVALENTE)
    assert [g.members for g in groups] == [["a1", "h1", "m2"]]


def test_misma_familia_basta_para_el_mismo_articulo_pero_no_para_sustituto():
    batido = item("x1", "dia", "Batido al cacao Asturiana 1 L", "Asturiana", 1.5, 1.5, "l", cat="lacteos.batidos")
    leche = item("x2", "consum", "Leche desnatada Asturiana 1 L", "ASTURIANA", 1.13, 1.13, "l")
    # Misma familia y marca, coseno alto: el nombre no comparte el tipo.
    assert judge(batido, leche, 0.9).reason == "nombre"
    # Familia sola (cadena que no detalla): el mismo artículo sí empareja.
    solo_familia = item("x3", "hiperber", "Leche desnatada Asturiana 1L", "ASTURIANA", 1.06, 1.06, "l", cat="lacteos")
    assert judge(solo_familia, leche, 0.95).tier == IDENTICO
    # Sustituto de marca blanca con hojas distintas: no.
    milsani_batido = item("x4", "aldi", "Batido de cacao", "MILSANI", 0.9, 0.9, "l", cat="lacteos.batidos")
    assert judge(milsani_batido, HACENDADO, 0.9).tier is None


def test_tokens_de_nombre():
    from matching.attributes import core_tokens
    assert core_tokens("Leche Desnatada, Brick 1 L", "Alteza") == {"leche", "desnatada"}
    assert core_tokens("Leche desnatada Hacendado", "hacendado") == {"leche", "desnatada"}
    assert core_tokens("Aceitunas rellenas de anchoa 3 x 50 g") == {"aceituna", "rellena", "anchoa"}


def test_veto_de_usuario_separa_el_par():
    items = {i.id: i for i in (HACENDADO, MILSANI)}
    assert build_groups(items, [("m2", "a1", 0.96)], EQUIVALENTE)
    assert build_groups(items, [("m2", "a1", 0.96)], EQUIVALENTE, {frozenset(("m2", "a1"))}) == []


def test_sabor_o_variedad_distinta_no_es_equivalente():
    a = item("v1", "consum", "Vino blanco de mesa 1 L", "CONSUM", 1.9, 1.9, "l", cat="alcohol.vino_blanco")
    b = item("v2", "masymas", "Vino blanco Albariño 750 ml", "Alteza", 7.4, 9.87, "l", cat="alcohol.vino_blanco")
    assert judge(a, b, 0.9).tier is None
