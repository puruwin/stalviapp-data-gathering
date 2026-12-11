"""Categorías de búsqueda (0011): lotes al LLM, ids inventados repreguntados, caché en disco."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import search_categories as sc  # noqa: E402
from matching.search_taxonomy import LEAVES, VERSION  # noqa: E402


class _Resp:
    status_code = 200

    def __init__(self, answer):
        self.answer = answer

    def json(self):
        return {'choices': [{'message': {'content': json.dumps(self.answer)}}],
                'usage': {'prompt_tokens': 10, 'completion_tokens': 2}}


def test_clasifica_por_lotes_repregunta_lo_invalido_y_cachea(tmp_path, monkeypatch):
    truth = {'Pollo entero': 'carnes.pollo', 'Ajo molido | Especias': 'aceites.especias',
             'Fregona algodón': 'limpieza.utensilios'}
    calls = []

    def post(url, headers, json, timeout):
        lines = [l.split('. ', 1)[1] for l in json['messages'][1]['content'].splitlines()]
        calls.append(lines)
        # En el primer lote el modelo se inventa un id para la fregona.
        first = len(calls) == 1
        return _Resp({str(i): ('limpieza.fregonas' if first and t.startswith('Fregona') else truth[t])
                      for i, t in enumerate(lines, 1)})
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-prueba')
    monkeypatch.setattr(sc.requests, 'post', post)
    cache = tmp_path / 'cats.json'
    texts = {'p1': 'Pollo entero', 'p2': 'Ajo molido | Especias', 'p3': 'Fregona algodón'}
    assert sc.classify(texts, cache) == {'p1': 'carnes.pollo', 'p2': 'aceites.especias', 'p3': 'limpieza.utensilios'}
    assert len(calls) == 2 and calls[1] == ['Fregona algodón']
    # Segunda vez: todo sale de la caché, sin llamar al modelo.
    assert sc.classify(texts, cache)['p3'] == 'limpieza.utensilios' and len(calls) == 2


def test_el_digest_cambia_con_la_taxonomia(monkeypatch):
    before = sc.digest('Pollo entero')
    monkeypatch.setattr(sc, 'VERSION', VERSION + 'x')
    assert sc.digest('Pollo entero') != before
    assert 'limpieza.fregonas' not in LEAVES and 'otros' in LEAVES
