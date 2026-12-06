"""Categoría de cadena → hoja de la taxonomía maestra, por reglas (F7).

Sustituye, para el emparejado, al mapeo por keywords de F2. Ese mapeo casaba
subcadenas y dejaba Hiperber y Masymas con cajones de sastre (cafe.te,
aceites.aceites), y la votación por vecinos con el embedding local acierta
poco. Las reglas leen la ruta completa de la categoría de la cadena ("Despensa
> Lácteos y huevos > Leche > Entera"). Van de lo más específico a lo más
general y gana la primera que casa. Una ruta que no casa con ninguna queda sin
categoría, y sus productos no se emparejan: mejor un hueco que un par erróneo.

Las reglas valen para cualquier cadena. Así las categorías nuevas que aparezcan
en el scrape diario se mapean solas si se parecen a las conocidas, y las que
no salen en el informe de pendientes.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .attributes import plain

# (expresión sobre la ruta normalizada, hoja). El orden importa.
# Primera pasada, sobre la ruta completa: el contexto del padre manda
# (congelados, bazar, cervezas) aunque la hoja diga "Patatas" o "Tostada".
_CONTEXT_RULES: List[Tuple[str, str]] = [
    # --- Fuera del comparador de alimentación y droguería: sin categoría.
    (r"\bbazar\b|\blibros\b|electrodomestico|\bvelas\b|\bpilas\b|jardin|piscina y playa"
     r"|desechables|menaje|prepara la navidad|promocionales|papel horno", ""),

    # --- Congelados (antes que carne, pescado, verdura o pizza).
    (r"congelad.*pizza|pizza.*congelad|congelad.*bases", "congelados.pizzas"),
    (r"pescad.*> congelado$", "congelados.pescado"),
    (r"congelad.*(plato|salteado|cocinas del mundo|oriental)", "preparados.precocinados"),
    (r"congelad.*(croqueta|empanadilla|rebozad|snacks)", "congelados.croquetas"),
    (r"congelad.*(pescado|marisco|sepia|pulpo|calamar)|pescado.*congelad", "congelados.pescado"),
    (r"congelad.*carne|carne.*congelad", "congelados.carne"),
    (r"congelad.*patata", "congelados.patatas"),
    (r"congelad.*fruta|fruta.*congelad", "frutas.congeladas"),
    (r"congelad.*(verdura|espinaca|guisante|menestra|condimento|paella)|verdura.*congelad", "congelados.verduras"),
    (r"congelad.*(pasta|arroz)", "congelados.pasta"),
    (r"congelad.*(churro|porra|\bpan\b|reposteria)", "congelados.postres"),
    (r"helado|polos|hielo\b|granizado|tarrinas|conos$|sandwich$", "congelados.helados"),
    (r"congelad.*(postre|tarta)", "congelados.postres"),
    (r"crema(s)? de (avellana|cacao)|cacao y untables|cremas? para untar|cremas de desayuno", "dulces.cremas_cacao"),
    (r"chocolate a la taza|cacao soluble|cereales solubles", "cafe.cacao"),
    (r"galleta", "galletas.galletas"),
    (r"chocolat|bombon", "dulces.chocolates"),
    (r"especias > hierbas", "aceites.especias"),
    (r"bebidas frias|cafes? (frios|refrigerados)", "cafe.frio"),
    (r"pan (de |para )?hamburguesa", "panaderia.pan_hamburguesa"),
    (r"> fruta seca$|> frutos secos$", "aperitivos.frutos_secos"),
    (r"cosmetica decorativa", "maquillaje.bases"),
    (r"salsas,? dips", "preparados.hummus"),
    (r"refrescos y sodas", "bebidas.otras"),
    (r"cuidado personal > cosmetica$", "maquillaje.bases"),
    (r"cuidado personal > cuidado del cabello$", "higiene.champu"),
    (r"(facial|rostro).*(limpieza|desmaquill)|desmaquillad", "higiene.facial"),
    (r"licores > (cremas|otros licores|combinados|pacharan|anis)", "alcohol.licores"),
    (r"congelad.*(pan|churro|porra)", "congelados.postres"),

    (r"cerveza.*(sin alcohol|0,0|0\.0|baja graduacion)", "alcohol.cervezas_sin"),
    (r"cerveza.*limon", "alcohol.cervezas_limon"),
    (r"cerveza.*(premium|especial|ipa|artesana|importacion|tostada|trigo|negra|sin filtrar|aromatizada|abadia)", "alcohol.cervezas_especiales"),
    (r"cerveza", "alcohol.cervezas"),
]

# Segunda pasada, por sufijos de la ruta, de la hoja hacia arriba.
_RULES: List[Tuple[str, str]] = [
    # --- Bebé (antes que leche, galletas, higiene).
    (r"panal(es)?|pañal", "bebe.panales"),
    (r"leches? infantil|leche.*continuacion", "bebe.leche"),
    (r"potito|tarrito|pures? y papillas|purés y papillas", "bebe.potitos"),
    (r"papilla", "bebe.papilla"),
    (r"(bebe|infantil).*(pouch|snack)", "bebe.snacks"),
    (r"(bebe|infantil).*(higiene|cuidado)", "bebe.cuidado"),
    (r"alimentacion infantil", "bebe.potitos"),

    # --- Bebidas alcohólicas.
    (r"sangria|tinto de verano|combinados base vino", "alcohol.tinto_verano"),
    (r"\bcavas?\b|sidra", "alcohol.cava_sidra"),
    (r"espumoso", "alcohol.espumoso"),
    (r"vino.*tinto|tinto (do|mesa|otras)", "alcohol.vino_tinto"),
    (r"vino.*blanco|blanco (do|mesa)", "alcohol.vino_blanco"),
    (r"vino.*rosado|rosado (do|mesa)", "alcohol.vino_rosado"),
    (r"fino, dulce|vino.*licor", "alcohol.licores"),
    (r"ginebra|vodka|tequila", "alcohol.ginebra_vodka"),
    (r"\bron\b|whisky", "alcohol.ron_whisky"),
    (r"vermu|aperitivo(s)? (italiano|y vermut)|vermut y aperitivo|vermouth", "alcohol.vermouth"),
    (r"brandy", "alcohol.brandy"),
    (r"licor|anis\b|crema(s)?, licores|combinados", "alcohol.licores"),

    # --- Café, cacao, infusiones (antes que "té" de refrescos).
    (r"refresco.*\bte\b|te frio", "bebidas.te_frio"),
    (r"nespresso", "cafe.capsulas_nespresso"),
    (r"dolce gusto", "cafe.capsulas_dolce"),
    (r"capsula|tassimo", "cafe.otras_capsulas"),
    (r"cafe.*grano", "cafe.grano"),
    (r"cafe.*soluble", "cafe.soluble"),
    (r"cafe.*molido|cafe\b.*descafeinado", "cafe.molido"),
    (r"cafes? (frios|refrigerados)|cafe con leche", "cafe.frio"),
    (r"cacao (soluble|en polvo)|cacao y chocolate a la taza|chocolate a la taza|cereales solubles"
     r"|cafe cacao e infusiones > cacao", "cafe.cacao"),
    (r"infusion(es)? > (te|té)\b|> te$|\btes e infusiones", "cafe.te"),
    (r"infusion", "cafe.infusiones"),
    (r"\bcafes?\b", "cafe.molido"),

    # --- Bebidas sin alcohol.
    (r"agua", "bebidas.agua"),
    (r"\bcola\b", "bebidas.cola"),
    (r"naranja.*refresco|refresco.*naranja|> naranja$", "bebidas.naranja"),
    (r"\blima\b|limon", "bebidas.limon"),
    (r"tonica|bitter|ginger", "bebidas.tonica"),
    (r"gaseosa|soda", "bebidas.gaseosa"),
    (r"energetica", "bebidas.energeticas"),
    (r"isotonica|deportiva", "bebidas.isotonicas"),
    (r"zumo|nectar|mosto|smoothie|limonada|recien exprimido|fruta y leche", "bebidas.zumos"),
    (r"horchata", "bebidas.otras"),
    (r"kombucha|vitaminada|refresco", "bebidas.otras"),

    # --- Lácteos y huevos.
    (r"huevo", "lacteos.huevos"),
    (r"leche.*sin lactosa|sin lactosa y enriquecidas", "lacteos.leche_sin_lactosa"),
    (r"condensada|evaporada", "lacteos.leche_condensada"),
    (r"leche y bebidas vegetales", "lacteos.leche"),
    (r"bebidas? vegetal", "lacteos.bebidas_vegetales"),
    (r"batidos? (y postres )?de proteina|postres y batidos de proteinas|nutricion deportiva", "lacteos.batidos_proteicos"),
    (r"batido", "lacteos.batidos"),
    (r"mantequilla|margarina", "lacteos.mantequilla"),
    (r"\bnata\b", "lacteos.nata"),
    (r"yogur.*(griego)|griegos", "yogures.griegos"),
    (r"bifidus|l-casei|kefir|> liquidos$|yogur liquido", "yogures.bifidus"),
    (r"yogur.*(proteina)", "yogures.proteicos"),
    (r"yogur.*(petit|infantil)|postres infantiles", "yogures.infantiles"),
    (r"yogur.*(sabor|fruta)|de sabores y frutas", "yogures.sabores"),
    (r"yogur.*vegetal|postres vegetales", "yogures.naturales"),
    (r"yogur", "yogures.naturales"),
    (r"natilla|flan|arroz con leche", "yogures.natillas"),
    (r"gelatina(s)?$|cuajada|gelatinas y cuajadas", "yogures.gelatinas"),
    (r"lacteos.*postre|postres tradicionales|> postres > |> copa$|mousse", "yogures.tradicionales"),
    (r"leche", "lacteos.leche"),

    # --- Quesos.
    (r"queso.*(rallado)|quesos? rallados?", "charcuteria.queso_curado"),
    (r"queso.*(lonchas)|en lonchas", "charcuteria.queso_lonchas"),
    (r"queso.*(untar|untable|porciones|fundido)", "charcuteria.queso_untable"),
    (r"queso.*(fresco|burrata|ensalada)|frescos y para ensaladas", "charcuteria.queso_fresco"),
    (r"azul|roquefort", "charcuteria.queso_azul"),
    (r"queso.*(importacion|internacional|brie|camembert|gouda|edam|emmental|parmesano)", "charcuteria.queso_internacional"),
    (r"queso", "charcuteria.queso_curado"),

    # --- Charcutería.
    (r"jamon cocido|york|cocidos? de (pavo|pollo)|pavo y pollo|pollo pavo y jamon cocido|otros cocidos", "charcuteria.jamon_cocido"),
    (r"chopped|mortadela", "charcuteria.chopped_mortadela"),
    (r"bacon|panceta|salchicha", "charcuteria.salchichas_bacon"),
    (r"pate|sobrasada|untables|foie", "charcuteria.pate"),
    (r"jamon serrano|curado > jamon|> jamon$|paleta|cecina", "charcuteria.jamon_curado"),
    (r"embutido|chorizo|lomo|fuet|salchichon|salami|longaniza|curados", "charcuteria.embutidos"),

    # --- Carne y pescado frescos.
    (r"empanad|rebozad.*carne|carne.*preparad|elaborados", "carnes.empanados"),
    (r"picada|hamburguesa", "carnes.picada_hamburguesa"),
    (r"\baves?\b|pollo", "carnes.pollo"),
    (r"pavo", "carnes.pavo"),
    (r"conejo", "carnes.conejo"),
    (r"vacuno|ternera", "carnes.vacuno"),
    (r"cerdo|cordero", "carnes.cerdo"),
    (r"arreglo", "carnes.arreglos"),
    (r"ahumado|salazon", "pescados.ahumados"),
    (r"surimi", "pescados.surimi"),
    (r"calamar|sepia", "pescados.calamar_sepia"),
    (r"gamba|langostino", "pescados.gambas_langostinos"),
    (r"rebozado", "pescados.rebozados"),

    # --- Conservas de pescado (antes que marisco y pescado fresco).
    (r"conserva.*(atun|bonito)|atun y bonito", "conservas.atun"),
    (r"berberecho|almeja", "conservas.berberechos"),
    (r"mejillon", "conservas.mejillones"),
    (r"sardina|caballa|melva", "conservas.sardinas"),
    (r"conservas? (de )?pescado", "conservas.otras_pescado"),
    (r"marisco", "pescados.marisco_concha"),
    (r"pescad", "pescados.frescos"),

    # --- Fruta y verdura.
    (r"patatas fritas", "aperitivos.patatas"),
    (r"platano|banana", "frutas.platanos"),
    (r"manzana|\bperas?\b", "frutas.manzanas_peras"),
    (r"citrico|naranja|mandarina|limones", "frutas.citricos"),
    (r"melon|sandia", "frutas.melon_sandia"),
    (r"tropical", "frutas.tropicales"),
    (r"frutos rojos|del bosque", "frutas.frutos_rojos"),
    (r"deshidratad|desecad", "frutas.deshidratadas"),
    (r"almibar|conservas? de fruta", "dulces.mermeladas"),
    (r"fruta", "frutas.tropicales"),
    (r"ensaladas? preparada|guacamole|verduras microondas", "verduras.ensaladas_preparadas"),
    (r"conservas? (de )?verdura|conservas vegetales|alcachofa|esparrago|guisante|judia verde|pimiento$|maiz$|setas y champinones$", "verduras.conservas"),
    (r"lechuga|hojas verdes|ensaladas y brotes|endibia|ensalada", "verduras.lechugas"),
    (r"\bajos?\b|cebolla|puerro", "verduras.ajos_cebollas"),
    (r"calabacin|calabaza|berenjena", "verduras.calabacin_berenjena"),
    (r"patata|zanahoria|\braices\b", "verduras.patatas_zanahorias"),
    (r"brocoli|coliflor|\bcol\b|judias", "verduras.brocoli_coliflor"),
    (r"seta|champinon", "verduras.setas_champinones"),
    (r"aromatic|hierbas", "verduras.hierbas"),
    (r"verdura|hortaliza", "verduras.brocoli_coliflor"),

    # --- Aperitivos.
    (r"aceituna|encurtido|banderilla|pepinillo|alcaparra|cebollita|guindilla", "aperitivos.aceitunas"),
    (r"frutos secos|almendra|cacahuete|pipas|pistacho|nueces|avellana|semillas", "aperitivos.frutos_secos"),
    (r"snack|aperitivo", "aperitivos.patatas"),

    # --- Despensa.
    (r"otras conservas", "verduras.conservas"),
    (r"tomates y salsas", "aceites.tomate"),
    (r"^tomates|tomates,? pimiento|pepino|pimientos?$", "verduras.tomates_pimientos"),
    (r"aceite", "aceites.aceites"),
    (r"vinagre|alinos?", "aceites.vinagres"),
    (r"tomate", "aceites.tomate"),
    (r"salsa|ketchup|mayonesa|mostaza|bechamel", "aceites.salsas"),
    (r"\bespecias?\b|\bsal\b|bicarbonato|sazonador|condimento", "aceites.especias"),
    (r"arroz", "despensa.arroz"),
    (r"fideo", "despensa.fideos"),
    (r"lasana|canelon", "despensa.lasana"),
    (r"noodle", "despensa.noodles"),
    (r"pasta.*sin gluten", "despensa.pasta_sin_gluten"),
    (r"pasta.*(fresca|rellena)|pastas rellenas", "despensa.pasta_rellena"),
    (r"pasta|macarron|espagueti", "despensa.pasta_seca"),
    (r"garbanzo|alubia", "despensa.garbanzos"),
    (r"lenteja|legumbre", "despensa.lentejas"),
    (r"quinoa|cous|soja", "despensa.quinoa"),
    (r"caldo|sopa", "conservas.sopas"),
    (r"crema(s)?$|pures?$|cremas y pures", "conservas.cremas_caldos"),
    (r"(cocina|comida) (internacional|asiatica|mexicana)|asiatico|mexicano", "preparados.internacional"),

    # --- Dulces, desayuno, panadería.
    (r"turron|navidad|polvoron|mantecado|panettone|roscon", "dulces.navidad"),
    (r"azucar|edulcorante|panela", "dulces.azucar"),
    (r"miel|sirope", "dulces.miel"),
    (r"mermelada|confitura|membrillo|compota", "dulces.mermeladas"),
    (r"crema(s)? de (cacao|desayuno|avellana|untar)|cremas de desayuno|crema de avellanas", "dulces.cremas_cacao"),
    (r"reposteria|postres en polvo|decoracion|preparados para postres", "dulces.preparados_postres"),
    (r"chocolat|bombon", "dulces.chocolates"),
    (r"caramelo|chicle|gominola|golosina", "dulces.caramelos"),
    (r"galletas? saladas?|crackers", "galletas.saladas"),
    (r"cereales", "galletas.cereales"),
    (r"tortitas", "galletas.tortitas"),
    (r"barrita", "galletas.cereales"),
    (r"galleta|wafer|barquillo", "galletas.galletas"),
    (r"bolleria|magdalena|croissant|berlina|hojaldre|pastelito|bizcocho|donut|napolitana|ensaimada|pastas de te|cocas", "galletas.bolleria"),
    (r"harina|levadura", "panaderia.harinas"),
    (r"pan rallado", "panaderia.harinas"),
    (r"masas|bases y masas|> bases", "panaderia.masas"),
    (r"pan.*sin gluten", "panaderia.pan_sin_gluten"),
    (r"hamburguesa.*hot dog|pan para hamburguesas|pan de hamburguesa", "panaderia.pan_hamburguesa"),
    (r"tortillas? de trigo|pitas|wraps", "panaderia.tortillas_pitas"),
    (r"tostad|biscote", "panaderia.pan_tostado"),
    (r"picos|rosquilleta", "panaderia.picos_crackers"),
    (r"pan de molde|molde", "panaderia.pan_molde"),
    (r"\bpan\b|panecillo|horno", "panaderia.pan_fresco"),

    # --- Platos preparados.
    (r"gazpacho|salmorejo", "preparados.gazpacho"),
    (r"hummus", "preparados.hummus"),
    (r"pizza", "preparados.pizza_refri"),
    (r"tortilla", "preparados.tortillas"),
    (r"sandwich", "preparados.sandwiches"),
    (r"plato|listo|preparad|empanadilla|empanada", "preparados.listos"),

    # --- Limpieza.
    (r"detergente|suavizante|cuidado (de la )?ropa|quitamanchas|lavado|planchado|tender", "limpieza.ropa"),
    (r"lavavajillas", "limpieza.lavavajillas"),
    (r"papel|celulosa|panuelo|servilleta|toallitas", "limpieza.papel"),
    (r"basura", "limpieza.basura"),
    (r"lejia|amoniaco|desinfectante", "limpieza.lejia"),
    (r"suelo|fregasuelos", "limpieza.suelos"),
    (r"insecticida|polilla|cucarach", "limpieza.insecticidas"),
    (r"ambientador|absorbe olores", "limpieza.ambientadores"),
    (r"calzado|cordones|plantillas", "limpieza.calzado"),
    (r"film|aluminio|conservacion", "limpieza.film"),
    (r"bano|wc", "limpieza.bano"),
    (r"cocina|quitagrasas", "limpieza.cocina"),
    (r"bayeta|estropajo|fregona|escoba|mopa|guante|cubo|utensilio|utiles", "limpieza.utensilios"),
    (r"limpia|limpieza", "limpieza.multiusos"),

    # --- Maquillaje e higiene.
    (r"labial|labios", "maquillaje.labios"),
    (r"ojos|mascara de pestanas|eye ?liner|sombras", "maquillaje.ojos"),
    (r"brocha|pincel|esponja.*maquillaje", "maquillaje.pinceles"),
    (r"colorete|iluminador", "maquillaje.colorete"),
    (r"maquillaje|corrector|polvos", "maquillaje.bases"),
    (r"\bunas?\b|manicura|pedicura|quitaesmalte", "higiene.unas"),
    (r"champu", "higiene.champu"),
    (r"acondicionador|mascarilla|serum|capilar", "higiene.acondicionador"),
    (r"fijacion|laca|espuma|gel y cera|peinado", "higiene.fijador"),
    (r"tinte|coloracion|decolorante", "higiene.tintes"),
    (r"peine|accesorios", "higiene.complementos"),
    (r"afeitad|maquinilla|after shave", "higiene.afeitado"),
    (r"depilacion|\bcera\b", "higiene.depilacion"),
    (r"desodorante", "higiene.desodorante"),
    (r"bucal|dent|cepillo|enjuague|protesic|seda dental", "higiene.bucal"),
    (r"jabon de manos|gel de manos", "higiene.jabon_manos"),
    (r"\bgel\b|\bbano\b|jabon|esponja|higiene corporal", "higiene.gel"),
    (r"intim|compresa|tampon|protegeslip|panal adulto", "higiene.intimo"),
    (r"solar", "higiene.solar"),
    (r"colonia|perfume", "higiene.colonias"),
    (r"facial|rostro", "higiene.facial"),
    (r"fitoterapia|complementos nutricionales", "higiene.fitoterapia"),
    (r"parafarmacia|botiquin|preservativo|\bsalud\b", "higiene.parafarmacia"),
    (r"corporal|hidratacion|body|manos|pies|crema", "higiene.hidratacion"),
    (r"accesorios y complementos|cuidado personal", "higiene.complementos"),

    # --- Mascotas.
    (r"perro", "mascotas.perros"),
    (r"gato", "mascotas.gatos"),
    (r"mascota", "mascotas.otros"),

    # --- Último recurso: solo la familia (el emparejado bloquea por familia).
    (r"carniceria", "carnes"),
    (r"charcuteria", "charcuteria"),
    (r"pescaderia", "pescados"),
    (r"frutas", "frutas"),
    (r"verduras|hortalizas", "verduras"),
    (r"panaderia", "panaderia"),
    (r"platos preparados", "preparados"),
    (r"bodega|alcoholicas", "alcohol"),
    (r"refrescos", "bebidas"),
]

# Ámbito de la ruta según su primer nivel: una regla solo vale si su familia
# es del ámbito. Así "Retoca raíces" (cuidado personal) no cae en verduras ni
# "Acondicionadores y suavizantes" en ropa.
_DOMAINS = [
    (re.compile(r"cuidado personal|higiene|cabello|belleza|maquillaje|cuidado facial|perfumeria"
                r"|parafarmacia|\bsalud\b"), {"higiene", "maquillaje", "bebe"}),
    (re.compile(r"limpieza|drogueria|hogar"), {"limpieza"}),
    (re.compile(r"mascota"), {"mascotas"}),
    (re.compile(r"platos preparados|pizzas y platos"), {"preparados", "congelados"}),
    (re.compile(r"\bbebe\b|infantil"), {"bebe", "higiene"}),
    (re.compile(r"bebidas|bodega|agua y refrescos|cervezas|zumos"), {"bebidas", "alcohol", "lacteos"}),
]
_NON_FOOD = {"higiene", "maquillaje", "limpieza", "mascotas"}
_CHAIN_ROOTS = {"consum", "masymas", "hiperber", "dia", "aldi", "mercadona"}


def _allowed(segments: List[str]):
    """Familias permitidas para la ruta (None = todas)."""
    root = segments[0]
    if root in _CHAIN_ROOTS:
        return None  # "Masymas > Labios": sin contexto, cualquier familia
    for pattern, families in _DOMAINS:
        if pattern.search(root):
            return families
    return "food"


def _ok(leaf: str, allowed) -> bool:
    if not leaf or allowed is None:
        return True
    fam = leaf.split(".", 1)[0]
    if allowed == "food":
        return fam not in _NON_FOOD
    return fam in allowed


_CONTEXT = [(re.compile(pattern), leaf) for pattern, leaf in _CONTEXT_RULES]
_COMPILED = [(re.compile(pattern), leaf) for pattern, leaf in _RULES]


def normalize_path(path: str) -> str:
    """Ruta normalizada: sin tildes, minúsculas, '>' como separador."""
    text = plain(path).replace("&gt;", ">")
    return re.sub(r"\s*>\s*", " > ", text)


def map_category(path: str) -> Optional[str]:
    """Hoja de la taxonomía para una ruta de categoría de cadena, o None.

    Se prueban los sufijos de la ruta de más corto a más largo ("Entera",
    "Leche > Entera", "Lácteos y huevos > Leche > Entera"…): así manda el
    nivel más específico y "huevos" del padre no se come la leche.
    """
    full = normalize_path(path)
    segments = full.split(" > ")
    allowed = _allowed(segments)
    for pattern, leaf in _CONTEXT:
        if _ok(leaf, allowed) and pattern.search(full):
            return leaf or None
    for start in range(len(segments) - 1, -1, -1):
        text = " > ".join(segments[start:])
        for pattern, leaf in _COMPILED:
            if _ok(leaf, allowed) and pattern.search(text):
                return leaf or None
    return None
