"""Taxonomía del buscador (0011): un tipo de producto por producto, elegido por un LLM.

La ``match_category`` de F7 sale de reglas sobre la ruta de categorías de cada
cadena: todo lo de una ruta hereda la misma hoja. Con eso conviven en una hoja
productos que no se buscan igual (uvas y yuca en «tropicales», fresas con
frambuesas, ajo fresco con ajo molido). Para el buscador cada producto se
clasifica por su nombre en esta taxonomía, más fina en fresco, que es donde más
se busca con una sola palabra. F7 y la cesta siguen con ``match_category``.

Los ids conservan los de F7 donde no se parten, para que se lean igual.
Cambiar la taxonomía (ids o descripciones) cambia ``VERSION`` y obliga a
reclasificar: el digest de cada producto la incluye.
"""
from __future__ import annotations

import hashlib
from typing import Dict, List, Tuple

# (id, descripción para el LLM; vacía si el id basta).
_LEAVES: List[Tuple[str, str]] = [
    # Fruta fresca
    ("frutas.platanos", "plátanos y bananas"),
    ("frutas.manzanas", "manzanas"),
    ("frutas.peras", "peras"),
    ("frutas.citricos", "naranjas, mandarinas, limones, limas, pomelos"),
    ("frutas.uvas", "uvas frescas"),
    ("frutas.fresas", "fresas y fresones frescos"),
    ("frutas.frutos_rojos", "frambuesas, arándanos, moras, grosellas; las fresas van en frutas.fresas"),
    ("frutas.hueso", "melocotón, nectarina, paraguayo, ciruela, cereza, albaricoque"),
    ("frutas.melon_sandia", "melón y sandía"),
    ("frutas.pina", "piña"),
    ("frutas.kiwis", "kiwis"),
    ("frutas.aguacates", "aguacates"),
    ("frutas.tropicales", "mango, papaya, coco, maracuyá, lichi, pitaya"),
    ("frutas.otras", "otra fruta fresca: granada, caqui, chirimoya, higo, níspero"),
    ("frutas.preparadas", "fruta fresca pelada o cortada, macedonia fresca"),
    ("frutas.deshidratadas", "fruta seca o deshidratada: pasas, orejones, dátiles, ciruelas pasas"),
    ("frutas.congeladas", "fruta congelada"),
    # Verdura y hortaliza fresca
    ("verduras.ajos", "ajos frescos (cabeza, ajo tierno, pelado); no ajo molido ni en salsa"),
    ("verduras.cebollas_puerros", "cebollas, cebolletas, chalotas, puerros"),
    ("verduras.patatas", "patatas frescas"),
    ("verduras.zanahorias", "zanahorias"),
    ("verduras.tuberculos", "boniato, yuca, chirivía, nabo, remolacha fresca, jengibre"),
    ("verduras.tomates", "tomates frescos"),
    ("verduras.pimientos", "pimientos frescos, guindillas frescas"),
    ("verduras.calabacin_berenjena", "calabacín y berenjena"),
    ("verduras.calabaza", "calabaza"),
    ("verduras.pepinos", "pepinos"),
    ("verduras.brocoli_coliflor", "brócoli, coliflor, romanesco, coles, col lombarda, repollo"),
    ("verduras.lechugas", "lechugas, escarola, canónigos, rúcula, brotes y bolsas de hoja"),
    ("verduras.espinacas_acelgas", "espinacas y acelgas frescas"),
    ("verduras.judias_guisantes", "judías verdes, guisantes y habas frescos"),
    ("verduras.alcachofas_esparragos", "alcachofas y espárragos frescos"),
    ("verduras.setas_champinones", "setas y champiñones frescos"),
    ("verduras.hierbas", "hierbas aromáticas frescas: perejil, cilantro, albahaca"),
    ("verduras.otras", "otra verdura fresca: apio, maíz en mazorca, rábanos, endivias"),
    ("verduras.ensaladas_preparadas", "ensaladas preparadas con ingredientes, listas para comer"),
    ("verduras.conservas", "verdura y hortaliza en conserva o bote: pimientos asados, espárragos, maíz dulce"),
    # Carne y pescado frescos
    ("carnes.pollo", "pollo fresco: entero, pechuga, muslos, alas, contramuslos"),
    ("carnes.pavo", "pavo fresco"),
    ("carnes.vacuno", "ternera, buey, vaca"),
    ("carnes.cerdo", "cerdo fresco: lomo, costillas, solomillo, panceta fresca"),
    ("carnes.cordero", "cordero y cabrito"),
    ("carnes.conejo", "conejo"),
    ("carnes.picada_hamburguesa", "carne picada y hamburguesas frescas"),
    ("carnes.arreglos", "arreglos y carne para guisos, paellas o cocido"),
    ("carnes.empanados", "carne empanada o rebozada sin cocinar: san jacobos, nuggets crudos"),
    ("carnes.otras", "otra carne fresca, casquería, pato, codorniz"),
    ("pescados.frescos", "pescado fresco: merluza, salmón, dorada, lubina, bacalao fresco"),
    ("pescados.bacalao_salado", "bacalao salado o desalado"),
    ("pescados.gambas_langostinos", "gambas, langostinos, cigalas"),
    ("pescados.calamar_sepia", "calamar, sepia, pulpo"),
    ("pescados.marisco_concha", "mejillones, almejas, berberechos frescos"),
    ("pescados.ahumados", "salmón y pescados ahumados, anchoas en salazón"),
    ("pescados.rebozados", "pescado rebozado o empanado refrigerado"),
    ("pescados.surimi", "surimi, palitos y gulas"),
    # Charcutería y quesos
    ("charcuteria.jamon_curado", "jamón serrano o ibérico, paleta"),
    ("charcuteria.jamon_cocido", "jamón cocido, pechuga de pavo o pollo en lonchas (fiambre)"),
    ("charcuteria.embutidos", "chorizo, salchichón, fuet, lomo embuchado, sobrasada"),
    ("charcuteria.chopped_mortadela", "chopped, mortadela, cabeza de jabalí"),
    ("charcuteria.salchichas_bacon", "salchichas, bacon, beicon"),
    ("charcuteria.pate", "paté y foie"),
    ("charcuteria.queso_curado", "queso curado y semicurado en cuña"),
    ("charcuteria.queso_fresco", "queso fresco, burgos, mozzarella, requesón"),
    ("charcuteria.queso_lonchas", "queso en lonchas"),
    ("charcuteria.queso_rallado", "queso rallado"),
    ("charcuteria.queso_untable", "queso de untar y en porciones"),
    ("charcuteria.queso_azul", "queso azul y roquefort"),
    ("charcuteria.queso_internacional", "brie, camembert, gouda, emmental, parmesano, cheddar"),
    # Lácteos, huevos y yogures
    ("lacteos.huevos", "huevos de gallina o codorniz (no claras ni ovoproductos)"),
    ("lacteos.ovoproductos", "claras de huevo, huevo líquido, huevo cocido"),
    ("lacteos.leche", "leche de vaca, cabra u oveja"),
    ("lacteos.leche_sin_lactosa", "leche sin lactosa"),
    ("lacteos.bebidas_vegetales", "bebidas vegetales: avena, soja, almendra, arroz"),
    ("lacteos.batidos", "batidos lácteos y de chocolate"),
    ("lacteos.batidos_proteicos", ""),
    ("lacteos.mantequilla", "mantequilla y margarina"),
    ("lacteos.nata", "nata para cocinar o montar"),
    ("lacteos.leche_condensada", "leche condensada y evaporada"),
    ("yogures.naturales", ""), ("yogures.sabores", ""), ("yogures.griegos", ""), ("yogures.bifidus", ""),
    ("yogures.proteicos", ""), ("yogures.infantiles", ""), ("yogures.tradicionales", "cuajada, kéfir, yogur de cristal"),
    ("yogures.natillas", "natillas, flanes, arroz con leche y postres lácteos"), ("yogures.gelatinas", ""),
    # Despensa
    ("despensa.arroz", ""), ("despensa.pasta_seca", "macarrones, espaguetis, tallarines secos"),
    ("despensa.fideos", ""), ("despensa.lasana", "placas de lasaña y canelones"),
    ("despensa.pasta_rellena", "pasta fresca y rellena: tortellini, raviolis"),
    ("despensa.pasta_sin_gluten", ""), ("despensa.noodles", "noodles y fideos orientales"),
    ("despensa.garbanzos", "garbanzos secos o cocidos"), ("despensa.lentejas", "lentejas secas o cocidas"),
    ("despensa.legumbres", "alubias, judías secas y otras legumbres secas o cocidas"),
    ("despensa.quinoa", "quinoa, cuscús, bulgur y otros granos"),
    ("panaderia.harinas", "harina, levadura, pan rallado"),
    ("aceites.aceites", "aceite de oliva, girasol y otros"), ("aceites.vinagres", ""),
    ("aceites.especias", "especias, sal, pimienta, ajo molido o en polvo, pastillas de caldo"),
    ("aceites.salsas", "mayonesa, kétchup, mostaza, salsas"), ("aceites.tomate", "tomate en conserva: frito, triturado, natural, troceado, en lata, bote o brick"),
    ("conservas.atun", ""), ("conservas.sardinas", "sardinas y sardinillas"), ("conservas.mejillones", ""),
    ("conservas.berberechos", "berberechos, almejas y navajas en lata"),
    ("conservas.otras_pescado", "solo pescado y marisco en conserva: caballa, bonito, anchoas en aceite, calamares en lata"),
    ("conservas.cremas_caldos", "caldos y cremas listas"), ("conservas.sopas", "sopas de sobre"),
    ("conservas.fruta", "fruta en almíbar o en lata"),
    # Desayuno y dulce
    ("cafe.molido", ""), ("cafe.grano", ""), ("cafe.soluble", ""), ("cafe.capsulas_nespresso", ""),
    ("cafe.capsulas_dolce", ""), ("cafe.otras_capsulas", ""), ("cafe.frio", "café frío listo para beber"),
    ("cafe.te", "té"), ("cafe.infusiones", "manzanilla, poleo, tila y otras infusiones"),
    ("cafe.cacao", "cacao en polvo soluble"),
    ("galletas.galletas", ""), ("galletas.bolleria", "magdalenas, croissants, bizcochos, donuts"),
    ("galletas.cereales", "cereales de desayuno, muesli, avena en copos"),
    ("galletas.tortitas", "tortitas de arroz o maíz"), ("galletas.saladas", "galletas saladas"),
    ("dulces.chocolates", "tabletas, bombones y chocolatinas"), ("dulces.cremas_cacao", "cremas de cacao para untar"),
    ("dulces.caramelos", "caramelos, chicles, gominolas"), ("dulces.mermeladas", ""), ("dulces.miel", ""),
    ("dulces.azucar", "azúcar y edulcorantes"), ("dulces.navidad", "turrones, polvorones, mazapanes"),
    ("dulces.preparados_postres", "preparados para postres, gelatina en polvo, levadura química"),
    # Pan
    ("panaderia.pan_fresco", "barras, hogazas, pan del día"), ("panaderia.pan_molde", ""),
    ("panaderia.pan_hamburguesa", "pan de hamburguesa y perrito"), ("panaderia.pan_tostado", "pan tostado y biscotes"),
    ("panaderia.picos_crackers", "picos, regañás, colines"), ("panaderia.pan_sin_gluten", ""),
    ("panaderia.tortillas_pitas", "tortillas de trigo, pitas, pan naan"),
    ("panaderia.masas", "masas de hojaldre, pizza, empanadillas"),
    # Aperitivos
    ("aperitivos.patatas", "patatas fritas de bolsa"), ("aperitivos.frutos_secos", "frutos secos y semillas"),
    ("aperitivos.aceitunas", "aceitunas y encurtidos"), ("aperitivos.otros", "palomitas, cortezas, nachos, gusanitos"),
    # Preparados y congelados
    ("preparados.listos", "platos preparados refrigerados"), ("preparados.precocinados", "platos precocinados y congelados"),
    ("preparados.tortillas", "tortilla de patatas"), ("preparados.gazpacho", "gazpacho y salmorejo"),
    ("preparados.hummus", "hummus, guacamole y untables"), ("preparados.pizza_refri", "pizza refrigerada"),
    ("preparados.sandwiches", "sándwiches y bocadillos"), ("preparados.internacional", "comida mexicana, asiática"),
    ("congelados.pizzas", ""), ("congelados.croquetas", "croquetas, empanadillas, rebozados congelados"),
    ("congelados.pescado", ""), ("congelados.carne", ""), ("congelados.verduras", ""),
    ("congelados.patatas", "patatas fritas congeladas"), ("congelados.helados", ""), ("congelados.postres", ""),
    ("congelados.pasta", ""),
    # Bebidas
    ("bebidas.agua", ""), ("bebidas.cola", ""), ("bebidas.naranja", "refresco de naranja"),
    ("bebidas.limon", "refresco de limón"), ("bebidas.gaseosa", "gaseosa y soda"), ("bebidas.tonica", ""),
    ("bebidas.te_frio", ""), ("bebidas.energeticas", ""), ("bebidas.isotonicas", ""),
    ("bebidas.zumos", "zumos y néctares"), ("bebidas.otras", "otros refrescos"),
    ("alcohol.cervezas", ""), ("alcohol.cervezas_especiales", ""), ("alcohol.cervezas_sin", ""),
    ("alcohol.cervezas_limon", "clara y cerveza con limón"), ("alcohol.vino_tinto", ""), ("alcohol.vino_blanco", ""),
    ("alcohol.vino_rosado", ""), ("alcohol.cava_sidra", ""), ("alcohol.espumoso", ""), ("alcohol.tinto_verano", ""),
    ("alcohol.vermouth", ""), ("alcohol.brandy", ""), ("alcohol.ginebra_vodka", ""), ("alcohol.ron_whisky", ""),
    ("alcohol.licores", ""),
    # Bebé y mascotas
    ("bebe.leche", "leche infantil"), ("bebe.papilla", ""), ("bebe.potitos", ""), ("bebe.panales", ""),
    ("bebe.cuidado", "toallitas y cuidado del bebé"), ("bebe.snacks", ""),
    ("mascotas.perros", ""), ("mascotas.gatos", ""), ("mascotas.otros", ""),
    # Higiene y belleza
    ("higiene.gel", "gel de ducha y baño"), ("higiene.jabon_manos", ""), ("higiene.champu", ""),
    ("higiene.acondicionador", "acondicionador y mascarilla de pelo"), ("higiene.fijador", "gomina, laca, espuma"),
    ("higiene.tintes", ""), ("higiene.desodorante", ""), ("higiene.bucal", "pasta de dientes, cepillos, colutorio"),
    ("higiene.afeitado", ""), ("higiene.depilacion", ""), ("higiene.facial", "cremas y limpieza facial"),
    ("higiene.hidratacion", "crema y loción corporal"), ("higiene.solar", ""), ("higiene.colonias", ""),
    ("higiene.intimo", "higiene íntima, compresas, tampones, gel íntimo"), ("higiene.unas", ""),
    ("higiene.parafarmacia", "tiritas, preservativos, algodón, test"), ("higiene.complementos", "accesorios de pelo, esponjas"),
    ("higiene.fitoterapia", "complementos alimenticios"),
    ("higiene.papel_higienico", "papel higiénico"),
    ("maquillaje.bases", ""), ("maquillaje.colorete", ""), ("maquillaje.labios", ""), ("maquillaje.ojos", ""),
    ("maquillaje.pinceles", ""),
    # Limpieza y hogar
    ("limpieza.ropa", "detergente, suavizante, quitamanchas"), ("limpieza.lavavajillas", "lavavajillas a mano y a máquina"),
    ("limpieza.suelos", "fregasuelos y limpiadores de suelo (el producto, no la fregona)"),
    ("limpieza.utensilios", "fregonas, escobas, mopas, bayetas, estropajos, guantes, cubos"),
    ("limpieza.lejia", "lejía"), ("limpieza.multiusos", "limpiadores multiusos y de cristales"),
    ("limpieza.bano", "limpiadores de baño y WC"), ("limpieza.cocina", "limpiadores de cocina y vitrocerámica"),
    ("limpieza.papel", "papel de cocina, servilletas, pañuelos"), ("limpieza.film", "film, aluminio, bolsas de congelar"),
    ("limpieza.basura", "bolsas de basura"), ("limpieza.ambientadores", ""), ("limpieza.insecticidas", ""),
    ("limpieza.calzado", ""),
    ("otros", "nada de lo anterior: bazar, menaje, electrónica, regalos, lotes"),
]

LEAVES: Dict[str, str] = dict(_LEAVES)
VERSION = hashlib.sha1(repr(_LEAVES).encode()).hexdigest()[:8]


def prompt_list(ids=None) -> str:
    """«id: descripción», una por línea (solo ``ids`` si se dan)."""
    return "\n".join(f"{i}: {d}" if d else i for i, d in _LEAVES if ids is None or i in ids)
