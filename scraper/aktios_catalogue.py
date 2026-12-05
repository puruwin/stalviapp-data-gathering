"""Catálogo regional de Hiperber y Masymas: todas las tiendas de una provincia.

Por cada tienda se recorre el catálogo completo paginado (sin filtrar por
categoría, como Consum). El producto de referencia (tabla products) sale de la
tienda de menor ID que lo tenga; el precio de cada tienda va a
product_availability vía regional_catalogue.import_snapshot. Solo se importan
las tiendas descargadas completas; una tienda fallida deja el run en "failed".
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from urllib.parse import urlencode

from mercadona_catalogue import PROVINCES
from scrapers.models import Category, RawProduct
from scrapers.validators import validate_product

logger = logging.getLogger(__name__)
PAGE_SIZE = 100
MAX_PAGES = 500


def scraper_class(market):
    from scrapers.aktios import HiperberScraper, MasymasScraper
    return {"hiperber": HiperberScraper, "masymas": MasymasScraper}[market]


def fetch_zone(scraper, max_pages=MAX_PAGES):
    """Descarga el catálogo completo de la tienda fijada en el scraper."""
    rows, seen, offset = [], set(), 0
    for _ in range(max_pages):
        query = urlencode({"offset": offset, "limit": PAGE_SIZE, "orderById": 5,
                           "showProducts": "true", "showRecommendations": "false"})
        data = scraper.http.get(f"{scraper.PRODUCT_BASE_URL}?{query}")
        if not isinstance(data, dict):
            raise RuntimeError(f"descarga fallida offset={offset}")
        items, more, total = data.get("products"), data.get("hasMore"), data.get("totalCount")
        if not isinstance(items, list) or type(more) is not bool or type(total) is not int:
            raise RuntimeError("paginación inválida")
        before = len(seen)
        for item in items:
            if not isinstance(item, dict) or item.get("id") is None or not item.get("code"):
                raise RuntimeError("producto sin ID/SKU")
            code = str(item["code"])
            if code not in seen:
                seen.add(code)
                rows.append(item)
        if items and len(seen) == before:
            raise RuntimeError(f"página repetida offset={offset}")
        offset += len(items)
        if not more:
            # totalCount cuenta filas (patrocinados repetidos incluidos).
            if offset < total:
                raise RuntimeError(f"catálogo truncado ({offset}/{total})")
            return rows
        if not items:
            raise RuntimeError("página vacía con hasMore=true")
        scraper.http.delay()
    raise RuntimeError("límite de páginas excedido")


def leaf_category(item, categories, market):
    """Categoría hoja más profunda del menú; si no figura, la nativa del producto."""
    known = [categories[str(c.get("id"))] for c in item.get("categories", []) if str(c.get("id")) in categories]
    if known:
        return max(known, key=lambda c: c.parent_name.count(" > "))
    raw = next((c for c in item.get("categories", []) if c.get("type", 0) == 0), {})
    return Category(str(raw.get("id", "unlisted")), raw.get("name", "Sin categoría publicada"), market.title(), "")


def zones_for_postal_codes(lister, postal_codes):
    """Tiendas que la propia web asigna a cada CP (shipping/area?zipCode= filtra).

    Devuelve las tiendas únicas, cada una con los CP de usuario que sirve.
    """
    zones = {}
    for postal in postal_codes:
        served = lister.list_zones(postal_code=postal)
        if not served:
            logger.warning("%s: ninguna tienda reparte en el CP %s", lister.MARKET, postal)
        for zone in served:
            row = zones.setdefault(zone["zone_id"], {**zone, "served_postal_codes": []})
            row["served_postal_codes"].append(postal)
        lister.http.delay()
    return sorted(zones.values(), key=lambda z: int(z["zone_id"]))


def collect_province(market, province=None, dry_run=False, max_zones=None, postal_codes=None):
    """Recorre las tiendas de una provincia o, con postal_codes, solo las que sirven esos CP."""
    if not postal_codes and province not in PROVINCES:
        raise ValueError(f"Provincia inválida: {province}")
    cls = scraper_class(market)
    lister = cls()
    if postal_codes:
        zones = zones_for_postal_codes(lister, postal_codes)
        scope = f"CP {', '.join(postal_codes)}"
    else:
        zones = lister.list_zones(province=province)
        scope = f"provincia {province}"
    zones = [z for z in zones if z["zip_code"][:2] in PROVINCES]
    if not zones:
        raise RuntimeError(f"{market}: ninguna tienda publicada para {scope}")
    if max_zones:
        zones = zones[:max_zones]
    categories = None
    chosen, observations, zone_rows, province_rows, results = {}, [], [], [], []
    for index, zone in enumerate(zones, start=1):
        scraper = cls(zone=zone)
        started = datetime.now(timezone.utc)
        try:
            if categories is None:
                categories = {c.id: c for c in scraper.get_categories()}
            items = fetch_zone(scraper)
            finished = datetime.now(timezone.utc)
            rejected, zone_products, zone_observations = 0, {}, []
            for item in items:
                try:
                    product = validate_product(scraper.normalize(
                        RawProduct(str(item["code"]), item), leaf_category(item, categories, market),
                        observed_at=started))
                except (ValueError, TypeError, KeyError) as error:
                    rejected += 1
                    logger.warning("%s zona %s SKU %s descartado: %s", market, zone["zone_id"], item.get("code"), error)
                    continue
                if product is None:
                    rejected += 1
                    continue
                zone_products[product.id] = product
                zone_observations.append({
                    "product_id": product.id, "zone_id": zone["zone_id"], "price": product.price,
                    "price_per_unit": product.price_per_unit, "unit": product.unit,
                    "available": True, "observed_at": started.isoformat(),
                })
            if items and rejected > len(items) * 0.02:
                raise RuntimeError(f"{rejected}/{len(items)} productos inválidos")
            for product_id, product in zone_products.items():
                chosen.setdefault(product_id, product)
            observations.extend(zone_observations)
            code = zone["zip_code"][:2]
            served = zone.get("served_postal_codes")
            zone_rows.append({"zone_id": zone["zone_id"], "observed_at": finished.isoformat(),
                              "label": f"{market.title()} · {zone.get('city') or zone['name']}, {PROVINCES[code]}"})
            province_rows.append({"zone_id": zone["zone_id"], "province_code": code,
                                  "province": PROVINCES[code], "postal_codes": served or [zone["zip_code"]],
                                  "evidence_kind": ("tienda_asignada_por_codigo_postal" if served
                                                    else "centro_publicado_en_provincia")})
            results.append({"zone_id": zone["zone_id"], "name": zone["name"], "status": "ok",
                            "products": len(items), "rejected": rejected})
            logger.info("[%d/%d] %s zona %s (%s): %d productos", index, len(zones), market,
                        zone["zone_id"], zone.get("city"), len(items))
        except Exception as error:  # una tienda fallida no invalida las demás
            results.append({"zone_id": zone["zone_id"], "name": zone["name"], "status": "failed", "error": str(error)})
            logger.error("[%d/%d] %s zona %s: %s", index, len(zones), market, zone["zone_id"], error)
        scraper.http.delay()
    failed = [r for r in results if r["status"] == "failed"]
    summary = {
        "market": market, "province": province, "postal_codes": postal_codes, "dry_run": dry_run,
        "zones": len(zones), "completed_zones": len(zone_rows), "failed_zones": len(failed),
        "failed_categories": len(failed), "processed_categories": len(zone_rows),
        "unique_products": len(chosen), "zone_results": results,
        "status": "failed" if failed or not zone_rows else "ok", "persistence": "not_started",
    }
    if dry_run or not zone_rows:
        summary["persistence"] = "skipped"
        return summary, list(chosen.values())
    import db
    from regional_catalogue import import_snapshot
    mapper = lister.category_mapper
    for category in categories.values():
        mapper.register_pending(category)
    db.upsert_categories([{
        "market": market, "external_id": c.id, "name": c.name, "parent_name": c.parent_name,
        "master_category_id": mapper.get_master_category(c, auto_map=True),
    } for c in categories.values()])
    product_stats = db.upsert_products(list(chosen.values()))
    snapshot = import_snapshot(market, zone_rows, province_rows, observations)
    if not failed:
        mapper.save_mappings()
    summary["persistence"] = {**product_stats, "regional": snapshot}
    return summary, list(chosen.values())
