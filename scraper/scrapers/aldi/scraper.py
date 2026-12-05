"""Aldi España: catálogo de la web (Next.js) con el resultado de Algolia embebido.

- Categorías: URLs /productos/... del sitemap de páginas; se usan solo las hojas
  (las que no tienen descendientes en el propio sitemap) y se excluyen árboles
  que no son catálogo de alimentación/droguería (marcas, temporada, bazar...).
- Productos: cada HTML de categoría trae en __NEXT_DATA__ todos los hits de
  Algolia (hitsPerPage 1000) → una petición por categoría, sin paginación.
- Precio nacional de la Península (la propia ficha avisa de Baleares/Canarias).
  Sin EAN; se guarda el número de artículo (KVArticleNumber).
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urlsplit

from ..base import BaseScraper
from ..categories import CategoryMapper
from ..http_client import HttpClient
from ..models import Category, NormalizedProduct, RawProduct

NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S)
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
# "1 l unidad", "500 g unidad", "6 x 1,5 l", "4 x 125 g", "12 unidades"...
SALES_UNIT = re.compile(
    r"(?:(\d+)\s*x\s*)?(\d+(?:[.,]\d+)?)\s*(kg|g|gr|l|cl|ml)\b", re.I)
PIECES = re.compile(r"(\d+)\s*(?:unidades|uds?\.?)\b", re.I)
UNITS = {"kg": ("kg", 1), "g": ("kg", 1000), "gr": ("kg", 1000),
         "l": ("l", 1), "cl": ("l", 100), "ml": ("l", 1000)}


class AldiScraper(BaseScraper):
    MARKET = "aldi"
    BASE_URL = "https://www.aldi.es"
    SITEMAP_URL = BASE_URL + "/sitemaps/.aldi-nord-sitemap-pages.xml"
    PRICE_CONTEXT = "aldi:online:national-peninsula:EUR"
    # Primer segmento tras /productos/ que no es surtido permanente comparable.
    EXCLUDED_ROOTS = {"marcas", "temporada", "bazar", "ofertas", "novedades", "promociones", "juguetes"}
    # Hojas de bazar semanal ("desde-el-2-de-diciembre") y novedades: no son surtido.
    EXCLUDED_LEAF = re.compile(r"^(desde-el-.*|novedades)$")

    def __init__(self, http_client=None, max_products_per_category=None):
        super().__init__(http_client or HttpClient(base_delay=1.5, headers={
            "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-ES,es;q=0.9",
        }))
        self.category_mapper = CategoryMapper(self.MARKET)
        self.max_products_per_category = max_products_per_category

    # ---------- categorías ----------
    @classmethod
    def leaf_category_paths(cls, locs: List[str]) -> List[List[str]]:
        paths = set()
        for loc in locs:
            path = urlsplit(loc.strip()).path
            if not path.startswith("/productos/") or not path.endswith(".html"):
                continue
            parts = tuple(path[len("/productos/"):-len(".html")].split("/"))
            if parts and all(parts) and parts[0] not in cls.EXCLUDED_ROOTS:
                paths.add(parts)
        # Hojas calculadas antes de excluir: un padre cuyos hijos se descartan
        # (juguetes > desde-el-...) no debe convertirse en hoja.
        leaves = [p for p in paths if not any(len(o) > len(p) and o[:len(p)] == p for o in paths)
                  and not cls.EXCLUDED_LEAF.match(p[-1])]
        return [list(p) for p in sorted(leaves)]

    def get_categories(self):
        if self._categories_cache is not None:
            return self._categories_cache
        text = self.http.get_text(self.SITEMAP_URL)
        if not text:
            raise RuntimeError("Aldi: sitemap de páginas no disponible")
        try:
            root = ET.fromstring(text.encode("utf-8"))
        except ET.ParseError as error:
            raise RuntimeError(f"Aldi: sitemap ilegible: {error}") from error
        locs = [el.text or "" for el in root.iter(f"{SITEMAP_NS}loc")]
        leaves = self.leaf_category_paths(locs)
        if not leaves:
            raise RuntimeError("Aldi: sitemap sin categorías de productos")
        # El slug de hoja se repite entre árboles (platos-preparados): el ID es la ruta.
        self._categories_cache = [Category(
            id="/".join(parts), name=self._title(parts[-1]),
            parent_name=" > ".join(self._title(p) for p in parts[:-1]),
            link=f"{self.BASE_URL}/productos/{'/'.join(parts)}.html",
        ) for parts in leaves]
        for category in self._categories_cache:
            self.category_mapper.register_pending(category)
        return self._categories_cache

    @staticmethod
    def _title(slug):
        text = slug.replace("-", " ").strip()
        return text[:1].upper() + text[1:]

    # ---------- productos ----------
    @staticmethod
    def extract_hits(html: str, category_id: str):
        match = NEXT_DATA.search(html or "")
        if not match:
            raise RuntimeError(f"Aldi {category_id}: página sin __NEXT_DATA__")
        props = json.loads(match.group(1)).get("props", {}).get("pageProps", {})
        if not props.get("algoliaState"):
            # Página que solo lista subcategorías, o categoría retirada que redirige
            # a su padre (p. ej. verano/bebidas fuera de temporada): sin productos.
            return []
        index = (props.get("algoliaConfig") or {}).get("indexName")
        initial = (props.get("algoliaState") or {}).get("initialResults") or {}
        if index not in initial:
            # El nombre de índice cambia con la ordenación por defecto; aceptar el único.
            candidates = [k for k in initial if k.endswith("products2")] or list(initial)
            if len(candidates) != 1:
                raise RuntimeError(f"Aldi {category_id}: índice de Algolia no localizado")
            index = candidates[0]
        results = initial[index].get("results") or []
        if not results or not isinstance(results[0].get("hits"), list):
            raise RuntimeError(f"Aldi {category_id}: resultado de Algolia sin hits")
        result = results[0]
        hits, total = result["hits"], result.get("nbHits")
        if result.get("nbPages", 1) > 1 or (isinstance(total, int) and total > len(hits)):
            raise RuntimeError(f"Aldi {category_id}: resultado truncado ({len(hits)}/{total})")
        return hits

    def scrape_plp(self, category):
        html = self.http.get_text(category.link)
        if html is None:
            raise RuntimeError(f"Aldi {category.id}: fallo al descargar {category.link}")
        products = {}
        known = {c.id.rsplit("/", 1)[-1] for c in self._categories_cache or []}
        leaf = category.id.rsplit("/", 1)[-1]
        for hit in self.extract_hits(html, category.id):
            if not isinstance(hit, dict) or not hit.get("objectID"):
                raise RuntimeError(f"Aldi {category.id}: producto sin objectID")
            main = hit.get("mainCategoryID")
            if main and main != leaf and main in known:
                continue  # Se recoge en su categoría principal (evita etiquetarlo como temporada).
            products.setdefault(str(hit["objectID"]), RawProduct(str(hit["objectID"]), hit))
        items = list(products.values())
        if self.max_products_per_category:
            items = items[:self.max_products_per_category]
        return items

    @staticmethod
    def unit_price(sales_unit: Optional[str], price: Optional[float]):
        """€/kg o €/l a partir de "1 l unidad", "6 x 1,5 l"...; si no hay medida, €/ud."""
        if price is None:
            return None, None
        match = SALES_UNIT.search(sales_unit or "")
        if not match:
            pieces = PIECES.search(sales_unit or "")
            count = int(pieces[1]) if pieces and int(pieces[1]) > 0 else 1
            return "ud", round(price / count, 4)
        count = int(match[1]) if match[1] else 1
        unit, divisor = UNITS[match[3].lower()]
        quantity = count * float(match[2].replace(",", ".")) / divisor
        if quantity <= 0:
            return None, None
        return unit, round(price / quantity, 4)

    @staticmethod
    def base_price(current):
        """Precio de referencia publicado por Aldi (basePrice), p. ej. 5,99 €/kg."""
        for entry in current.get("basePrice") or []:
            try:
                value = float(entry.get("basePriceValue"))
            except (TypeError, ValueError):
                continue
            scale = (entry.get("basePriceScale") or "").strip().lower()
            match = re.fullmatch(r"(\d+(?:[.,]\d+)?)?\s*(kg|g|l|ml|cl)", scale)
            if not match or value <= 0:
                continue
            quantity = float((match[1] or "1").replace(",", "."))
            unit, divisor = UNITS[match[2]]
            return unit, round(value * divisor / quantity, 4)
        return None

    def normalize(self, raw_product, category, observed_at=None):
        hit = raw_product.raw_data
        name = (hit.get("name") or "").strip()
        if not name:
            raise ValueError(f"Aldi {raw_product.raw_id}: producto sin nombre")
        if hit.get("isComingSoon") or hit.get("isRecall"):
            return None  # Sin precio vigente o retirado: no es comparable.
        current = hit.get("currentPrice")
        if not current or current.get("priceValue") is None:
            return None  # Aldi no publica online el precio de algunos frescos al peso.
        try:
            price = float(current["priceValue"])
        except (TypeError, ValueError):
            raise ValueError(f"Aldi {raw_product.raw_id}: precio ilegible") from None
        if not price > 0:
            raise ValueError(f"Aldi {raw_product.raw_id}: precio inválido")
        now = observed_at or datetime.now(timezone.utc)
        valid_from = current.get("validFrom")
        if isinstance(valid_from, (int, float)) and valid_from > now.timestamp():
            # Oferta anunciada que aún no está en vigor y sin precio normal publicado.
            return None
        unit, ppu = self.base_price(current) or self.unit_price(hit.get("salesUnit"), price)
        images = [a.get("url") for a in hit.get("assets") or [] if a.get("type") == "primary" and a.get("url")]
        brand = (hit.get("brandName") or "").replace("®", "").replace("™", "").strip() or None
        article = next((r.get("value") for r in hit.get("productReferences") or []
                        if r.get("type") == "KVArticleNumber"), None)
        slug = hit.get("productSlug")
        return NormalizedProduct(
            id=f"{self.MARKET}_{raw_product.raw_id}", name=name, supermarket=self.MARKET,
            category=str(category),
            master_category_id=self.category_mapper.get_master_category(category, auto_map=False),
            price=price, price_per_unit=ppu, unit=unit, brand=brand,
            url=f"{self.BASE_URL}/producto/{slug}.html" if slug else category.link,
            image_url=images[0] if images else "",
            source_metadata={
                "sku": raw_product.raw_id, "article_number": article, "ean": None,
                "price_context": self.PRICE_CONTEXT, "currency": "EUR",
                "observed_at": now.isoformat(), "source_category_id": category.id,
                "sales_unit": hit.get("salesUnit"), "available": hit.get("isAvailable"),
                "price_valid_from": current.get("validFrom"), "price_valid_until": current.get("validUntil"),
                "category_ids": hit.get("categoryIDs"), "main_category_id": hit.get("mainCategoryID"),
                "is_freezing": hit.get("isFreezing"),
            },
        )

    def save_category_mappings(self):
        self.category_mapper.save_mappings()
