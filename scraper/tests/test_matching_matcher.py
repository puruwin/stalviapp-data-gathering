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


def test_misma_marca_otro_formato_es_identico():
    # David (2026-12-06): el tamaño no separa; se compara por €/kg-l.
    assert judge(ASTURIANA_MERCA, ASTURIANA_DIA_6, 0.9).tier == IDENTICO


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


def test_grupo_identico_junta_los_formatos_de_una_cadena():
    items = {i.id: i for i in (ASTURIANA_MERCA, ASTURIANA_DIA, ASTURIANA_DIA_6, MILSANI)}
    edges = [("m1", "d1", 0.95), ("m1", "d2", 0.94), ("d1", "d2", 0.96), ("m1", "a1", 0.93)]
    groups = build_groups(items, edges, IDENTICO)
    assert [sorted(g.members) for g in groups] == [["d1", "d2", "m1"]]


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


def test_par_confirmado_por_usuario_entra_sin_arista():
    # Una pareja que el juez rechaza (marca de fabricante distinta) y sin arista
    # candidata: el "es lo mismo" del usuario la junta igualmente.
    items = {i.id: i for i in (PULEVA_CONSUM, ASTURIANA_DIA)}
    assert build_groups(items, [], EQUIVALENTE) == []
    groups = build_groups(items, [], EQUIVALENTE, forced={frozenset(("c1", "d1"))})
    assert [g.members for g in groups] == [["c1", "d1"]]


def test_par_confirmado_no_rompe_el_enlace_completo_ni_gana_al_veto():
    items = {i.id: i for i in (HACENDADO, MILSANI, MILSANI_ENTERA)}
    pair = frozenset(("m2", "a2"))
    # Veto y confirmación del mismo par: gana el veto.
    assert build_groups(items, [], EQUIVALENTE, {pair}, {pair}) == []
    # Hacendado desnatada = Milsani desnatada (juez) y = Milsani entera (usuario),
    # pero desnatada y entera no casan: no van los tres juntos.
    groups = build_groups(items, [("m2", "a1", 0.96)], EQUIVALENTE, forced={pair})
    assert all(len(g.members) == 2 for g in groups)
    assert ["a2", "m2"] in [g.members for g in groups]


def test_sabor_o_variedad_distinta_no_es_equivalente():
    a = item("v1", "consum", "Vino blanco de mesa 1 L", "CONSUM", 1.9, 1.9, "l", cat="alcohol.vino_blanco")
    b = item("v2", "masymas", "Vino blanco Albariño 750 ml", "Alteza", 7.4, 9.87, "l", cat="alcohol.vino_blanco")
    assert judge(a, b, 0.9).tier is None


def test_ean_contradictorio_no_es_identico():
    a = item("e1", "consum", "Gel Sanex Zero Hidratante 600 ml", "SANEX", 3.5, 5.83, "l", ean="8718951000000")
    b = item("e2", "hiperber", "Gel Sanex Dermoprotector 550ML", "SANEX", 3.3, 6.0, "l", ean="8718951000000")
    assert judge(a, b, 0.9).reason.startswith("ean contradictorio")
    c = item("e3", "masymas", "Ambientador Recambio Ropa Limpia 250 ml", "Atmosphere", ean="8400000000001")
    d = item("e4", "consum", "Ambientador Recambio Ropa Limpia 250 ml", "Fraganzza", ean="8400000000001")
    assert judge(c, d, 0.99).tier is None


def test_misma_marca_otra_variante_no_es_identico():
    a = item("w1", "consum", "Champú Elvive Dream Long 370 ml", "ELVIVE", 3.5, 9.46, "l", cat="higiene.champu")
    b = item("w2", "dia", "Champú Elvive Dream Liso 370 ml", "Elvive", 3.5, 9.46, "l", cat="higiene.champu")
    assert judge(a, b, 0.95).tier is None
    tinto = item("w3", "consum", "Vino Campo Viejo tinto 750 ml", "CAMPO VIEJO", cat="alcohol.vino_tinto")
    blanco = item("w4", "dia", "Vino Campo Viejo blanco semidulce 75 cl", "Campo Viejo", cat="alcohol.vino_tinto")
    assert judge(tinto, blanco, 0.95).tier is None


def test_mismo_sabor_con_otro_extra_no_es_equivalente():
    a = item("k1", "consum", "Chocolate Milka con leche 250 g", "MILKA", 3.5, 14, "kg", cat="dulces.chocolates")
    b = item("k2", "dia", "Chocolate Milka con leche y almendras 100 g", "Milka", 1.5, 15, "kg", cat="dulces.chocolates")
    assert judge(a, b, 0.95).tier is None


def test_ean_tolera_grafias_unidades_y_promociones():
    a = item("g1", "masymas", "Queso Mezcla Semicurado Lonchas 200 g", "Garcia Baquero", ean="8410000000011")
    b = item("g2", "consum", "Queso Mezcla Semi Lonchas 200 g", "G BAQUERO", ean="8410000000011")
    assert judge(a, b, 0.8).tier == IDENTICO
    c = item("g3", "hiperber", "Actimel Natural 12UD", "DANONE", ean="8410000000028")
    d = item("g4", "consum", "Actimel Natural 12x100 g", "DANONE", ean="8410000000028")
    assert judge(c, d, 0.8).tier == IDENTICO
    e = item("g5", "consum", "Detergente Polvo 30+6 lavados", "ARIEL", ean="8410000000035")
    f = item("g6", "masymas", "Detergente Polvo 30 Lavados", "Ariel", ean="8410000000035")
    assert judge(e, f, 0.8).tier == IDENTICO


def test_ean_con_variante_distinta_no_es_identico():
    a = item("o1", "hiperber", "Bebida de Avena 1L", "ALTEZA", ean="8480024000001")
    b = item("o2", "masymas", "Bebida de Avena con Calcio, Brick 1 L", "Alteza", ean="8480024000001")
    assert judge(a, b, 0.95).tier != IDENTICO


def test_fabricante_y_marca_con_el_mismo_ean():
    a = item("z1", "hiperber", "Galleta Oreo Golden 154G", "LU", ean="7622300000001")
    b = item("z2", "masymas", "Galletas Cacao Rellenas Golden 154 g", "Oreo", ean="7622300000001")
    assert judge(a, b, 0.8).tier == IDENTICO


def test_ean_con_variante_en_un_solo_lado_es_identico():
    a = item("z3", "hiperber", "Danacol Lima Limón 6UD", "DANONE", ean="8480000000002")
    b = item("z4", "masymas", "Danacol Lima Limón 0% Azúcares Añadidos P-6", "Danacol", ean="8480000000002")
    assert judge(a, b, 0.8).tier == IDENTICO


def test_ventresca_no_es_atun_claro():
    a = item("t1", "consum", "Atún claro en aceite de oliva 3x80 g", "CONSUM", cat="conservas.atun")
    b = item("t2", "mercadona", "Ventresca de atún claro en aceite de oliva Hacendado", None, cat="conservas.atun")
    assert judge(a, b, 0.95).tier is None


def test_marca_abreviada_por_inicial_con_el_mismo_ean():
    a = item("y1", "hiperber", "Cerveza Estrella Galicia 33cl", "E GALICIA", ean="8412598000001")
    b = item("y2", "consum", "Cerveza Especial Lata 33 cl", "ESTRELLA GALICIA", ean="8412598000001")
    assert judge(a, b, 0.86).tier == IDENTICO


def test_ean_con_nombres_sin_relacion_no_es_identico():
    a = item("y3", "consum", "Mayonesa Chili 250 ml", "HELLMANN'S", ean="8720182000001")
    b = item("y4", "hiperber", "Salsa Vegana Plant Based 280ML", "HELLMANN'S", ean="8720182000001")
    assert judge(a, b, 0.7).tier is None


def test_tonos_distintos_con_el_mismo_ean():
    a = item("q1", "consum", "Lifter Plump&Glow 110 1 U", "MAYBELLINE", ean="3600531000001", cat="maquillaje.labios")
    b = item("q2", "masymas", "Lifter Plump&Glow 129, Unidad 1 Unidad", "Maybelline", ean="3600531000001",
             cat="maquillaje.labios")
    assert judge(a, b, 0.95).tier is None
    # Mismo tono escrito de otra forma.
    c = item("q5", "consum", "Brow Tattoo Nº2", "MAYBELLINE", ean="3600531000002", cat="maquillaje.ojos")
    d = item("q6", "masymas", "Brow Tattoo 02", "Maybelline", ean="3600531000002", cat="maquillaje.ojos")
    assert judge(c, d, 0.95).tier == IDENTICO


def test_numeros_fuera_de_cosmetica_no_son_tonos():
    a = item("q7", "consum", "Té verde Hornimans 25 bolsitas", "HORNIMANS", ean="8410000000001")
    b = item("q8", "hiperber", "Té verde Hornimans 20", "Hornimans", ean="8410000000001")
    assert judge(a, b, 0.95).tier == IDENTICO


def test_misma_marca_y_tamano_con_otro_nombre_sigue_siendo_identico_por_ean():
    a = item("q9", "consum", "Aceite spray Airfryer 200 ml", "La Masía", ean="8410000000002")
    b = item("q10", "hiperber", "Spray Freidora de Aire 200 ml", "La Masía", ean="8410000000002")
    assert judge(a, b, 0.6).tier == IDENTICO


def test_recambio_no_es_maquinilla():
    a = item("q3", "consum", "Maquinilla Gillette Labs 1 U", "GILLETTE", cat="higiene.afeitado")
    b = item("q4", "masymas", "Maquinilla Gillette Labs Recambio 4 U", "Gillette", cat="higiene.afeitado")
    assert judge(a, b, 0.95).tier is None


def test_mismo_ean_con_tamanos_distintos_en_el_nombre():
    # Hiperber pone €/ud sin unidad: el formato no es fiable, pero el nombre sí.
    a = item("r1", "consum", "Mayonesa Chili 250 ml", "HELLMANN'S", 2.0, 8.0, "l", ean="8720182000009")
    b = item("r2", "hiperber", "Mayonesa Vegana 280ML", "HELLMANN'S", 2.45, 9.8, "", ean="8720182000009")
    assert judge(a, b, 0.9).tier is None


def test_formatos_con_el_mismo_nombre_entran_juntos():
    # Mercadona repite "Refresco Coca-Cola" por formato; basta una arista.
    m = [item(f"cc{i}", "mercadona", "Refresco Coca-Cola", "Coca Cola", p, 1.3, "L", cat="bebidas.refrescos")
         for i, p in enumerate((0.9, 1.7, 2.4))]
    c = item("cc9", "consum", "Refresco Coca-Cola Lata 330 ml", "COCA COLA", 0.99, 3.0, "l", cat="bebidas.refrescos")
    items = {i.id: i for i in m + [c]}
    groups = build_groups(items, [("cc2", "cc9", 0.95)], IDENTICO)
    assert [g.members for g in groups] == [["cc0", "cc1", "cc2", "cc9"]]


def test_sabores_distintos_no_son_identicos():
    a = item("s1", "aldi", "Yogur líquido fresa y plátano", "MILSANI", cat="lacteos.yogures")
    b = item("s2", "aldi", "Yogur líquido fresa", "MILSANI", cat="lacteos.yogures")
    assert judge(a, b, 0.97).tier is None
    c = item("s3", "consum", "Chocolate negro 72% naranja 100 g", "CONSUM", cat="dulces.chocolates")
    d = item("s4", "mercadona", "Chocolate negro 72% Hacendado", None, cat="dulces.chocolates")
    assert judge(c, d, 0.95).tier is None


def test_nombres_que_cambian_una_palabra_no_son_el_mismo_articulo():
    a = item("w1", "consum", "Chorizo Pimienta Corte Fresco 200 g", "SERRANO", cat="charcuteria.embutidos")
    b = item("w2", "masymas", "Salchichón Pimienta Corte Fresco 200 g", "Serrano", cat="charcuteria.embutidos")
    assert judge(a, b, 0.9).tier is None
    c = item("w3", "consum", "Cerveza Amstel Lata 33 cl", "AMSTEL", cat="bebidas.cervezas")
    d = item("w4", "consum", "Cerveza Amstel 0,0 Lata 33 cl", "AMSTEL", cat="bebidas.cervezas")
    assert judge(c, d, 0.95).tier is None


def test_sabores_abreviados_con_el_mismo_ean():
    a = item("w5", "consum", "Zumo Piña y Uva 1 L", "DON SIMON", ean="8410000000077", cat="bebidas.zumos")
    b = item("w6", "hiperber", "Zumo Piña Manzana Uva 1L", "Don Simon", ean="8410000000077", cat="bebidas.zumos")
    assert judge(a, b, 0.9).tier == IDENTICO


def test_mismo_nombre_marca_y_tamano_sin_coseno():
    a = item("dn1", "consum", "Danacol natural sin azúcar añadido 12 x 100 g", "DANONE", cat="lacteos.yogures")
    b = item("dn2", "dia", "Bebida láctea natural sin azúcar añadido Danacol 12 x 100 g", "Danacol", cat="lacteos.yogures")
    assert judge(a, b, 0.6).tier == IDENTICO


def test_marcas_blancas_con_el_mismo_nombre_sin_coseno():
    a = item("lb1", "aldi", "Leche desnatada calcio", "MILSANI", 0.9, 0.9, "l")
    b = item("lb2", "consum", "Leche Calcio Desnatada Brik 1 L", "CONSUM", 0.95, 0.95, "l")
    assert judge(a, b, 0.64).tier == EQUIVALENTE


def test_mismo_nombre_de_marca_en_otra_familia():
    a = item("cf1", "consum", "Delicias de Almendra 225 g", "ARTIACH", cat="despensa.frutos_secos")
    b = item("cf2", "masymas", "Delicias de Almendra 225 g", "Artiach", cat="dulces.galletas")
    assert judge(a, b, 0.96).tier == IDENTICO
    # Con una sola palabra la categoría sigue mandando.
    c = item("cf3", "consum", "Tomate 1 kg", "CONSUM", cat="frutas.verduras")
    d = item("cf4", "dia", "Tomate 1 kg", "DIA", cat="despensa.conservas")
    assert judge(c, d, 0.9).tier is None


def test_caldo_casero_no_es_caldo():
    a = item("gb1", "mercadona", "Caldo de pollo casero Gallina Blanca 1 L", "Gallina Blanca", cat="despensa.caldos")
    b = item("gb2", "dia", "Caldo de pollo Gallina Blanca 1 L", "Gallina Blanca", cat="despensa.caldos")
    assert judge(a, b, 0.95).tier is None


def test_aristas_por_otros_vectores():
    import importlib

    import numpy as np
    match = importlib.import_module("match")
    a = item("o1", "dia", "Ganchitos sabor queso 80 g", "DIA")
    b = item("o2", "consum", "Ganchito Maíz Sabor Queso 80 Gr", "CONSUM")
    c = item("o3", "consum", "Leche entera 1 L", "CONSUM")
    for it, v in ((a, [1, 0]), (b, [0.2, 0.98]), (c, [0, 1])):
        it.embedding = np.asarray(v, dtype=np.float32)
    alt = {"o1": np.array([1.0, 0.0]), "o2": np.array([0.99, 0.1]), "o3": np.array([0.0, 1.0])}
    edges = match._alt_edges({i.id: i for i in (a, b, c)}, alt, k=1)
    assert ("o1", "o2", float(np.dot(a.embedding, b.embedding))) in edges


def test_segundo_vector_rescata_similitud():
    import numpy as np
    a = item("al1", "mercadona", "Filetes pechuga de pollo certificado", None, cat="carne.pollo")
    b = item("al2", "masymas", "Filetes de Pechuga de Pollo Certificado bandeja", None, cat="carne.pollo")
    assert judge(a, b, 0.3).tier is None or judge(a, b, 0.3).tier == EQUIVALENTE
    c = item("al3", "aldi", "Galletas de mantequilla con chocolate con leche", "MILSANI", cat="dulces.galletas")
    d = item("al4", "mercadona", "Galleta con chocolate con leche Hacendado", None, cat="dulces.galletas")
    assert judge(c, d, 0.6).tier is None
    c.alt, d.alt = np.array([1.0, 0.0]), np.array([0.83, 0.557])
    assert judge(c, d, 0.6).tier == EQUIVALENTE
