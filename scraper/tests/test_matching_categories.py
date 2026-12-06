"""Mapeo por reglas de categorías de cadena a la taxonomía maestra (F7).

Rutas reales de Consum, Dia, Aldi, Hiperber y Masymas (2026-12-06).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from matching.categories import map_category  # noqa: E402

CASOS = [
    ('Despensa > Lácteos y huevos > Leche > Entera', 'lacteos.leche'),
    ('Despensa > Lácteos y huevos > Leche > Leche fresca', 'lacteos.leche'),
    ('Despensa > Lácteos y huevos > Huevos > Huevos frescos', 'lacteos.huevos'),
    ('Congelados y helados > Carnes', 'congelados.carne'),
    ('Congelados y helados > Pescados y mariscos > Pescado congelado', 'congelados.pescado'),
    ('Congelados y helados > Helados > Tarrinas', 'congelados.helados'),
    ('Congelados y helados > Pan, churros y porras', 'congelados.postres'),
    ('Congelados y helados > Frutas y Verduras > Patatas', 'congelados.patatas'),
    ('Bebidas > Refrescos > Té', 'bebidas.te_frio'),
    ('Despensa > Desayuno, dulces y café > Infusiones > Té', 'cafe.te'),
    ('Despensa > Desayuno, dulces y café > Infusiones > Otras infusiones', 'cafe.infusiones'),
    ('Bebidas > Aguas > Agua sin gas : botella', 'bebidas.agua'),
    ('Bebidas > Cervezas > Cervezas con alcohol > Ipa y artesana', 'alcohol.cervezas_especiales'),
    ('Bebidas > Cervezas > Cervezas sin alcohol > 0,0 tostada', 'alcohol.cervezas_sin'),
    ('Bazar > Pilas', None),
    ('Bazar > Conservación alimentos y moldes > Papel horno', None),
    ('Droguería y limpieza > Cuidado ropa > Detergente > A máquina líquido', 'limpieza.ropa'),
    ('Droguería y limpieza > Limpieza cocina > Lavavajillas a mano', 'limpieza.lavavajillas'),
    ('Frescos > Charcutería > Embutidos > Chorizo', 'charcuteria.embutidos'),
    ('Frescos > Charcutería > Cocido > Jamón cocido - york', 'charcuteria.jamon_cocido'),
    ('Frescos > Charcutería > Curado > Jamón', 'charcuteria.jamon_curado'),
    ('Frescos > Quesos > Membrillo', 'dulces.mermeladas'),
    ('Despensa > Conservas, aceites y condimentos > Aceite y vinagre > Aceite de oliva intenso y suave', 'aceites.aceites'),
    ('Despensa > Conservas, aceites y condimentos > Conservas pescado > Atún y bonito', 'conservas.atun'),
    ('Despensa > Conservas, aceites y condimentos > Tomate > Tomate frito', 'aceites.tomate'),
    ('Cuidado personal > Maquillaje > Labiales > Barras', 'maquillaje.labios'),
    ('Cuidado personal > Cuidado del cabello > Champú > Cabello normal', 'higiene.champu'),
    ('Cuidado personal > Higiene bucal > Dentífricos', 'higiene.bucal'),
    ('Huevos, leche y mantequilla > Leche sin lactosa y enriquecidas', 'lacteos.leche_sin_lactosa'),
    ('Huevos, leche y mantequilla > Leche', 'lacteos.leche'),
    ('Huevos, leche y mantequilla > Leche condensada y evaporada', 'lacteos.leche_condensada'),
    ('Lacteos y huevos > Leche y bebidas vegetales', 'lacteos.leche'),
    ('Lacteos y huevos > Yogures y postres lacteos', 'yogures.naturales'),
    ('Charcutería > Chopped y mortadela', 'charcuteria.chopped_mortadela'),
    ('Café, cacao e infusiones > Cápsulas compatibles Nespresso', 'cafe.capsulas_nespresso'),
    ('Café, cacao e infusiones > Té', 'cafe.te'),
    ('Platos preparados y pizzas > Gazpachos y salmorejos', 'preparados.gazpacho'),
    ('Cafe cacao e infusiones > Cafe', 'cafe.molido'),
    ('Cafe cacao e infusiones > Tes e infusiones', 'cafe.te'),
    ('Agua y refrescos > Cola', 'bebidas.cola'),
    ('Agua y refrescos > Naranja, limón y lima-limón', 'bebidas.limon'),
    ('Mascotas > Comida de gato', 'mascotas.gatos'),
    ('Verduras > Conservas de verduras', 'verduras.conservas'),
    ('Aperitivos > Frutos secos y semillas', 'aperitivos.frutos_secos'),
    ('Yogures y postres > Natillas, flan y arroz con leche', 'yogures.natillas'),
    ('Infantil > Pañales y toallitas', 'bebe.panales'),
    ('Quesos > Queso rallado', 'charcuteria.queso_curado'),
    ('Pescados y mariscos > Congelado', 'congelados.pescado'),
    ('Frescos > Pescadería > Pescado blanco', 'pescados.frescos'),
    ('Despensa > Panes y tostadas > Pan de molde > Sin corteza', 'panaderia.pan_molde'),
    ('Horno > Pan de horno > Pan común', 'panaderia.pan_fresco'),
    ('Despensa > Desayuno, dulces y café > Galletas > Desayuno y maría', 'galletas.galletas'),
    ('Despensa > Desayuno, dulces y café > Cereales y barritas > Cereales', 'galletas.cereales'),
    ('Higiene y cuidado del cuerpo > Gel de ducha y esponjas', 'higiene.gel'),
    ('Cabello y belleza > Perfumes y colonias mujer', 'higiene.colonias'),
    ('Frescos > Frutas > Plátano y banana', 'frutas.platanos'),
    ('Frescos > Verduras > Tomates', 'verduras.tomates_pimientos'),
    ('Despensa > Aperitivos y frutos secos > Patatas fritas', 'aperitivos.patatas'),
    ("Productos frescos > Carnicería > Al corte", "carnes"),
    ("Bebidas > Bodega > Licores > Cremas", "alcohol.licores"),
    ("Cuidado personal > Cuidado e higiene facial > Limpieza y desmaquilladores", "higiene.facial"),
    ("Panaderia y bolleria > Pan de molde y otras especialidades", "panaderia.pan_molde"),
    ("Despensa > Conservas, aceites y condimentos > Otras conservas", "verduras.conservas"),
    # Discrepancias vistas con EAN compartido (2026-12-06).
    ("Cuidado personal > Productos capilares > Coloración > Retoca raíces", "higiene.tintes"),
    ("Limpieza y Hogar > Accesorios y utensilios limpieza > Estropajos", "limpieza.utensilios"),
    ("Cuidado personal > Productos capilares > Acondicionadores y suavizantes", "higiene.acondicionador"),
    ("Cuidado personal > Gel baño", "higiene.gel"),
    ("Despensa > Desayuno y dulces > Galletas > Galletas chocolate y rellenas", "galletas.galletas"),
    ("Despensa > Desayuno y dulces > Chocolates y Bombones > Snacks de chocolate", "dulces.chocolates"),
    ("Despensa > Desayuno y dulces > Chocolates y Bombones > Tableta chocolate con leche", "dulces.chocolates"),
    ("Despensa > Desayuno y dulces > Cacao > Cremas para untar", "dulces.cremas_cacao"),
    ("Despensa > Desayuno y dulces > Cacao > Cacao soluble", "cafe.cacao"),
    ("Bebidas > Refrescos > Naranja", "bebidas.naranja"),
    ("Bebidas > Zumos y néctares > Néctares  > Sin azúcar", "bebidas.zumos"),
    ("Mascotas > Perros > Snacks", "mascotas.perros"),
    ("Congelados > Platos preparados y pizzas > Pizzas", "congelados.pizzas"),
    ("Despensa > Aceites, condimentos, salsas y azúcares > Especias > Hierbas", "aceites.especias"),
    ("Bebé > Alimentacion infantil > Pouches y yogures", "bebe.snacks"),
    ("Despensa > Lácteos y mantequilla > Bebidas frías", "cafe.frio"),
    ("Despensa > Panes y tostadas > Pan hamburguesa y wrap", "panaderia.pan_hamburguesa"),
    ("Despensa > Aperitivos y frutos secos > Fruta seca", "aperitivos.frutos_secos"),
    ("Platos preparados > Refrigerados > Pasta", "preparados.listos"),
    ("Platos preparados > Preparados refrigerados > Pizzas  ", "preparados.pizza_refri"),
    ("Cuidado personal > Cosmética decorativa > Facial", "maquillaje.bases"),
    ("Bebidas &gt; Refrescos &gt; Cola &gt; Cola light", "bebidas.cola"),
]


@pytest.mark.parametrize("ruta, hoja", CASOS)
def test_mapeo(ruta, hoja):
    assert map_category(ruta) == hoja
