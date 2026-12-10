"""Vectores de búsqueda (0010): solo se recalcula lo nuevo o lo que cambió de texto."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from matching.openai_vectors import _digest, product_text  # noqa: E402

import search_vectors  # noqa: E402


class _Conn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, _sql):
        return self

    def fetchall(self):
        return self.rows


def test_pendientes_son_los_nuevos_y_los_que_cambian_de_texto():
    same = product_text('Huevos L', 'DIA', 'Huevos')
    rows = [('igual', 'Huevos L', 'DIA', 'Huevos', _digest(same)),
            ('nuevo', 'Leche entera', None, 'Leche', None),
            ('renombrado', 'Leche semi', None, 'Leche', _digest(product_text('Leche', '', 'Leche')))]
    assert search_vectors.pending(_Conn(rows)) == {'nuevo': 'Leche entera | Leche', 'renombrado': 'Leche semi | Leche'}
    assert set(search_vectors.pending(_Conn(rows), everything=True)) == {'igual', 'nuevo', 'renombrado'}
