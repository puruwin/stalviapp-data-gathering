"""Disponibilidad provincial, precios por zona y snapshots sin duplicaciones."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

import pytest
import numpy as np

from api import catalogue, search
from api.tests.test_catalogue import dataset, client  # noqa: F401

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scraper'))
import regional_catalogue  # noqa: E402


def regional_dataset(prefix):
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        at = datetime.now(timezone.utc)-timedelta(hours=1)
        for zone,code,name in [('a','03','Alicante'),('b','03','Alicante'),('c','46','Valencia')]:
            zid=prefix+zone
            conn.execute('INSERT INTO catalogue_zones VALUES(%s,%s,%s,%s)',('mercadona',zid,name,at))
            conn.execute('INSERT INTO catalogue_zone_provinces VALUES(%s,%s,%s,%s,%s,%s)',
                         ('mercadona',zid,code,name,[code+'001'],'prueba'))
        for suffix,zone,price in [('down','a',5),('down','b',6),('up','c',8)]:
            pid=prefix+'-'+suffix
            conn.execute('INSERT INTO product_availability VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
                         (pid,'mercadona',prefix+zone,price,price,'ud',True,at))
            conn.execute('''INSERT INTO regional_price_history(product_id,market,zone_id,price,changed_at)
                VALUES(%s,'mercadona',%s,%s,%s)''',(pid,prefix+zone,price,at))
        conn.execute('''INSERT INTO regional_price_history(product_id,market,zone_id,price,changed_at)
            VALUES(%s,'mercadona',%s,4,%s)''',(prefix+'-down',prefix+'a',at-timedelta(days=1)))
        conn.execute('SET LOCAL ROLE app_user')


def test_region_filters_deduplicate_and_use_local_price(client):
    http,prefix=client
    regional_dataset(prefix)
    data=http.get('/catalogue/products',params={'category':prefix,'province':'03'}).json()
    assert data['total']==1
    product=data['items'][0]
    assert product['id']==prefix+'-down'
    assert product['price']==5 and product['previous_price']==4
    assert product['price_scope']['province']=='Alicante'
    assert http.get('/catalogue/products/'+prefix+'-up',params={'province':'03'}).status_code==404
    assert http.get('/catalogue/products',params={'category':prefix,'province':'99'}).json()['total']==0
    summary=http.get('/catalogue/summary',params={'province':'03'}).json()
    assert next(c for c in summary['categories'] if c['name']==prefix)['count']==1
    assert any(p['code']=='03' for p in summary['provinces'])
    history=http.get('/catalogue/products/'+prefix+'-down/history',params={'province':'03'}).json()
    assert [p['price'] for p in history['points']]==[4,5]
    assert history['observation_count']==2
    assert http.get('/catalogue/summary',params={'province':'03 OR 1=1'}).status_code==422


def test_search_applies_province_before_limit_and_includes_unembedded_products(client,monkeypatch):
    http,prefix=client
    regional_dataset(prefix)
    monkeypatch.setattr(search,'app_conn',catalogue.app_conn)
    monkeypatch.setattr(search,'embed_query',lambda q:np.ones(384,dtype=np.float32))
    results=http.get('/search',params={'q':'Leche de prueba','province':'03','k':1}).json()
    assert len(results)==1 and results[0]['id']==prefix+'-down'
    assert results[0]['price']==5


def test_snapshot_is_idempotent_and_retires_missing_products_atomically(client,monkeypatch):
    _,prefix=client
    regional_dataset(prefix)
    at=datetime.now(timezone.utc)
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        @contextmanager
        def connection(*args,**kwargs):
            yield conn
        monkeypatch.setattr(regional_catalogue.psycopg,'connect',connection)
        monkeypatch.setattr(regional_catalogue.db,'get_dsn',lambda:'unused')
        zones=[{'zone_id':prefix+'a','label':'Zona prueba','observed_at':at}]
        provinces=[{'zone_id':prefix+'a','province_code':'03','province':'Alicante',
                    'postal_codes':['03001'],'evidence_kind':'prueba'}]
        rows=[{'product_id':prefix+'-down','zone_id':prefix+'a','price':5,'price_per_unit':5,
                'unit':'ud','observed_at':at}]
        first=regional_catalogue.import_snapshot('mercadona',zones,provinces,rows)
        second=regional_catalogue.import_snapshot('mercadona',zones,provinces,rows)
        assert first['history_added']==second['history_added']==0
        regional_catalogue.import_snapshot('mercadona',zones,provinces,[])
        assert conn.execute('SELECT available FROM product_availability WHERE product_id=%s AND zone_id=%s',
                            (prefix+'-down',prefix+'a')).fetchone()['available'] is False
        assert conn.execute('SELECT available FROM product_availability WHERE product_id=%s AND zone_id=%s',
                            (prefix+'-down',prefix+'b')).fetchone()['available'] is True
        conn.execute('SET LOCAL ROLE app_user')


def test_busqueda_por_palabras_en_cualquier_orden(client, monkeypatch):
    """«leche de cabra semidesnatada» encuentra «Leche semidesnatada de cabra»."""
    http, prefix = client
    assert search.query_terms('Leche de Cabra semidesnatadas') == ['leche', 'cabra', 'semidesnatada']
    assert search.query_terms('azúcar') == ['azucar']
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name in [('-cabra', 'Leche semidesnatada de cabra Hacendado'),
                             ('-vaca', 'Leche semidesnatada Hacendado'),
                             ('-azucar', 'Azúcar blanco 1 kg')]:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen)
                VALUES (%s,%s,'mercadona',1,now())""", (prefix + suffix, name))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'embed_query', lambda q: np.ones(384, dtype=np.float32))
    found = http.get('/search', params={'q': 'leche de cabra semidesnatada', 'k': 50}).json()
    mine = {r['id']: r['text_match'] for r in found if r['id'].startswith(prefix)}
    assert mine == {prefix + '-cabra': True}
    found = http.get('/search', params={'q': 'azucar', 'k': 50}).json()
    assert any(r['id'] == prefix + '-azucar' and r['text_match'] for r in found)


def test_huevos_antes_que_flan_de_huevo(client, monkeypatch):
    """«huevos» (2026-12-10): 181 nombres llevan «huevo» y el parecido semántico ponía
    flanes y pasta delante; los huevos quedaban fuera de los 20 resultados."""
    http, prefix = client
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name in [('-flan', 'Flan de huevo Hacendado'), ('-nidos', 'Nidos al huevo'),
                             ('-l', 'Huevos grandes L'), ('-docena', '12 Huevos camperos'),
                             ('-cabra', 'Leche semidesnatada de cabra Hacendado')]:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen)
                VALUES (%s,%s,'mercadona',1,now())""", (prefix + suffix, name))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'embed_query', lambda q: np.ones(384, dtype=np.float32))
    found = http.get('/search', params={'q': 'huevos', 'k': 50}).json()
    mine = [(r['id'][len(prefix):], r['text_rank']) for r in found if r['id'].startswith(prefix)]
    assert mine == [('-docena', 3), ('-l', 3), ('-flan', 1), ('-nidos', 1)]
    found = http.get('/search', params={'q': 'leche de cabra', 'k': 50}).json()
    assert [r['text_rank'] for r in found if r['id'] == prefix + '-cabra'] == [3]


@pytest.mark.parametrize('query,rows,expected', [
    ('huevos', [('-l', 'Huevos grandes L', 'lacteos.huevos'), ('-cam', 'Huevos camperos', 'lacteos.huevos'),
                ('-claras', 'Claras de huevo pasteurizadas', 'lacteos.huevos'),
                ('-kinder', 'Huevo Kinder sorpresa', 'dulces.chocolates'), ('-flan', 'Flan de huevo', 'postres.flanes')],
     {'-l': 3, '-cam': 3, '-claras': 2, '-kinder': 1, '-flan': 1}),
    ('huevos de chocolate', [('-kinder', 'Huevo Kinder sorpresa de chocolate', 'dulces.chocolates'),
                             ('-flan', 'Flan de huevo', 'postres.flanes')],
     {'-kinder': 3}),
    ('chocolate negro', [('-70', 'Chocolate negro 70%', 'dulces.chocolates'),
                         ('-tab', 'Tableta de chocolate negro', 'dulces.chocolates'),
                         ('-biz', 'Bizcocho de chocolate negro', 'panaderia.bolleria')],
     {'-70': 3, '-tab': 2, '-biz': 1}),
    ('leche', [('-ent', 'Leche entera', 'lacteos.leche'), ('-sem', 'Leche semidesnatada', 'lacteos.leche'),
               ('-pan', '6 Panes de leche', 'panaderia.bolleria'), ('-nueva', 'Leche fresca', None)],
     {'-ent': 3, '-sem': 3, '-pan': 1, '-nueva': 3}),
])
def test_categoria_de_lo_buscado(client, monkeypatch, query, rows, expected):
    """La categoría buscada sale de los nombres que empiezan por lo buscado."""
    http, prefix = client
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name, category in rows:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen,match_category)
                VALUES (%s,%s,'mercadona',1,now(),%s)""", (prefix + suffix, name, category))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'embed_query', lambda q: np.ones(384, dtype=np.float32))
    found = http.get('/search', params={'q': query, 'k': 50}).json()
    mine = {r['id'][len(prefix):]: r['text_rank'] for r in found if r['id'][len(prefix):] in expected}
    assert mine == expected
    ranks = [r['text_rank'] for r in found]
    assert ranks == sorted(ranks, reverse=True)


def _vec(*hot):
    """Vector unitario de 512 con peso en las posiciones dadas (parecido controlado)."""
    v = np.zeros(512, dtype=np.float32)
    for i, w in hot:
        v[i] = w
    return v / np.linalg.norm(v)


def test_busqueda_hibrida_texto_openai_e_intencion(client, monkeypatch):
    """«huevos»: los huevos (categoría más votada) delante del flan que también dice «huevo»."""
    http, prefix = client
    rows = [('-l', 'Huevos grandes L', 'lacteos.huevos', _vec((0, 1.0))),
            ('-cam', 'Huevos camperos', 'lacteos.huevos', _vec((0, 1.0), (1, 0.2))),
            ('-codorniz', 'Huevos de codorniz', 'lacteos.huevos', _vec((0, 1.0), (2, 0.3))),
            ('-flan', 'Flan de huevo', 'postres.flanes', _vec((0, 0.3), (3, 1.0))),
            ('-gal', 'Gallina entera', 'carnes.pollo', _vec((0, 0.6), (4, 1.0))),
            ('-nada', 'Detergente', 'limpieza.ropa', _vec((5, 1.0)))]
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name, cat, vec in rows:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen,match_category,search_embedding)
                VALUES (%s,%s,'mercadona',1,now(),%s,%s::vector)""", (prefix + suffix, name, cat, str(vec.tolist())))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'openai_query_vector', lambda q: _vec((0, 1.0)))
    monkeypatch.setattr(search, 'search_rules', lambda *a, **kw: pytest.fail('no debe usar las reglas'))
    found = [r for r in http.get('/search', params={'q': 'huevos', 'k': 50}).json() if r['id'].startswith(prefix)]
    ids = [r['id'][len(prefix):] for r in found]
    assert ids[:3] == ['-l', '-cam', '-codorniz']
    assert {r['id'][len(prefix):] for r in found if r['text_rank'] == 2} == {'-l', '-cam', '-codorniz'}
    assert ids.index('-flan') > 2 and ids.index('-gal') > 2
    scores = [r['score'] for r in found]
    assert scores == sorted(scores, reverse=True)
    # Con provincia (la app siempre la manda) también va por el híbrido: Aldi/Dia
    # sin zonas entran con precio nacional, así que se usa un producto de Dia.
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen,match_category,search_embedding)
            VALUES (%s,'Huevos M Dia','dia',1,now(),'lacteos.huevos',%s::vector)""",
                     (prefix + '-dia', str(_vec((0, 1.0)).tolist())))
        conn.execute('SET LOCAL ROLE app_user')
    found = http.get('/search', params={'q': 'huevos', 'k': 50, 'province': '03'}).json()
    assert any(r['id'] == prefix + '-dia' and 'score' in r for r in found)


def test_sin_openai_se_usan_las_reglas(client, monkeypatch):
    http, prefix = client
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'embed_query', lambda q: np.ones(384, dtype=np.float32))
    calls = []

    def caida(*a, **kw):
        calls.append(1)
        raise search.requests.ConnectionError('sin red')
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-prueba')
    monkeypatch.setattr(search, '_down_until', 0.0)
    monkeypatch.setattr(search.requests, 'post', caida)
    search._QUERY_CACHE.clear()
    found = http.get('/search', params={'q': 'Leche de prueba', 'k': 5}).json()
    assert any(r['id'] == prefix + '-down' for r in found)
    assert 'score' not in found[0]  # salió por search_rules
    # Tras el fallo no se vuelve a llamar durante el enfriamiento.
    http.get('/search', params={'q': 'Avena de prueba', 'k': 5})
    assert len(calls) == 1


def test_la_categoria_la_votan_los_vecinos_de_openai_no_el_texto(client, monkeypatch):
    """«leche de almendras»: el texto encuentra chocolate CON LECHE y ALMENDRAS, pero el
    tipo de producto lo saben los vectores; la bebida de almendras va delante."""
    http, prefix = client
    rows = [(f'-choc{i}', f'Chocolate con leche y almendras {i}', 'dulces.chocolates', _vec((0, 0.3), (1, 1.0)))
            for i in range(6)]
    rows += [('-alm1', 'Bebida de almendras', 'lacteos.bebidas_vegetales', _vec((0, 1.0))),
             ('-alm2', 'Bebida de almendras sin azúcar', 'lacteos.bebidas_vegetales', _vec((0, 1.0), (2, 0.1)))]
    rows += [(f'-avena{i}', f'Bebida de avena {i}', 'lacteos.bebidas_vegetales', _vec((0, 1.0), (3, 0.4)))
             for i in range(4)]
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name, cat, vec in rows:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen,match_category,search_embedding)
                VALUES (%s,%s,'mercadona',1,now(),%s,%s::vector)""", (prefix + suffix, name, cat, str(vec.tolist())))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'openai_query_vector', lambda q: _vec((0, 1.0)))
    found = [r for r in http.get('/search', params={'q': 'leche de almendras', 'k': 50}).json()
             if r['id'].startswith(prefix)]
    assert [r['id'][len(prefix):] for r in found[:2]] == ['-alm1', '-alm2']
    assert all(r['text_rank'] == 2 for r in found[:6]) and 'choc' not in found[0]['id']


def test_una_palabra_la_categoria_la_elige_el_llm(client, monkeypatch):
    """«pollo»: los vecinos de OpenAI votan platos preparados; el LLM elige carnes.pollo y,
    dentro, primero lo que empieza por «pollo»."""
    http, prefix = client
    rows = [(f'-prep{i}', f'Pollo teriyaki con arroz {i}', 'preparados.listos', _vec((0, 1.0), (1, 0.1 * i)))
            for i in range(6)]
    rows += [('-cro', 'Croquetas de pollo', 'preparados.listos', _vec((0, 1.0)))]
    rows += [('-pech', 'Pechuga de pollo fileteada', 'carnes.pollo', _vec((0, 0.8), (2, 1.0))),
             ('-entero', 'Pollo entero', 'carnes.pollo', _vec((0, 0.8), (2, 1.2)))]
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name, cat, vec in rows:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen,match_category,search_embedding)
                VALUES (%s,%s,'mercadona',1,now(),%s,%s::vector)""", (prefix + suffix, name, cat, str(vec.tolist())))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'openai_query_vector', lambda q: _vec((0, 1.0)))
    monkeypatch.setattr(search, '_categories', [])  # la lista de categorías se cachea por hora
    asked = []

    def fake_llm(query, categories):
        asked.append(query)
        assert 'carnes.pollo' in categories and 'preparados.listos' in categories
        return ['carnes.pollo']
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-prueba')
    monkeypatch.setattr(search, 'llm_kinds', fake_llm)
    found = [r['id'][len(prefix):] for r in http.get('/search', params={'q': 'pollo', 'k': 50}).json()
             if r['id'].startswith(prefix)]
    assert found[:2] == ['-entero', '-pech']
    assert asked == ['pollo']
    # Con SEARCH_LLM_EVERY_QUERY=0, con más de una palabra no se pregunta al LLM.
    monkeypatch.setattr(search, 'LLM_EVERY_QUERY', False)
    http.get('/search', params={'q': 'pollo teriyaki', 'k': 5})
    assert asked == ['pollo']


def test_llm_de_categoria_cachea_y_descarta_ids_inventados(monkeypatch):
    calls = []

    class Resp:
        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': self.text}}]}

    answers = {'ternera': 'carnes.vacuno', 'naranjas': 'frutas.naranja', 'gel': 'higiene.gel: gel de ducha y baño'}

    def post(url, **kw):
        q = kw['json']['messages'][1]['content']
        calls.append(q)
        return Resp(answers[q])
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-prueba')
    monkeypatch.setattr(search, '_llm_down_until', 0.0)
    monkeypatch.setattr(search.requests, 'post', post)
    search._LLM_CACHE.clear()
    cats = ['carnes.vacuno', 'frutas.citricos', 'higiene.gel']
    # El modelo repite la línea «id: descripción» de la lista: vale el id.
    assert search.llm_kinds('gel', cats) == ['higiene.gel']
    assert search.llm_kinds('Ternera', cats) == ['carnes.vacuno']
    assert search.llm_kinds('ternera ', cats) == ['carnes.vacuno']
    assert search.llm_kinds('naranjas', cats) == []  # id que no existe: se ignora
    assert search.llm_kinds('naranjas', cats) == []
    assert calls == ['gel', 'ternera', 'naranjas']


def test_el_tipo_por_producto_manda_sobre_la_categoria_f7(client, monkeypatch):
    """0011: «uvas» y «yuca» comparten la hoja F7 «tropicales»; con search_category el
    LLM elige frutas.uvas y la yuca no se cuela en el bloque de lo buscado."""
    http, prefix = client
    rows = [('-yuca', 'Yuca', 'frutas.tropicales', 'verduras.tuberculos', _vec((0, 1.0))),
            ('-mango', 'Mango', 'frutas.tropicales', 'frutas.tropicales', _vec((0, 1.0), (1, 0.2))),
            ('-uva', 'Uva blanca sin semillas', 'frutas.tropicales', 'frutas.uvas', _vec((0, 0.7), (2, 1.0))),
            ('-pasas', 'Uvas pasas', 'frutas.deshidratadas', None, _vec((0, 0.6), (2, 1.0)))]
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name, cat, kind, vec in rows:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen,match_category,
                    search_category,search_embedding)
                VALUES (%s,%s,'mercadona',1,now(),%s,%s,%s::vector)""",
                         (prefix + suffix, name, cat, kind, str(vec.tolist())))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'openai_query_vector', lambda q: _vec((0, 1.0)))
    monkeypatch.setattr(search, '_categories', [])
    seen = {}

    def fake_llm(query, categories):
        seen['cats'] = categories
        return ['frutas.uvas']
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-prueba')
    monkeypatch.setattr(search, 'llm_kinds', fake_llm)
    found = [r['id'][len(prefix):] for r in http.get('/search', params={'q': 'uvas', 'k': 50}).json()
             if r['id'].startswith(prefix)]
    assert found[0] == '-uva'
    # Sin search_category (pasas) cuenta la de F7; las dos taxonomías conviven en la lista.
    assert {'frutas.uvas', 'verduras.tuberculos', 'frutas.deshidratadas'} <= set(seen['cats'])


def test_tipos_del_llm_varios_en_orden_y_con_ids_casi_bien():
    cats = ['higiene.gel', 'higiene.intimo', 'higiene.papel_higienico', 'limpieza.papel', 'verduras.ajos',
            'aceites.especias']
    assert search.parse_kinds('higiene.gel, higiene.intimo', cats) == ['higiene.gel', 'higiene.intimo']
    assert search.parse_kinds('verduras.ajos: ajos frescos\naceites.especias', cats) == ['verduras.ajos', 'aceites.especias']
    # Familia equivocada pero hoja única: se corrige; «ninguna» y lo inventado, fuera.
    assert search.parse_kinds('limpieza.papel_higienico', cats) == ['higiene.papel_higienico']
    assert search.parse_kinds('ninguna', cats) == [] and search.parse_kinds('frutas.kiwi', cats) == []
    kind_of = {'a': 'aceites.especias', 'b': 'verduras.ajos', 'c': None, 'd': 'verduras.ajos'}
    assert search.order_by_kinds(['a', 'b', 'c', 'd'], ['verduras.ajos', 'aceites.especias'], kind_of) == ['b', 'd', 'a', 'c']


def test_si_el_llm_dice_ninguna_no_se_filtra_por_tipo(client, monkeypatch):
    http, prefix = client
    rows = [('-a', 'Granizado de limón', 'congelados.helados', _vec((0, 1.0))),
            ('-b', 'Polo de hielo', 'congelados.helados', _vec((0, 0.99), (1, 0.1))),
            ('-c', 'Gel de ducha avena', 'higiene.gel', _vec((0, 0.5), (2, 1.0)))]
    with catalogue.app_conn('test') as conn:
        conn.execute('RESET ROLE')
        for suffix, name, cat, vec in rows:
            conn.execute("""INSERT INTO products (id,name,supermarket,price,last_seen,search_category,search_embedding)
                VALUES (%s,%s,'mercadona',1,now(),%s,%s::vector)""", (prefix + suffix, name, cat, str(vec.tolist())))
        conn.execute('SET LOCAL ROLE app_user')
    monkeypatch.setattr(search, 'app_conn', catalogue.app_conn)
    monkeypatch.setattr(search, 'openai_query_vector', lambda q: _vec((0, 1.0)))
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-prueba')
    monkeypatch.setattr(search, 'llm_kinds', lambda q, c: [])
    found = [r for r in http.get('/search', params={'q': 'gel', 'k': 50}).json() if r['id'].startswith(prefix)]
    # Sin filtro por tipo, el texto («gel») sube el gel; con el voto de vecinos ganarían los helados.
    assert found[0]['id'] == prefix + '-c' and all(r['text_rank'] == 1 for r in found)


def test_fallos_del_llm_pausan_solo_tras_varios_seguidos_y_otros_no_cuenta(monkeypatch):
    calls = []

    def boom(url, **kw):
        calls.append(kw['json']['messages'][1]['content'])
        raise search.requests.ReadTimeout()
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-prueba')
    monkeypatch.setattr(search, '_llm_down_until', 0.0)
    monkeypatch.setattr(search, '_llm_fails', 0)
    monkeypatch.setattr(search.requests, 'post', boom)
    search._LLM_CACHE.clear()
    cats = ['higiene.gel', 'otros']
    # Un fallo suelto no corta a los demás: se sigue preguntando hasta el tercero seguido.
    assert [search.llm_kinds(q, cats) for q in ('a', 'b', 'c', 'd')] == [None] * 4
    assert calls == ['a', 'b', 'c']

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': 'otros, higiene.gel'}}]}
    monkeypatch.setattr(search, '_llm_down_until', 0.0)
    monkeypatch.setattr(search.requests, 'post', lambda url, **kw: Resp())
    assert search.llm_kinds('gel', cats) == ['higiene.gel']
