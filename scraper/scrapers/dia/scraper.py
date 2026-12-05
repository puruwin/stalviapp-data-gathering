"""Dia: API JSON de la web, protegida por Akamai.

Frágil por diseño: requiere huella TLS de navegador (curl_cffi impersonate) y
se visita antes la portada para obtener las cookies de Akamai. Un 403/429
persistente se trata como bloqueo: se aborta el recorrido completo (sin seguir
golpeando la web) y el run queda en "failed" con blocked=true para que el
orquestador alerte. No se persiste nada de un recorrido incompleto.

robots.txt: solo se usan menu-data y plp-back (nada de /products/, búsqueda,
filtros ni ordenaciones).
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from ..base import BaseScraper
from ..categories import CategoryMapper
from ..models import Category, NormalizedProduct, RawProduct

logger = logging.getLogger(__name__)

MEASURE_UNITS = {"KILO": "kg", "KG": "kg", "LITRO": "l", "L": "l", "LT": "l",
                 "UNIDAD": "ud", "UD": "ud", "UNIDADES": "ud", "DOCENA": "docena",
                 "METRO": "m", "LAVADO": "lavado", "DOSIS": "dosis"}


class DiaHtmlPage(RuntimeError):
    """La API devolvió la página HTML normal de Dia (p. ej. enlace de categoría viejo)."""

    def __init__(self, url, html):
        super().__init__(f"Dia: página HTML en lugar de JSON en {url}")
        # En el estado embebido las barras vienen escapadas: "\/cabello-y-perfumeria\/...".
        match = re.search(r'"currentCategoryUrl"\s*:\s*"((?:\\/|/)[^"]+)"', html or "")
        self.canonical_path = match.group(1).replace("\\/", "/") if match else None


class DiaBlockedError(RuntimeError):
    """Akamai (u otro antibot) rechaza las peticiones: abortar todo el recorrido."""
    blocked = True


class DiaHttpClient:
    """Cliente mínimo con la misma interfaz que HttpClient (get/delay) sobre curl_cffi."""

    BASE_URL = "https://www.dia.es"

    # 1,5 s entre peticiones provocó el desafío de Akamai a los ~11 min (VPS, 05-dic).
    def __init__(self, base_delay: float = 3.0, timeout: int = 30, max_retries: int = 4,
                 impersonate: str = "chrome", session=None, challenge_wait: float = 15.0):
        self.base_delay = base_delay
        self.challenge_wait = challenge_wait
        self.timeout = timeout
        self.max_retries = max_retries
        self.impersonate = impersonate
        self._session = session
        self._warmed = False
        self._cache: Dict[str, Any] = {}

    @property
    def session(self):
        if self._session is None:
            try:
                from curl_cffi import requests as curl_requests
            except ImportError as error:  # aislado: solo afecta a Dia
                raise RuntimeError("Dia requiere curl_cffi (pip install -r requirements.txt)") from error
            self._session = curl_requests.Session(impersonate=self.impersonate)
        return self._session

    def warm_up(self) -> None:
        """Visita la portada para obtener las cookies de Akamai."""
        if self._warmed:
            return
        response = self.session.get(self.BASE_URL + "/", timeout=self.timeout)
        if response.status_code in (403, 429):
            raise DiaBlockedError(f"Dia: portada rechazada (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise RuntimeError(f"Dia: portada HTTP {response.status_code}")
        self._warmed = True
        time.sleep(self.base_delay)

    def get(self, url: str, use_cache: bool = False, referer: Optional[str] = None):
        if use_cache and url in self._cache:
            return self._cache[url]
        self.warm_up()
        headers = {"Accept": "application/json, text/plain, */*",
                   "Referer": referer or self.BASE_URL + "/"}
        last = None
        for attempt in range(self.max_retries):
            try:
                response = self.session.get(url, headers=headers, timeout=self.timeout)
            except Exception as error:  # errores de red de curl_cffi
                last = str(error)
                time.sleep(2 ** attempt)
                continue
            status = response.status_code
            if status in (403, 429):
                last = f"HTTP {status}"
                self._challenge(attempt, url, last)
                continue
            if status >= 500:
                last = f"HTTP {status}"
                time.sleep(2 ** attempt)
                continue
            if status >= 400:
                raise RuntimeError(f"Dia: HTTP {status} en {url}")
            try:
                data = response.json()
            except ValueError:
                text = getattr(response, "text", "") or ""
                if "Supermercados DIA" in text or "currentCategoryUrl" in text:
                    # Página real de Dia, no un desafío: no tiene sentido reintentar.
                    raise DiaHtmlPage(url, text)
                # Akamai a veces responde 200 con una página HTML de desafío:
                # se trata igual que un 403 (cookies nuevas, pausa y reintento).
                last = "respuesta no JSON (posible desafío antibot)"
                self._challenge(attempt, url, last)
                continue
            if use_cache:
                self._cache[url] = data
            return data
        raise RuntimeError(f"Dia: fallo tras {self.max_retries} intentos ({last}) en {url}")

    def _challenge(self, attempt: int, url: str, reason: str) -> None:
        """Respuesta antibot: en el último intento se declara bloqueo; si no,
        se descartan las cookies, se espera y se vuelve a pasar por la portada."""
        if attempt == self.max_retries - 1:
            raise DiaBlockedError(f"Dia: bloqueado ({reason}) en {url}")
        logger.warning("Dia: %s en %s; renovando cookies (intento %d)", reason, url, attempt + 1)
        cookies = getattr(self.session, "cookies", None)
        if cookies is not None and hasattr(cookies, "clear"):
            cookies.clear()
        self._warmed = False
        time.sleep(self.challenge_wait * (attempt + 1))
        self.warm_up()

    def delay(self) -> None:
        time.sleep(self.base_delay)


class DiaScraper(BaseScraper):
    MARKET = "dia"
    BASE_URL = "https://www.dia.es"
    MENU_URL = BASE_URL + "/api/v1/common-aggregator/menu-data"
    PLP_URL = BASE_URL + "/api/v1/plp-back/reduced"
    # Precio online observado sin CP: igual entre 03001 y 28001 en la muestra.
    PRICE_CONTEXT = "dia:online:national:EUR"
    MAX_PAGES = 200
    # Bloques que repiten productos de las categorías permanentes: se recorren al final.
    SEASONAL = re.compile(r"navidad|novedad|oferta|black friday|promoc|temporada", re.I)

    def __init__(self, http_client=None, max_products_per_category=None):
        super().__init__(http_client or DiaHttpClient())
        self.category_mapper = CategoryMapper(self.MARKET)
        self.max_products_per_category = max_products_per_category

    def get_categories(self):
        if self._categories_cache is not None:
            return self._categories_cache
        data = self.http.get(self.MENU_URL, use_cache=True)
        roots = data.get("categories") if isinstance(data, dict) else None
        if not isinstance(roots, list) or not roots:
            raise RuntimeError("Dia: menú ausente o con formato inesperado")
        categories: Dict[str, Category] = {}

        def visit(node, parents):
            if not isinstance(node, dict) or not node.get("id") or not node.get("link") or not node.get("name"):
                raise RuntimeError("Dia: categoría inválida en el menú")
            # El primer hijo "Todo X" repite el enlace del padre: se descarta.
            children = [c for c in node.get("children") or [] if c.get("link") != node["link"]]
            if children:
                for child in children:
                    visit(child, parents + (node["name"],))
            else:
                categories.setdefault(node["link"], Category(
                    id=str(node["id"]), name=node["name"], parent_name=" > ".join(parents),
                    link=self.BASE_URL + node["link"]))

        for root in roots:
            visit(root, ())
        if not categories:
            raise RuntimeError("Dia: menú sin categorías")
        self._categories_cache = sorted(
            categories.values(), key=lambda c: bool(self.SEASONAL.search(f"{c.parent_name} {c.name}")))
        for category in self._categories_cache:
            self.category_mapper.register_pending(category)
        return self._categories_cache

    def scrape_plp(self, category):
        path = category.link[len(self.BASE_URL):]
        products: Dict[str, RawProduct] = {}
        total_items = None
        for page in range(1, self.MAX_PAGES + 1):
            try:
                data = self.http.get(f"{self.PLP_URL}{path}?page={page}", referer=category.link)
            except DiaHtmlPage as page_error:
                # El menú puede conservar la ruta antigua de una categoría renombrada
                # (L2147: /cabello-y-belleza/ → /cabello-y-perfumeria/). Se usa la canónica.
                new_path = page_error.canonical_path
                if page != 1 or not new_path or new_path == path:
                    raise RuntimeError(f"Dia {category.id}: {page_error}") from None
                logger.warning("Dia %s: ruta del menú obsoleta %s → %s", category.id, path, new_path)
                path = new_path
                data = self.http.get(f"{self.PLP_URL}{path}?page={page}", referer=self.BASE_URL + path)
            if not isinstance(data, dict):
                raise RuntimeError(f"Dia {category.id}: fallo al descargar page={page}")
            items, pagination = data.get("plp_items"), data.get("pagination") or {}
            total_pages, total_items = pagination.get("total_pages"), data.get("total_items")
            if not isinstance(items, list) or type(total_pages) is not int or type(total_items) is not int:
                raise RuntimeError(f"Dia {category.id}: respuesta de paginación inválida")
            before = len(products)
            for item in items:
                sku = item.get("sku_id") or item.get("object_id") if isinstance(item, dict) else None
                if not sku:
                    raise RuntimeError(f"Dia {category.id}: producto sin SKU")
                products.setdefault(str(sku), RawProduct(str(sku), item))
            if items and len(products) == before:
                raise RuntimeError(f"Dia {category.id}: página repetida page={page}")
            limit = self.max_products_per_category
            if limit and len(products) >= limit:
                return list(products.values())[:limit]
            if page >= total_pages or not items:
                break
            self.http.delay()
        else:
            raise RuntimeError(f"Dia {category.id}: límite de páginas excedido")
        if total_items is not None and len(products) < total_items:
            raise RuntimeError(f"Dia {category.id}: catálogo truncado ({len(products)}/{total_items})")
        return list(products.values())

    @staticmethod
    def _number(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number >= 0 else None

    def normalize(self, raw_product, category, observed_at=None):
        item = raw_product.raw_data
        name = (item.get("display_name") or "").strip()
        if not name:
            raise ValueError(f"Dia {raw_product.raw_id}: producto sin nombre")
        prices = item.get("prices") or {}
        price = self._number(prices.get("price"))
        ppu = self._number(prices.get("price_per_unit"))
        if not price:
            raise ValueError(f"Dia {raw_product.raw_id}: precio ausente o inválido")
        regular = self._number(prices.get("strikethrough_price"))
        # El precio Club exige tarjeta: como en Consum, se compara el precio
        # directo para cualquiera. Las promociones abiertas sí se aplican.
        if prices.get("is_club_price") and regular and regular > price:
            if ppu is not None:
                ppu = round(ppu * regular / price, 4)
            price = regular
        unit_label = (prices.get("measure_unit") or "").strip().upper()
        unit = MEASURE_UNITS.get(unit_label, unit_label.lower() or None)
        now = observed_at or datetime.now(timezone.utc)
        image = item.get("image") or ""
        return NormalizedProduct(
            id=f"{self.MARKET}_{raw_product.raw_id}", name=name, supermarket=self.MARKET,
            category=str(category),
            master_category_id=self.category_mapper.get_master_category(category, auto_map=False),
            price=price, price_per_unit=ppu, unit=unit, brand=(item.get("brand") or "").strip() or None,
            url=self.BASE_URL + item["url"] if item.get("url") else category.link,
            image_url=self.BASE_URL + image if image.startswith("/") else image,
            source_metadata={
                "sku": raw_product.raw_id, "ean": None,
                "price_context": self.PRICE_CONTEXT, "currency": prices.get("currency", "EUR"),
                "observed_at": now.isoformat(), "source_category_id": category.id,
                "prices": prices, "units_in_stock": item.get("units_in_stock"),
                "selected_price": "regular" if prices.get("is_club_price") else
                                  "promo" if prices.get("is_promo_price") else "regular",
            },
        )

    def save_category_mappings(self):
        self.category_mapper.save_mappings()
