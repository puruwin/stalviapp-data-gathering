"""F9: cesta de la portada, lista de ejemplo al registrarse y métrica de la beta."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api import basket, beta_report, ratelimit
from api.db import owner_conn
from api.main import app


@pytest.fixture
def catalogo():
    """Leche y huevos en tres cadenas, sin provincia; se borra al acabar."""
    p = f'f9-{uuid4().hex[:8]}-'
    now = datetime.now(timezone.utc)
    rows = [
        ('m-leche', 'Leche entera Hacendado 1 L', 'mercadona', 0.95, 0.95, 'L', 'lacteos.leche', now),
        ('m-leche6', 'Leche entera Hacendado 6 x 1 L', 'mercadona', 5.40, 0.90, 'L', 'lacteos.leche', now),
        ('m-sinlac', 'Leche entera sin lactosa 1 L', 'mercadona', 0.50, 0.50, 'L', 'lacteos.leche', now),
        ('c-leche', 'Leche entera Consum 1 L', 'consum', 0.89, 0.89, 'L', 'lacteos.leche', now),
        ('c-vieja', 'Leche entera barata 1 L', 'consum', 0.10, 0.10, 'L', 'lacteos.leche', now - timedelta(days=9)),
        ('a-leche', 'Leche entera Milsani 1 L', 'aldi', 0.86, 0.86, 'L', 'lacteos.leche', now),
        ('m-huevos', 'Huevos grandes L 12 ud', 'mercadona', 2.40, 0.20, '1 U', 'lacteos.huevos', now),
        ('c-huevos', 'Huevos frescos M 12 ud', 'consum', 2.64, 0.22, '1 U', 'lacteos.huevos', now),
    ]
    with owner_conn() as conn:
        for key, name, market, price, ppu, unit, cat, seen in rows:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,price_per_unit,unit,match_category,last_seen)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (p + key, name, market, price, ppu, unit, cat, seen))
    basket.clear_cache()
    ratelimit.reset_all()
    try:
        yield p
    finally:
        with owner_conn() as conn:
            conn.execute("DELETE FROM shopping_list_items WHERE product_id LIKE %s", (p + '%',))
            conn.execute("DELETE FROM products WHERE id LIKE %s", (p + '%',))
        basket.clear_cache()


def _only(data, p):
    """Las pruebas comparten BD: quedarse con las ofertas de este catálogo."""
    for item in data['items']:
        item['offers'] = {k: v for k, v in item['offers'].items() if v['id'].startswith(p)}
    return {i['key']: i for i in data['items']}


def test_cesta_por_cadena(catalogo):
    p = catalogo
    with owner_conn() as conn, conn.cursor() as cur:
        data = basket.compute(cur, '')
    items = _only(data, p)
    leche = items['leche']['offers']
    # El más barato por litro de cada cadena; sin lactosa y lo no visto en días no cuentan.
    assert leche['mercadona']['id'] == p + 'm-leche6' and leche['mercadona']['cost'] == 0.90
    assert leche['consum']['id'] == p + 'c-leche'
    assert items['huevos']['offers']['mercadona']['cost'] == 2.40
    assert data['prices_as_of'] and data['oldest_prices']


def test_portada_publica_sin_login(catalogo):
    with TestClient(app) as http:
        r = http.get('/public/basket', params={'province': '03'})
        assert r.status_code == 200 and r.json()['province'] == '03'
        assert http.get('/public/basket', params={'province': 'x'}).status_code == 422


def test_registro_crea_lista_de_ejemplo_y_cuenta_en_la_metrica(catalogo, monkeypatch, capsys):
    p = catalogo
    monkeypatch.setenv('API_INVITE_CODES', 'beta')
    # Sin provincia: el catálogo de la prueba no tiene precios regionales.
    monkeypatch.setattr(basket, 'DEFAULT_PROVINCE', '')
    monkeypatch.setattr(basket, 'example_products',
                        lambda cur, province='', prefer='mercadona': [p + 'm-leche', p + 'm-huevos'])
    email = f'f9-{uuid4().hex[:8]}@example.com'
    try:
        with TestClient(app) as http:
            r = http.post('/auth/register', json={'email': email, 'password': 'clave-larga-1',
                                                  'invite_code': 'beta'})
            assert r.status_code == 201, r.text
            auth = {'Authorization': f"Bearer {r.json()['token']}"}
            lists = http.get('/lists', headers=auth).json()
            assert [(l['name'], l['is_example'], l['item_count']) for l in lists] == [
                ('Lista de ejemplo', True, 2)]
            plan = http.get(f"/lists/{lists[0]['id']}/plan", headers=auth).json()
            assert plan['prices_as_of']
        beta_report.main()
        out = capsys.readouterr().out
        line = next(l for l in out.splitlines() if l.startswith(email[:32]))
        # La lista de ejemplo no cuenta como lista ni productos propios.
        assert line.split()[-4:] == ['—', '—', '0', '0']
    finally:
        with owner_conn() as conn:
            conn.execute('DELETE FROM profiles WHERE email = %s', (email,))
