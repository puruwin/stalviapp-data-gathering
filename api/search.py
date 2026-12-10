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

    Primero los que contienen todas las palabras y empiezan por la primera
    (``text_head``: «Huevos camperos»), luego los que solo las contienen
    (``text_match``: «Flan de huevo»), y dentro de cada grupo por parecido semántico.
    """
    qvec = embed_query(query)
    terms = query_terms(query) or [plain(query)]
    patterns = ['%' + t.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%' for t in terms]
    text_match = "(" + " AND ".join([f"{_SQL_PLAIN} LIKE %s"] * len(patterns)) + ")"
    # El nombre EMPIEZA por lo buscado («Huevos grandes L») frente a que solo lo
    # contenga («Flan de huevo»): con 181 nombres con «huevo», el parecido semántico
    # ponía flanes y pasta delante y los huevos quedaban fuera del corte.
    head = f"{_SQL_PLAIN} ~ %s"
    head_pattern = '^[^a-z]*' + re.escape(terms[0])
    with app_conn(user_id) as conn, conn.cursor() as cur:
        source, params, _ = _source(province)
        # Los productos sin vector siguen disponibles mediante búsqueda textual.
        cur.execute(f"""SELECT * FROM (SELECT p.id,p.name,p.supermarket,p.price,p.price_per_unit,p.unit,p.brand,
            p.image_url,p.master_category_id,
            CASE WHEN p.embedding IS NOT NULL THEN 1-(p.embedding <=> %s) ELSE 0 END AS similarity,
            {text_match} AS text_match, ({text_match} AND {head}) AS text_head,
            p.embedding IS NOT NULL AS has_embedding
            FROM {source}) p
            WHERE p.has_embedding OR p.text_match
            ORDER BY p.text_head DESC,p.text_match DESC,p.similarity DESC,p.id LIMIT %s""",
            [qvec, *patterns, *patterns, head_pattern, *params, k])
        rows = cur.fetchall()
    for r in rows:
        r.pop("has_embedding", None)
        r["text_rank"] = 2 if r.pop("text_head") else 1 if r["text_match"] else 0
        # Serializa numéricos a float para JSON limpio.
        for key in ("price", "price_per_unit", "similarity"):
            if r.get(key) is not None:
                r[key] = float(r[key])
    return rows
