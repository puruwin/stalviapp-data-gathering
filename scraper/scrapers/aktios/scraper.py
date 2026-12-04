"""Cadenas sobre la plataforma Aktios ("TOL"): Hiperber y Masymas (Juan Fornés).

Comparten API con Consum (menú, catálogo paginado, EAN, precios en euros aunque
el campo se llame centAmount). Diferencias: el precio y el surtido dependen de la
tienda, así que se envía siempre la zona (X-TOL-ZONE / X-TOL-SHIPPING-ZONE), y la
unidad del precio de referencia viene como texto libre ("LT", "Litro", "KG"...).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional
from urllib.parse import urlencode

from ..consum.scraper import ConsumScraper
from ..http_client import HttpClient

USER_AGENT = "Stalviapp/0.1 (catalogue scraper)"

# Unidad de referencia publicada -> unidad normalizada (mismo vocabulario que Consum).
UNIT_ALIASES = {
    "lt": "l", "l": "l", "litro": "l", "litros": "l",
    "kg": "kg", "kilo": "kg", "kilos": "kg", "kilogramo": "kg", "kilogramos": "kg",
    "u": "ud", "ud": "ud", "un": "ud", "und": "ud", "unidad": "ud", "unidades": "ud",
    "docena": "docena", "lavado": "lavado", "lv": "lavado",
    "m": "m", "metro": "m", "metros": "m",
}
# Submúltiplos: "100gr" → kg con el importe ×10.
WEIGHT_VOLUME = {"g": ("kg", 1000), "gr": ("kg", 1000), "grs": ("kg", 1000), "gramos": ("kg", 1000),
                 "ml": ("l", 1000), "cl": ("l", 100)}
# priceUnitType de los artículos al peso: el importe viene por esa unidad (p. ej. por gramo).
SOLD_BY_WEIGHT = {"gr": 1, "g": 1, "kg": 1000, "kilo": 1000}


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower().rstrip(".")


def real_zones(groups, province: Optional[str] = None) -> List[Dict]:
    """Una entrada por tienda real, con sus rutas de reparto (reparto a domicilio primero).

    Si se indica provincia (2 dígitos), solo tiendas cuyo CP publicado está en ella.
    """
    if not isinstance(groups, list):
        raise ValueError("Aktios: listado de zonas inválido")
    zones: Dict[str, Dict] = {}
    for group in groups:
        for area in group.get("shippingAreas", []) or []:
            zone = area.get("zone") or {}
            address = zone.get("address") or {}
            identity = str(zone.get("id", ""))
            postal = str(address.get("zipCode", "")).strip()
            name = zone.get("name") or ""
            if (not area.get("enabled") or not identity.isdigit() or identity == "0"
                    or not area.get("shippingZoneId")
                    or not (postal.isdigit() and len(postal) == 5)
                    or any(w in name.lower() for w in ("test", "prueba"))):
                continue
            if province and not postal.startswith(province):
                continue
            row = zones.setdefault(identity, {
                "zone_id": identity, "shipping_zone_ids": [], "name": name,
                "zip_code": postal, "city": address.get("city"),
                "province": group.get("groupName"),
            })
            shipping = str(area["shippingZoneId"])
            if shipping not in row["shipping_zone_ids"]:
                if area.get("deliveryTypeId") == "D":
                    row["shipping_zone_ids"].insert(0, shipping)
                else:
                    row["shipping_zone_ids"].append(shipping)
    return sorted(zones.values(), key=lambda z: int(z["zone_id"]))


class AktiosScraper(ConsumScraper):
    """Recorrido por categorías hoja de una sola tienda (la que sirve el CP dado)."""

    MARKET = "aktios"
    BASE_URL = ""
    PRICE_CONTEXT = "aktios:online:zone-unresolved:EUR"
    # Árbol virtual "Ofertas" (99999 y 99999x en Hiperber) que duplica el catálogo.
    VIRTUAL_ID_PREFIX = "99999"
    DEFAULT_POSTAL_CODE = "03001"

    def __init__(self, http_client=None, max_products_per_category=None,
                 postal_code=None, zone=None):
        self.CATEGORIES_URL = self.BASE_URL + "/api/rest/V1.0/shopping/category/menu"
        self.PRODUCT_BASE_URL = self.BASE_URL + "/api/rest/V1.0/catalog/product"
        self.SHIPPING_URL = self.BASE_URL + "/api/rest/V1.0/shipping/area"
        super().__init__(http_client or self.make_http(), max_products_per_category)
        self.postal_code = postal_code or self.DEFAULT_POSTAL_CODE
        self.zone = None
        if zone:
            self.set_zone(zone)

    @classmethod
    def make_http(cls, zone=None, shipping_zone=None, base_delay=1.0):
        headers = {
            "User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*",
            "Accept-Language": "es-ES,es;q=0.9", "Referer": cls.BASE_URL + "/",
            "X-TOL-LOCALE": "es", "X-TOL-CURRENCY": "EUR", "X-TOL-CHANNEL": "1",
        }
        if zone:
            headers.update({"X-TOL-ZONE": str(zone), "X-TOL-SHIPPING-ZONE": str(shipping_zone)})
        return HttpClient(base_delay=base_delay, headers=headers)

    def set_zone(self, zone: Dict) -> None:
        """Fija la tienda: todas las peticiones siguientes llevan sus cabeceras."""
        if not zone.get("shipping_zone_ids"):
            raise ValueError(f"{self.MARKET}: zona {zone.get('zone_id')} sin rutas de reparto")
        self.zone = zone
        self.PRICE_CONTEXT = self.price_context = f"{self.MARKET}:online:zone-{zone['zone_id']}:EUR"
        self.http.session.headers.update({
            "X-TOL-ZONE": zone["zone_id"], "X-TOL-SHIPPING-ZONE": zone["shipping_zone_ids"][0],
        })

    def list_zones(self, postal_code=None, province=None) -> List[Dict]:
        query = {"shippingMethod": "D,X,T,L"}
        if postal_code:
            query["zipCode"] = postal_code
        data = self.http.get(f"{self.SHIPPING_URL}?{urlencode(query)}")
        return real_zones(data, province)

    def resolve_zone(self) -> Dict:
        if self.zone is None:
            zones = self.list_zones(postal_code=self.postal_code)
            if not zones:
                raise RuntimeError(f"{self.MARKET}: sin tienda que sirva el CP {self.postal_code}")
            self.set_zone(zones[0])
        return self.zone

    def get_categories(self):
        # Sin zona el servidor responde con una tienda por defecto y otro surtido.
        self.resolve_zone()
        if self._categories_cache is None:
            categories = [c for c in super().get_categories()
                          if not c.id.startswith(self.VIRTUAL_ID_PREFIX)]
            if not categories:
                raise RuntimeError(f"{self.MARKET}: menú sin categorías de catálogo")
            self._categories_cache = categories
        return self._categories_cache

    @staticmethod
    def _reference_unit(label, amount):
        """Etiqueta libre de Aktios ("LT", "Litro", "Kilo", "100gr") → (unidad, importe por unidad)."""
        key = _plain(label or "")
        if not key:
            return None, amount
        match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*([a-z]+)", key)
        quantity = 1.0
        if match:
            quantity, key = float(match[1].replace(",", ".")), match[2]
        unit = UNIT_ALIASES.get(key)
        if unit is None and key in WEIGHT_VOLUME:
            unit, divisor = WEIGHT_VOLUME[key]
            quantity /= divisor
        if unit is None:
            return (label or "").strip(), amount
        if quantity <= 0:
            return unit, None
        return unit, round(amount / quantity, 4) if amount is not None else None

    def normalize(self, raw_product, category, observed_at=None):
        product = super().normalize(raw_product, category, observed_at)
        meta = product.source_metadata
        prices = raw_product.raw_data.get("priceData") or {}
        sale_unit = _plain(prices.get("priceUnitType") or "")
        if sale_unit in SOLD_BY_WEIGHT:
            # Venta al peso: centAmount es €/g (o €/kg). Precio = la compra mínima
            # (p. ej. 50 g); la comparación se hace con price_per_unit (€/kg).
            try:
                grams = float(prices.get("minimumUnit") or 0) * SOLD_BY_WEIGHT[sale_unit]
            except (TypeError, ValueError):
                grams = 0
            if grams <= 0:
                raise ValueError(f"{self.MARKET} {raw_product.raw_id}: venta al peso sin cantidad mínima")
            product.price = round(product.price * grams / SOLD_BY_WEIGHT[sale_unit], 2)
            meta.update(sold_by_weight=True, sale_quantity_g=grams)
        if self.zone:
            meta["price_scope"] = {
                "zone_id": self.zone["zone_id"], "shipping_zone_id": self.zone["shipping_zone_ids"][0],
                "city": self.zone.get("city"), "zip_code": self.zone.get("zip_code"),
                "label": f"Precio online de referencia · {self.zone.get('city') or self.zone['zone_id']}",
            }
        return product


class HiperberScraper(AktiosScraper):
    MARKET = "hiperber"
    BASE_URL = "https://tienda.hiperber.com"


class MasymasScraper(AktiosScraper):
    MARKET = "masymas"
    BASE_URL = "https://tienda.masymas.com"
