"""F8: buscador unificado, lista por súper, feedback y total regional.

Integración contra Postgres local, dentro de una transacción que se deshace:
  .venv/bin/python -m pytest api/tests/test_compare.py
Las consultas corren con el rol app_user y la RLS activa, como en el API.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api import catalogue, compare, main
from api.db import owner_conn
from api.main import app, current_user

LECHE = 'Leche desnatada Asturiana'


class _NoCommit:
    """La conexión de la prueba: los commit del API no confirman nada."""

    def __init__(self, conn):
        self._conn = conn

    def commit(self):
        pass

    def __getattr__(self, name):
        return getattr(self._conn, name)


@pytest.fixture
def world(monkeypatch):
    p = f'f8-{uuid4().hex[:10]}-'
    user = str(uuid4())
    at = datetime.now(timezone.utc) - timedelta(hours=1)
    ids = {k: p + k for k in ('m1', 'm6', 'c', 'h', 'a', 'd', 'q', 'cq')}
    with owner_conn() as conn:
        try:
            rows = [
                ('m1', LECHE, 'mercadona', 1.20, 1.20, 'L', None),
                ('m6', LECHE, 'mercadona', 6.60, 1.10, 'L', None),
                ('c', 'Leche Desnatada Asturiana Brik 1 L', 'consum', 1.05, 1.05, 'L', 'ASTURIANA'),
                ('h', 'Leche desnatada Asturiana 1 L', 'hiperber', 1.15, None, None, 'ASTURIANA'),
                ('a', 'Leche desnatada 1 L', 'aldi', 0.81, 0.81, 'l', 'MILSANI'),
                ('d', 'Leche desnatada Dia 1 L', 'dia', 0.70, 0.70, 'l', 'DIA'),
                ('q', 'Queso curado 250 g', 'mercadona', 2.50, 1.00, '100 Gr', None),
                ('cq', 'Queso curado cuña 250 g', 'consum', 2.00, 8.00, 'Kg', 'CONSUM'),
            ]
            for key, name, market, price, ppu, unit, brand in rows:
                conn.execute("""INSERT INTO products (id,name,supermarket,price,price_per_unit,unit,brand,last_seen)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (ids[key], name, market, price, ppu, unit, brand, at))
            for tier, members in [('identico', ['m1', 'm6', 'c', 'h']),
                                  ('equivalente', ['m1', 'm6', 'c', 'h', 'a', 'd'])]:
                gid = conn.execute('INSERT INTO product_groups (tier) VALUES (%s) RETURNING id',
                                   (tier,)).fetchone()['id']
                for m in members:
                    conn.execute('INSERT INTO product_group_members VALUES (%s,%s,%s)', (gid, ids[m], tier))
            # Alguien ya dijo que la leche de Dia no es equivalente a la de Mercadona 1 L.
            a, b = sorted((ids['m1'], ids['d']))
            conn.execute("INSERT INTO match_feedback (product_a,product_b,verdict) VALUES (%s,%s,'distinto')", (a, b))
            # Precio regional: solo la leche de Mercadona está en la provincia 03.
            conn.execute('INSERT INTO catalogue_zones VALUES (%s,%s,%s,%s)', ('mercadona', p + 'z', 'Alicante', at))
            conn.execute('INSERT INTO catalogue_zone_provinces VALUES (%s,%s,%s,%s,%s,%s)',
                         ('mercadona', p + 'z', '03', 'Alicante', ['03001'], 'prueba'))
            conn.execute('INSERT INTO product_availability VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                         (ids['m1'], 'mercadona', p + 'z', 1.30, 1.30, 'L', True, at))
            conn.execute('INSERT INTO profiles (id,email) VALUES (%s,%s)', (user, f'{p}@example.test'))
            list_id = str(conn.execute('INSERT INTO shopping_lists (user_id,name) VALUES (%s,%s) RETURNING id',
                                       (user, 'Semana')).fetchone()['id'])
            for key, qty in [('m1', 2), ('q', 1)]:
                conn.execute('INSERT INTO shopping_list_items (list_id,product_id,quantity) VALUES (%s,%s,%s)',
                             (list_id, ids[key], qty))
            conn.execute("SELECT set_config('app.user_id', %s, true)", (user,))
            conn.execute('SET LOCAL ROLE app_user')

            @contextmanager
            def connection(_user_id):
                yield _NoCommit(conn)
            monkeypatch.setattr(main, 'app_conn', connection)
            monkeypatch.setattr(catalogue, 'app_conn', connection)
            app.dependency_overrides[current_user] = lambda: {'id': user}
            with TestClient(app) as http:
                yield http, ids, list_id, conn
        finally:
            app.dependency_overrides.pop(current_user, None)
            conn.rollback()


def _items(plan, *product_ids):
    rows = {i['product_id']: i for s in plan['stores'] for i in s['items']}
    return [rows[pid] for pid in product_ids]


def test_precio_por_unidad_normalizado():
    assert compare.unit_prices('Queso 250 g', 2.5, 1.0, '100 Gr') == {'kg': 10.0}
    assert compare.unit_prices('Huevos 12 ud', 2.4, 0.2, '1 U') == {'ud': 0.2}
    # Hiperber sin unidad: sale del formato del nombre.
    assert compare.unit_prices('Leche desnatada 1 L', 1.15, None, None) == {'l': 1.15}
    # La cadena dice kg pero el nombre dice litros: se guardan las dos lecturas.
    assert compare.unit_prices('Leche 1L', 0.86, 0.86, 'kg') == {'kg': 0.86, 'l': 0.86}
    assert compare.size_label(LECHE, 6.60, 1.10, 'L') == '6 l'
    assert compare.size_label('Queso 250 g', 2.5, 1.0, '100 Gr') == '250 g'


def test_busqueda_agrupa_cadenas_formatos_y_equivalentes(world, monkeypatch):
    http, ids, _, _ = world
    # La leche de Aldi es más barata, pero se parece menos a lo buscado: va detrás.
    hits = [{'id': ids['m1'], 'text_match': True, 'similarity': 0.90},
            {'id': ids['m6'], 'text_match': True, 'similarity': 0.90},
            {'id': ids['a'], 'text_match': True, 'similarity': 0.80}]
    monkeypatch.setattr(main, 'search_products', lambda *a, **kw: hits)
    data = http.get('/search/unified', params={'q': 'leche'}).json()
    assert [r['id'] for r in data] == [ids['m1'], ids['a']]
    first = data[0]
    # Una fila por cadena, de menor a mayor €/l; Mercadona con sus dos formatos.
    assert [c['supermarket'] for c in first['chains']] == ['consum', 'mercadona', 'hiperber']
    mercadona = first['chains'][1]['offers']
    assert [o['id'] for o in mercadona] == [ids['m6'], ids['m1']]
    assert [o['size'] for o in mercadona] == ['6 l', '1 l']
    assert mercadona[0]['unit_price'] == 1.10 and mercadona[0]['unit_price_label'] == '€/l'
    # Equivalentes: Aldi sí; Dia no, porque está vetado frente al producto buscado.
    assert [e['id'] for e in first['equivalents']] == [ids['a']]
    assert [r['relevance_tier'] for r in data] == [0, 1]


def _insertar(conn, rows, identicos=()):
    """Inserta productos como owner dentro de la transacción de la prueba y vuelve a app_user."""
    at = datetime.now(timezone.utc) - timedelta(hours=1)
    conn.execute('RESET ROLE')
    for pid, name, market, price, ppu, unit, brand in rows:
        conn.execute("""INSERT INTO products (id,name,supermarket,price,price_per_unit,unit,brand,last_seen)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (pid, name, market, price, ppu, unit, brand, at))
    for members in identicos:
        gid = conn.execute("INSERT INTO product_groups (tier) VALUES ('identico') RETURNING id").fetchone()['id']
        for m in members:
            conn.execute('INSERT INTO product_group_members VALUES (%s,%s,%s)', (gid, m, 'identico'))
    conn.execute('SET LOCAL ROLE app_user')


def test_igual_de_relevantes_sale_primero_el_mas_barato(world, monkeypatch):
    """Caso de David (2026-12-10): «leche de cabra semidesnatada» ponía Puleva
    (2,35-2,39 €/l) por encima de Hacendado (1,97 €/l)."""
    http, _, _, conn = world
    p = f'cabra-{uuid4().hex[:8]}-'
    _insertar(conn, [
        (p + 'ph', 'Leche de Cabra Semidesnatada Botella 1 L', 'hiperber', 2.35, None, None, 'PULEVA'),
        (p + 'pc', 'Leche de Cabra Semidesnatada Botella 1 L', 'consum', 2.39, 2.39, 'L', 'PULEVA'),
        (p + 'pm', 'Leche de Cabra Semidesnatada Botella 1 L', 'masymas', 2.39, None, None, 'PULEVA'),
        (p + 'hac', 'Leche semidesnatada de cabra Hacendado', 'mercadona', 1.97, 1.97, 'L', None),
        # Más barata, pero de vaca: no tiene «cabra» en el nombre.
        (p + 'vaca', 'Leche semidesnatada 1 L', 'dia', 0.89, 0.89, 'l', 'DIA'),
        # Tiene todas las palabras pero se parece mucho menos (yogur, €/kg).
        (p + 'yog', 'Yogur de leche de cabra semidesnatada 4 x 125 g', 'consum', 1.60, 3.20, 'Kg', 'CONSUM'),
    ], identicos=[[p + 'ph', p + 'pc', p + 'pm']])
    hits = [{'id': p + 'ph', 'text_match': True, 'similarity': 0.93},
            {'id': p + 'pc', 'text_match': True, 'similarity': 0.93},
            {'id': p + 'pm', 'text_match': True, 'similarity': 0.93},
            {'id': p + 'hac', 'text_match': True, 'similarity': 0.91},
            {'id': p + 'yog', 'text_match': True, 'similarity': 0.80},
            {'id': p + 'vaca', 'text_match': False, 'similarity': 0.88}]
    monkeypatch.setattr(main, 'search_products', lambda *a, **kw: hits)
    data = http.get('/search/unified', params={'q': 'leche de cabra semidesnatada'}).json()
    assert [r['id'] for r in data] == [p + 'hac', p + 'ph', p + 'yog', p + 'vaca']
    assert [r['relevance_tier'] for r in data] == [0, 0, 1, 2]
    # Dentro de Puleva, las cadenas siguen de menor a mayor €/l.
    assert [c['supermarket'] for c in data[1]['chains']][0] == 'hiperber'


def test_rank_results_base_distinta_y_sin_precio_van_detras():
    def r(pid, label, value, sim):
        offer = {'unit_price': value, 'unit_price_label': label}
        return {'id': pid, 'chains': [{'supermarket': 'x', 'offers': [offer]}], '_relevance': (True, sim)}
    out = compare.rank_results([r('a', '€/l', 2.0, 0.90), r('b', '€/kg', 0.5, 0.90),
                                r('c', None, None, 0.89), r('d', '€/l', 1.0, 0.88)])
    assert [x['id'] for x in out] == ['d', 'a', 'b', 'c']
    assert {x['relevance_tier'] for x in out} == {0}


def test_lista_por_super_con_sugerencia_y_total(world):
    http, ids, list_id, _ = world
    plan = http.get(f'/lists/{list_id}/plan').json()
    assert plan['total'] == 4.90
    assert [s['supermarket'] for s in plan['stores']] == ['mercadona']
    leche, queso = _items(plan, ids['m1'], ids['q'])
    # La más barata por €/l sin contar la vetada (Dia, 0,70): Aldi, equivalente.
    assert leche['suggestion']['id'] == ids['a']
    assert leche['suggestion']['tier'] == 'equivalente'
    assert leche['suggestion']['saving'] == round(2 * 1.20 * (1 - 0.81 / 1.20), 2)
    assert queso['suggestion'] is None
    assert plan['potential_saving'] == leche['suggestion']['saving']
    # Aceptando la sugerencia, la compra se reparte entre Aldi (leche) y Mercadona (queso).
    assert plan['split_store_count'] == 2
    assert http.get(f'/lists/{list_id}/total').json() == {'total': 4.90}


def test_mis_supers_limitan_sugerencias_y_dan_el_total_en_cada_uno(world):
    http, ids, list_id, _ = world
    plan = http.get(f'/lists/{list_id}/plan', params={'chains': 'mercadona,consum'}).json()
    leche, queso = _items(plan, ids['m1'], ids['q'])
    # Aldi es más barato, pero no es uno de sus súpers: la sugerencia es Consum.
    assert leche['suggestion']['id'] == ids['c'] and leche['suggestion']['tier'] == 'identico'
    totals = {t['supermarket']: t for t in plan['store_totals']}
    assert list(totals) == ['mercadona', 'consum']  # completa primero
    assert totals['mercadona']['total'] == 4.90 and totals['mercadona']['missing'] == []
    # En Consum la leche sale a 1,05 y el queso no tiene equivalente.
    assert totals['consum']['total'] == 2.10 and totals['consum']['missing'] == [queso['item_id']]
    assert totals['consum']['swaps'] == [{'item_id': leche['item_id'], 'product_id': ids['c']}]
    assert not totals['consum']['estimated']
    # Sin súpers elegidos: las cadenas en juego; Dia no, porque su leche está vetada.
    plan = http.get(f'/lists/{list_id}/plan').json()
    totals = {t['supermarket']: t for t in plan['store_totals']}
    assert set(totals) == {'mercadona', 'consum', 'hiperber', 'aldi'}
    assert totals['aldi']['total'] == 1.62 and len(totals['aldi']['missing']) == 1
    assert http.get(f'/lists/{list_id}/plan', params={'chains': 'Mercadona;drop'}).status_code == 422


def test_total_y_lista_con_precio_de_la_provincia(world):
    http, ids, list_id, _ = world
    assert http.get(f'/lists/{list_id}/total', params={'province': '03'}).json() == {'total': 5.10}
    assert http.get('/lists', params={'province': '03'}).json()[0]['total'] == 5.10
    plan = http.get(f'/lists/{list_id}/plan', params={'province': '03'}).json()
    leche, queso = _items(plan, ids['m1'], ids['q'])
    assert leche['price'] == 1.30 and leche['available']
    # El queso no está en la provincia: precio general y marcado.
    assert queso['price'] == 2.50 and not queso['available']
    # Las cadenas sin zonas (en la prueba, todas salvo Mercadona; en la VPS, Aldi y
    # Dia) tienen precio nacional y valen en cualquier provincia.
    assert leche['suggestion']['id'] == ids['a']


def test_es_lo_mismo_aparece_al_momento_y_se_puede_cambiar(world):
    http, ids, list_id, conn = world
    r = http.post('/match-feedback', json={'product_id': ids['q'], 'other_id': ids['cq'], 'verdict': 'equivalente'})
    assert r.status_code == 204
    conn.execute('RESET ROLE')  # app_user no puede leer quién marcó el par
    row = conn.execute('SELECT verdict, user_id, job_tier FROM match_feedback WHERE product_a = %s',
                       (min(ids['q'], ids['cq']),)).fetchone()
    conn.execute('SET LOCAL ROLE app_user')
    assert row['job_tier'] is None  # el job no los juntaba: es un par nuevo
    assert row['verdict'] == 'equivalente' and str(row['user_id']) == conn.execute(
        'SELECT current_app_user() AS u').fetchone()['u'].__str__()
    plan = http.get(f'/lists/{list_id}/plan').json()
    queso, = _items(plan, ids['q'])
    assert queso['suggestion']['id'] == ids['cq'] and queso['suggestion']['confirmed']
    assert queso['suggestion']['saving'] == 0.5

    # "No es equivalente" sobre el mismo par: desaparece.
    http.post('/match-feedback', json={'product_id': ids['cq'], 'other_id': ids['q'], 'verdict': 'distinto'})
    plan = http.get(f'/lists/{list_id}/plan').json()
    assert _items(plan, ids['q'])[0]['suggestion'] is None

    # Cambiar la leche por la sugerencia.
    leche, = _items(plan, ids['m1'])
    r = http.post(f"/lists/{list_id}/items/{leche['item_id']}/swap", json={'product_id': ids['a']})
    assert r.status_code == 200 and r.json()['product_id'] == ids['a'] and r.json()['quantity'] == 2
    plan = http.get(f'/lists/{list_id}/plan').json()
    assert sorted(s['supermarket'] for s in plan['stores']) == ['aldi', 'mercadona']


def test_feedback_guarda_lo_que_el_job_tenia(world):
    http, ids, _, conn = world
    http.post('/match-feedback', json={'product_id': ids['c'], 'other_id': ids['m1'], 'verdict': 'distinto'})
    http.post('/match-feedback', json={'product_id': ids['a'], 'other_id': ids['m6'], 'verdict': 'distinto'})
    conn.execute('RESET ROLE')
    tiers = {(r['product_a'], r['product_b']): r['job_tier'] for r in conn.execute(
        'SELECT product_a, product_b, job_tier FROM match_feedback WHERE product_a LIKE %s',
        (ids['c'][:14] + '%',))}
    conn.execute('SET LOCAL ROLE app_user')
    assert tiers[tuple(sorted((ids['c'], ids['m1'])))] == 'identico'
    assert tiers[tuple(sorted((ids['a'], ids['m6'])))] == 'equivalente'


def test_informe_de_feedback(world):
    from matching.store import feedback_report
    http, ids, _, conn = world
    http.post('/match-feedback', json={'product_id': ids['q'], 'other_id': ids['cq'], 'verdict': 'identico'})
    http.post('/match-feedback', json={'product_id': ids['c'], 'other_id': ids['m1'], 'verdict': 'distinto'})
    conn.execute('RESET ROLE')  # el informe corre con el owner, como el job
    report = feedback_report(conn)
    week = report['semanas'][-1]
    assert week['nuevos'] >= 1 and week['errores'] >= 1
    # m1 tiene idéntico en otras cadenas; q no tiene grupo.
    assert report['listas']['con_identico'] >= 1
    assert report['listas']['productos'] >= 2


def test_feedback_valida_entrada(world):
    http, ids, _, _ = world
    assert http.post('/match-feedback', json={'product_id': ids['q'], 'other_id': ids['q'],
                                              'verdict': 'distinto'}).status_code == 400
    assert http.post('/match-feedback', json={'product_id': ids['q'], 'other_id': ids['c'],
                                              'verdict': 'quizas'}).status_code == 422
    # Último: un producto inexistente aborta la transacción de la prueba.
    assert http.post('/match-feedback', json={'product_id': ids['q'], 'other_id': 'no-existe',
                                              'verdict': 'distinto'}).status_code == 404


def test_app_user_no_escribe_feedback_directamente(world):
    _, ids, _, conn = world
    import psycopg
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("INSERT INTO match_feedback (product_a,product_b) VALUES (%s,%s)",
                     tuple(sorted((ids['q'], ids['c']))))


def test_la_base_del_bloque_es_la_del_mas_relevante_no_la_mayoria():
    """«leche de cabra»: tres quesos de cabra (€/kg) no adelantan a la leche (€/l)."""
    def r(pid, label, value, sim):
        offer = {'unit_price': value, 'unit_price_label': label}
        return {'id': pid, 'chains': [{'supermarket': 'x', 'offers': [offer]}], '_relevance': (True, sim)}
    out = compare.rank_results([r('leche-puleva', '€/l', 2.35, 0.92), r('queso1', '€/kg', 9.0, 0.91),
                                r('queso2', '€/kg', 8.0, 0.90), r('leche-hacendado', '€/l', 1.97, 0.90),
                                r('queso3', '€/kg', 7.0, 0.89)])
    assert [x['id'] for x in out] == ['leche-hacendado', 'leche-puleva', 'queso1', 'queso2', 'queso3']
    assert {x['tier_unit'] for x in out} == {'€/l'}
