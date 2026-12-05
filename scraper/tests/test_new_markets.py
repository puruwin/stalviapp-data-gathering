"""Conectores Hiperber/Masymas (Aktios), Aldi y Dia.

Fixtures recortadas de respuestas reales capturadas desde la VPS el 2026-12-04.
Sintéticos: el envoltorio HTML de Aldi (los hits son reales), el producto con
precio Club de Dia (page 2) y las tiendas cerrada/test del listado de zonas.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aktios_catalogue
import main
from scrapers.aktios import HiperberScraper, MasymasScraper, real_zones
from scrapers.aldi import AldiScraper
from scrapers.dia import DiaBlockedError, DiaHtmlPage, DiaHttpClient, DiaScraper
from scrapers.models import Category, RawProduct

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)


def load(path):
    return json.loads((FIX / path).read_text())


class FakeHTTP:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []
        self._cache = {}
        self.session = type("S", (), {"headers": {}})()

    def _next(self, url):
        self.urls.append(url)
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def get(self, url, use_cache=False, **kwargs):
        if use_cache and url in self._cache:
            return self._cache[url]
        data = self._next(url)
        if use_cache:
            self._cache[url] = data
        return data

    def get_text(self, url):
        return self._next(url)

    def delay(self):
        pass


ZONE = {"zone_id": "46", "shipping_zone_ids": ["46D"], "name": "Mutxamel",
        "zip_code": "03110", "city": "Mutxamel"}
WATER = Category("10101", "Aguas sin gas", "Bebidas > Aguas", "")


# ---------- Aktios ----------

def test_zones_keep_real_stores_of_province_with_home_delivery_first():
    zones = real_zones(load("aktios/shipping_area.json"), province="03")
    assert [z["zone_id"] for z in zones] == ["16", "46"]
    assert zones[1]["shipping_zone_ids"] == ["46D", "46T"]
    assert len(real_zones(load("aktios/shipping_area.json"))) == 3  # + Murcia


def test_aktios_sends_zone_headers_and_skips_offers_tree():
    http = FakeHTTP([load("aktios/shipping_area.json"), load("aktios/menu.json")])
    scraper = HiperberScraper(http)
    categories = scraper.get_categories()
    assert [c.id for c in categories] == ["10101"]
    assert str(categories[0]) == "Bebidas > Aguas > Aguas sin gas"
    assert "zipCode=03001" in http.urls[0]
    # Primera tienda devuelta para el CP (ordenadas por ID).
    assert http.session.headers["X-TOL-ZONE"] == "16"
    assert http.session.headers["X-TOL-SHIPPING-ZONE"] == "16D"
    assert scraper.price_context == "hiperber:online:zone-16:EUR"


def test_hiperber_applies_immediate_offer_and_normalizes_lt_unit():
    scraper = HiperberScraper(FakeHTTP([]), zone=ZONE)
    raw = load("aktios/hiperber_products.json")["products"]
    offer = scraper.normalize(RawProduct("1074", raw[0]), WATER, observed_at=NOW)
    assert (offer.id, offer.price, offer.price_per_unit, offer.unit) == ("hiperber_1074", 0.75, 0.5, "l")
    assert offer.source_metadata["ean"] == "8410128000400"
    assert offer.source_metadata["price_context"] == "hiperber:online:zone-46:EUR"
    assert offer.source_metadata["price_scope"]["zone_id"] == "46"
    assert offer.brand == "BEZOYA"
    plain = scraper.normalize(RawProduct("637", raw[1]), WATER, observed_at=NOW)
    assert (plain.price, plain.price_per_unit, plain.unit) == (0.79, 0.4, "l")


def test_masymas_unit_label_litro_and_expired_offer_is_ignored():
    scraper = MasymasScraper(FakeHTTP([]), zone=ZONE)
    raw = load("aktios/masymas_products.json")["products"]
    cat = Category("64010102", "Aceite oliva intenso y suave", "Despensa > Aceites", "")
    product = scraper.normalize(RawProduct("1007", raw[1]), cat, observed_at=NOW)
    assert (product.price, product.unit) == (3.98, "l")
    later = scraper.normalize(RawProduct("1007", raw[1]), cat,
                              observed_at=datetime(2026, 12, 20, tzinfo=timezone.utc))
    assert later.price == 4.69  # la oferta inmediata terminó el 10/12
    assert product.image_url.startswith("https://cdn-fornes.aktiosdigitalservices.com/")


def test_province_collection_keeps_complete_zones_only(monkeypatch):
    zones = real_zones(load("aktios/shipping_area.json"), province="03")
    page = load("aktios/hiperber_products.json")

    class Scraper(HiperberScraper):
        def __init__(self, http_client=None, zone=None, **kw):
            # La primera tienda (16) descarga el menú y cae en el catálogo;
            # la segunda reutiliza las categorías ya cargadas.
            responses = ([load("aktios/menu.json"), RuntimeError("caída")]
                         if zone and zone["zone_id"] == "16" else [page])
            super().__init__(FakeHTTP(responses), zone=zone, **kw)

        def list_zones(self, postal_code=None, province=None):
            return zones

    monkeypatch.setattr(aktios_catalogue, "scraper_class", lambda market: Scraper)
    summary, products = aktios_catalogue.collect_province("hiperber", "03", dry_run=True)
    assert summary["status"] == "failed" and summary["failed_zones"] == 1
    assert summary["completed_zones"] == 1 and summary["unique_products"] == 2
    assert {p.source_metadata["price_scope"]["zone_id"] for p in products} == {"46"}
    assert {p.category for p in products} == {"Bebidas > Aguas > Aguas sin gas"}


def test_sold_by_weight_price_is_minimum_purchase_and_ppu_per_kg():
    item = load("aktios/masymas_products.json")["products"][0]
    item["priceData"].update(priceUnitType="gr", unitPriceUnitType="Kilo", minimumUnit=50.0, intervalUnit=50.0,
                             prices=[{"id": "PRICE", "toDate": "2099-12-31T22:59:59Z",
                                      "value": {"centAmount": 0.01395, "centUnitAmount": 13.95}}])
    product = MasymasScraper(FakeHTTP([]), zone=ZONE).normalize(
        RawProduct("1064", item), WATER, observed_at=NOW)
    assert (product.price, product.price_per_unit, product.unit) == (0.70, 13.95, "kg")
    assert product.source_metadata["sold_by_weight"] is True
    assert product.source_metadata["sale_quantity_g"] == 50


@pytest.mark.parametrize("label,amount,expected", [
    ("LT", 0.5, ("l", 0.5)), ("Litro", 4.5, ("l", 4.5)), ("Kilo", 13.95, ("kg", 13.95)),
    ("100gr", 33.5, ("kg", 335.0)), ("Unidad", 1.0, ("ud", 1.0)), ("lavado", 0.2, ("lavado", 0.2)),
    ("", 1.0, (None, 1.0)),
])
def test_aktios_reference_units(label, amount, expected):
    assert HiperberScraper._reference_unit(label, amount) == expected


def test_full_catalogue_detects_truncation():
    page = load("aktios/hiperber_products.json")
    page["totalCount"] = 5
    scraper = HiperberScraper(FakeHTTP([page]), zone=ZONE)
    with pytest.raises(RuntimeError, match="truncado"):
        aktios_catalogue.fetch_zone(scraper)


# ---------- Aldi ----------

def test_aldi_categories_are_leaves_without_brand_tree():
    http = FakeHTTP([(FIX / "aldi/sitemap_pages.xml").read_text()])
    categories = AldiScraper(http).get_categories()
    assert [c.id for c in categories] == [
        "lacteos-y-huevos/huevos", "lacteos-y-huevos/leche-y-bebidas-vegetales", "panaderia"]
    leche = categories[1]
    assert leche.link == "https://www.aldi.es/productos/lacteos-y-huevos/leche-y-bebidas-vegetales.html"
    assert leche.parent_name == "Lacteos y huevos"


def test_aldi_reads_algolia_hits_from_next_data_and_normalizes():
    html = (FIX / "aldi/categoria_leche.html").read_text()
    scraper = AldiScraper(FakeHTTP([html]))
    cat = Category("leche-y-bebidas-vegetales", "Leche", "Lácteos", "https://www.aldi.es/productos/x.html")
    products = scraper.scrape_category(cat)
    assert [p.id for p in products] == ["aldi_970000", "aldi_872200"]  # "próximamente" fuera
    almond = products[0]
    assert (almond.price, almond.price_per_unit, almond.unit, almond.brand) == (1.05, 1.05, "l", "MYVAY")
    assert almond.url == "https://www.aldi.es/producto/bebida-de-almendras-970000.html"
    assert almond.image_url.endswith("bebida_de_almendras_2024_cw05")
    assert almond.source_metadata["article_number"] == "9700"


def test_aldi_skips_weekly_bazaar_and_leaves_products_to_their_main_category():
    locs = ["https://www.aldi.es/productos/bazar-semanal/desde-el-2-de-diciembre.html",
            "https://www.aldi.es/productos/bazar-semanal.html",
            "https://www.aldi.es/productos/gourmet/platos-preparados.html",
            "https://www.aldi.es/productos/congelados/platos-preparados.html"]
    assert AldiScraper.leaf_category_paths(locs) == [
        ["congelados", "platos-preparados"], ["gourmet", "platos-preparados"]]
    html = (FIX / "aldi/categoria_leche.html").read_text()
    scraper = AldiScraper(FakeHTTP([html]))
    scraper._categories_cache = [Category("lacteos/leche-y-bebidas-vegetales", "L", "", ""),
                                 Category("navidad/regalos", "R", "", "https://www.aldi.es/productos/navidad/regalos.html")]
    # Solo queda el hit sin categoría principal.
    assert [r.raw_id for r in scraper.scrape_plp(scraper._categories_cache[1])] == ["555"]


def test_aldi_rejects_truncated_algolia_result():
    html = (FIX / "aldi/categoria_leche.html").read_text().replace('"nbHits": 3', '"nbHits": 1500')
    with pytest.raises(RuntimeError, match="truncado"):
        AldiScraper.extract_hits(html, "x")


@pytest.mark.parametrize("sales_unit,price,expected", [
    ("1 l unidad", 1.05, ("l", 1.05)),
    ("500 g unidad", 2.0, ("kg", 4.0)),
    ("6 x 1,5 l", 3.0, ("l", 0.3333)),
    ("33 cl", 0.66, ("l", 2.0)),
    ("12 unidades", 2.4, ("ud", 0.2)),
    ("unidad", 1.5, ("ud", 1.5)),
])
def test_aldi_unit_price(sales_unit, price, expected):
    assert AldiScraper.unit_price(sales_unit, price) == expected


# ---------- Dia ----------

def test_dia_menu_skips_todo_children():
    categories = DiaScraper(FakeHTTP([load("dia/menu.json")])).get_categories()
    assert [c.id for c in categories] == ["L2027", "L2051", "L999"]
    assert categories[1].link == "https://www.dia.es/huevos-leche-y-mantequilla/leche/c/L2051"
    assert str(categories[1]) == "Huevos, leche y mantequilla > Leche"


def test_dia_seasonal_categories_go_last():
    menu = load("dia/menu.json")
    menu["categories"].insert(0, {"id": "L2225", "link": "/navidad/c/L2225", "name": "Navidad", "children": []})
    categories = DiaScraper(FakeHTTP([menu])).get_categories()
    assert categories[-1].id == "L2225"


def test_duplicate_product_keeps_first_category(monkeypatch):
    first, seasonal = Category("A", "Leche", "", "x"), Category("B", "Navidad", "", "y")
    page = load("dia/plp_page2.json")
    page["pagination"]["page_number"] = 1
    page["pagination"]["total_pages"] = 1
    page["total_items"] = 1

    class One(DiaScraper):
        def get_categories(self):
            return [first, seasonal]

    monkeypatch.setattr(main, "get_scraper", lambda market, max_products=None: One(FakeHTTP([page, page])))
    products = main.run_scraper("dia", dry_run=True)
    assert [(p.id, p.category) for p in products] == [("dia_111", str(first))]


def test_dia_paginates_and_uses_regular_price_instead_of_club():
    http = FakeHTTP([load("dia/plp_page1.json"), load("dia/plp_page2.json")])
    cat = Category("L2051", "Leche", "Huevos", "https://www.dia.es/huevos-leche-y-mantequilla/leche/c/L2051")
    products = DiaScraper(http).scrape_category(cat)
    assert http.urls[0] == "https://www.dia.es/api/v1/plp-back/reduced/huevos-leche-y-mantequilla/leche/c/L2051?page=1"
    assert [p.id for p in products] == ["dia_504P6", "dia_73678P6", "dia_111"]
    first, club = products[0], products[2]
    assert (first.price, first.price_per_unit, first.unit) == (4.98, 0.83, "l")
    assert first.image_url == "https://www.dia.es/product_images/504P6/504P6_ISO_0_ES.jpg"
    assert (club.price, club.price_per_unit) == (1.2, 1.2)
    assert club.source_metadata["prices"]["is_club_price"] is True


def test_dia_detects_truncated_category():
    page = load("dia/plp_page1.json")
    page["pagination"]["total_pages"] = 1
    cat = Category("L2051", "Leche", "", "https://www.dia.es/x/c/L2051")
    with pytest.raises(RuntimeError, match="truncado"):
        DiaScraper(FakeHTTP([page])).scrape_plp(cat)


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code, self.payload = status, payload

    def json(self):
        if self.payload is None:
            raise ValueError("html")
        return self.payload


class FakeSession:
    def __init__(self, statuses):
        self.statuses, self.urls = list(statuses), []

    def get(self, url, **kwargs):
        self.urls.append(url)
        return self.statuses.pop(0)


def test_dia_client_raises_blocked_on_persistent_403(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    ok = FakeResponse(200, {})
    session = FakeSession([ok, FakeResponse(403), ok, FakeResponse(403), ok, FakeResponse(403)])
    client = DiaHttpClient(session=session, max_retries=3)
    with pytest.raises(DiaBlockedError):
        client.get("https://www.dia.es/api/v1/common-aggregator/menu-data")
    assert session.urls[0] == "https://www.dia.es/"


def test_dia_client_retries_html_challenge_then_blocks(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    home, html = FakeResponse(200, {}), FakeResponse(200)
    client = DiaHttpClient(session=FakeSession([home, html, home, html]), max_retries=2)
    with pytest.raises(DiaBlockedError, match="no JSON"):
        client.get("https://www.dia.es/api/v1/x")


def test_dia_client_recovers_after_html_challenge(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    home = FakeResponse(200, {})
    session = FakeSession([home, FakeResponse(200), home, FakeResponse(200, {"ok": True})])
    assert DiaHttpClient(session=session).get("https://www.dia.es/api/v1/x") == {"ok": True}
    assert session.urls.count("https://www.dia.es/") == 2


def test_blocked_run_aborts_without_persisting(monkeypatch, tmp_path):
    cats = [Category(f"L{i}", f"C{i}", "", f"https://www.dia.es/c/L{i}") for i in range(3)]

    class Blocked(DiaScraper):
        calls = 0

        def get_categories(self):
            return cats

        def scrape_category(self, category):
            Blocked.calls += 1
            raise DiaBlockedError("Dia: bloqueado (HTTP 403)")

    monkeypatch.setattr(main, "get_scraper", lambda market, max_products=None: Blocked(FakeHTTP([])))
    report = tmp_path / "report.json"
    with pytest.raises(RuntimeError, match="no se persiste"):
        main.run_scraper("dia", report=report)
    summary = json.loads(report.read_text())
    assert Blocked.calls == 1
    assert summary["status"] == "failed" and summary["blocked"] is True
    assert summary["failed_categories"] == 3 and summary["persistence"] == "skipped"


def test_market_imports_are_lazy():
    source = (Path(main.__file__)).read_text()
    header = source.split("def get_scraper")[0]
    assert "scrapers.dia" not in header and "scrapers.mercadona" not in header


# ---------- Recogida por CP de usuarios ----------

def test_postal_codes_select_only_serving_stores(monkeypatch):
    by_cp = {"03530": [{"zone_id": "189", "shipping_zone_ids": ["189"], "name": "La Nucía", "zip_code": "03530", "city": "La Nucía"}],
             "03501": [{"zone_id": "121", "shipping_zone_ids": ["T-121"], "name": "Benidorm", "zip_code": "03503", "city": "Benidorm"}],
             "03502": [{"zone_id": "121", "shipping_zone_ids": ["T-121"], "name": "Benidorm", "zip_code": "03503", "city": "Benidorm"}],
             "03581": []}

    class Lister(MasymasScraper):
        def __init__(self, *a, **kw):
            super().__init__(FakeHTTP([]), *a, **kw)

        def list_zones(self, postal_code=None, province=None):
            assert province is None
            return by_cp[postal_code]

    zones = aktios_catalogue.zones_for_postal_codes(Lister(), ["03501", "03502", "03530", "03581"])
    assert [(z["zone_id"], z["served_postal_codes"]) for z in zones] == [
        ("121", ["03501", "03502"]), ("189", ["03530"])]


def test_consum_discover_by_postal_code(tmp_path, monkeypatch):
    import consum_catalogue

    def area(zone_id, shipping, cp):
        return [{"groupName": "ALICANTE", "shippingAreas": [{
            "enabled": True, "deliveryTypeId": "D", "shippingZoneId": shipping,
            "zone": {"id": zone_id, "name": f"Centro {zone_id}", "address": {"zipCode": cp, "city": "X"}}}]}]

    answers = {"03530": area(213, "213D-2", "03580"), "03501": area(1025, "1025D", "03502"),
               "03502": area(1025, "1025D", "03502")}
    urls = []

    class Http:
        def __init__(self, **kw):
            pass

        def get(self, url):
            urls.append(url)
            return answers[parse_qs(urlsplit(url).query)["zipCode"][0]]

        def delay(self):
            pass

    from urllib.parse import parse_qs, urlsplit
    monkeypatch.setattr(consum_catalogue, "HttpClient", Http)
    zones = consum_catalogue.discover(tmp_path, postal_codes=["03501", "03502", "03530"])
    assert [(z["zone_id"], z.get("served_postal_codes")) for z in zones] == [
        ("0", None), ("213", ["03530"]), ("1025", ["03501", "03502"])]
    assert len(urls) == 3


def test_postal_codes_argument_is_validated():
    import subprocess
    script = Path(main.__file__)
    bad = subprocess.run([sys.executable, str(script), "scrape", "masymas", "--postal-codes", "3530"],
                         capture_output=True, text=True)
    assert bad.returncode == 2 and "CP de 5" in bad.stderr


# ---------- Aldi: frescos y categorías retiradas (VPS 2026-12-05) ----------

def _aldi_hit(**extra):
    hit = {"objectID": "952300", "name": "Secreto de cerdo blanco", "productSlug": "secreto-de-cerdo-blanco-952300",
           "salesUnit": "700 g  aprox. / unidad", "isAvailable": True, "isComingSoon": False, "isRecall": False,
           "mainCategoryID": "cerdo", "categoryIDs": ["cerdo"]}
    hit.update(extra)
    return hit


CERDO = Category("carne/cerdo", "Cerdo", "Carne", "https://www.aldi.es/productos/carne/cerdo.html")


def test_aldi_fresh_without_online_price_is_skipped_not_failed():
    scraper = AldiScraper(FakeHTTP([]))
    assert scraper.normalize(RawProduct("601879400", _aldi_hit(objectID="601879400")), CERDO, observed_at=NOW) is None


def test_aldi_uses_published_base_price():
    hit = _aldi_hit(currentPrice={"priceValue": 4.19, "validFrom": 1700000000,
                                  "basePrice": [{"basePriceValue": 5.99, "basePriceScale": "kg"}]})
    product = AldiScraper(FakeHTTP([])).normalize(RawProduct("952300", hit), CERDO, observed_at=NOW)
    assert (product.price, product.price_per_unit, product.unit) == (4.19, 5.99, "kg")
    assert AldiScraper.base_price({"basePrice": [{"basePriceValue": 1.0, "basePriceScale": "100 g"}]}) == ("kg", 10.0)


def test_aldi_future_offer_is_not_taken_as_current_price():
    future = NOW.timestamp() + 3 * 86400
    hit = _aldi_hit(currentPrice={"priceValue": 4.19, "validFrom": future})
    assert AldiScraper(FakeHTTP([])).normalize(RawProduct("952300", hit), CERDO, observed_at=NOW) is None


def test_aldi_parent_page_without_algolia_is_empty():
    nd = {"props": {"pageProps": {"page": {}, "algoliaConfig": None, "algoliaState": None}}}
    html = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(nd) + "</script>"
    assert AldiScraper.extract_hits(html, "verano/bebidas") == []


# ---------- Dia: enlace de categoría obsoleto (VPS 2026-12-05, L2147) ----------

class FakeHtmlResponse(FakeResponse):
    def __init__(self, text):
        super().__init__(200)
        self.text = text


def test_dia_html_page_is_not_a_block_and_exposes_canonical_path(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    # Fragmento real: las barras del estado embebido vienen escapadas.
    html = r'<title>Comprar Tintes - Supermercados DIA</title>{"currentCategoryUrl":"\/cabello-y-perfumeria\/tintes\/c\/L2147"}'
    client = DiaHttpClient(session=FakeSession([FakeResponse(200, {}), FakeHtmlResponse(html)]))
    with pytest.raises(DiaHtmlPage) as info:
        client.get("https://www.dia.es/api/v1/plp-back/reduced/cabello-y-belleza/tintes/c/L2147?page=1")
    assert info.value.canonical_path == "/cabello-y-perfumeria/tintes/c/L2147"


def test_dia_follows_canonical_path_of_renamed_category():
    page = load("dia/plp_page2.json")
    page["pagination"].update(page_number=1, total_pages=1)
    page["total_items"] = 1
    error = DiaHtmlPage("u", '{"currentCategoryUrl":"/cabello-y-perfumeria/tintes/c/L2147"}')
    http = FakeHTTP([error, page])
    cat = Category("L2147", "Tintes", "Cabello", "https://www.dia.es/cabello-y-belleza/tintes/c/L2147")
    assert [r.raw_id for r in DiaScraper(http).scrape_plp(cat)] == ["111"]
    assert http.urls[1].endswith("/reduced/cabello-y-perfumeria/tintes/c/L2147?page=1")


def test_one_broken_category_in_national_market_persists_the_rest(monkeypatch, tmp_path):
    cats = [Category(f"L{i}", f"C{i}", "", f"https://www.dia.es/c/L{i}") for i in range(3)]
    page = load("dia/plp_page2.json")

    class Broken(DiaScraper):
        def get_categories(self):
            return cats

        def scrape_category(self, category):
            if category.id == "L1":
                raise RuntimeError("Dia L1: enlace roto")
            return [self.normalize(RawProduct("111", page["plp_items"][0]), category)]

    saved = {}
    import types
    fake_db = types.SimpleNamespace(upsert_categories=lambda rows: len(rows),
                                    upsert_products=lambda products: saved.setdefault("n", len(products)) and
                                    {"new": len(products), "price_changed": 0, "unchanged": 0})
    monkeypatch.setitem(sys.modules, "db", fake_db)
    monkeypatch.setattr(main, "get_scraper", lambda market, max_products=None: Broken(FakeHTTP([])))
    report = tmp_path / "r.json"
    with pytest.raises(RuntimeError, match="el resto se ha persistido"):
        main.run_scraper("dia", report=report)
    summary = json.loads(report.read_text())
    assert summary["status"] == "failed" and summary["failed_categories"] == 1
    assert summary["persistence"]["new"] == 1 and saved["n"] == 1
