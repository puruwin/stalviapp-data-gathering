"""
Búsqueda semántica de productos para el API.

Reutiliza el modelo de embeddings del scraper (F2) para embeber la query en
Python — el front NO puede calcular el embedding en JS. Aquí se añade a la SQL
de F2 los campos que la UI necesita (imagen, marca, precio/unidad).
"""

from __future__ import annotations

import os
import re
import sys
from typing import List

# El modelo de embeddings vive en el paquete del scraper. Lo añadimos al path
# para reutilizar embed_texts sin duplicar el wrapper de fastembed.
_SCRAPER_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scraper")
if _SCRAPER_DIR not in sys.path:
    sys.path.insert(0, _SCRAPER_DIR)

from embeddings.model import embed_query  # noqa: E402

from matching.attributes import plain  # noqa: E402

from .db import app_conn  # noqa: E402
from .catalogue import _source  # noqa: E402

# Palabras que no deciden si un producto es lo buscado ("leche DE cabra").
_STOPWORDS = {"de", "del", "la", "las", "el", "los", "y", "e", "en", "a", "al", "para", "por", "un", "una"}
# Tildes fuera en SQL, igual que plain() en Python.
_SQL_PLAIN = "translate(lower(p.name),'áàäâéèëêíìïîóòöôúùüûñç','aaaaeeeeiiiioooouuuunc')"


def query_terms(query: str) -> List[str]:
    """Palabras de la búsqueda que el nombre tiene que contener, sin tildes.

    El orden no importa: «leche de cabra semidesnatada» y «Leche semidesnatada
    de cabra Hacendado» son lo mismo. Se quita la s del plural para que
    «huevos» encuentre «Huevo» (y al revés, porque se busca como subcadena).
    """
    terms = []
    for word in re.findall(r"[a-z0-9ñ]+", plain(query)):
        if word in _STOPWORDS:
            continue
        if len(word) > 4 and word.endswith("s"):
            word = word[:-1]
        if word not in terms:
            terms.append(word)
    return terms



def search_products(user_id: str, query: str, k: int = 20, province: str = '') -> List[dict]:
    """Devuelve los k productos más parecidos a la query (catálogo público).

    ``text_rank`` ordena antes que el parecido semántico (MiniLM da 0,66 a «Flan
    de huevo» y 0,08 a «Huevos grandes L» para «huevos»):

    - 3: de la categoría buscada y empieza por lo buscado («Huevos grandes L»).
    - 2: contiene todas las palabras y es de la categoría buscada («Claras de
      huevo», «Tableta de chocolate negro»). La categoría
      buscada es la ``match_category`` más frecuente entre los nombres que
      EMPIEZAN por lo buscado («Huevos camperos» → lacteos.huevos); «Huevo
      Kinder» empieza por «huevo» pero es de otra categoría y queda en 1. Un
      producto aún sin catalogar que empieza por lo buscado cuenta como 3.
    - 1: contiene todas las palabras («Flan de huevo»).
    - 0: solo se parece por significado.
    """
    qvec = embed_query(query)
    terms = query_terms(query) or [plain(query)]
    patterns = ['%' + t.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%' for t in terms]
    text_match = "(" + " AND ".join([f"{_SQL_PLAIN} LIKE %s"] * len(patterns)) + ")"
    head = f"{_SQL_PLAIN} ~ %s"
    head_pattern = '^[^a-z]*' + re.escape(terms[0])
    with app_conn(user_id) as conn, conn.cursor() as cur:
        source, params, _ = _source(province)
        # Los productos sin vector siguen disponibles mediante búsqueda textual.
        cur.execute(f"""WITH c AS (
                SELECT p.id,p.name,p.supermarket,p.price,p.price_per_unit,p.unit,p.brand,p.image_url,
                    p.master_category_id,p.match_category,
                    CASE WHEN p.embedding IS NOT NULL THEN 1-(p.embedding <=> %s) ELSE 0 END AS similarity,
                    {text_match} AS text_match, {head} AS text_head,
                    p.embedding IS NOT NULL AS has_embedding
                FROM {source}),
            target AS (
                SELECT match_category FROM c
                WHERE text_match AND text_head AND match_category IS NOT NULL
                GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1)
            SELECT c.*, CASE
                    WHEN c.text_match AND c.text_head AND (c.match_category = (SELECT match_category FROM target)
                        OR c.match_category IS NULL OR NOT EXISTS (SELECT 1 FROM target)) THEN 3
                    WHEN c.text_match AND c.match_category = (SELECT match_category FROM target) THEN 2
                    WHEN c.text_match THEN 1 ELSE 0 END AS text_rank
            FROM c
            WHERE c.has_embedding OR c.text_match
            ORDER BY text_rank DESC, c.similarity DESC, c.id LIMIT %s""",
            [qvec, *patterns, head_pattern, *params, k])
        rows = cur.fetchall()
    for r in rows:
        for key in ("has_embedding", "text_head", "match_category"):
            r.pop(key, None)
        # Serializa numéricos a float para JSON limpio.
        for key in ("price", "price_per_unit", "similarity"):
            if r.get(key) is not None:
                r[key] = float(r[key])
    return rows
