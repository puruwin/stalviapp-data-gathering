"""
Búsqueda de productos para el API.

Por defecto es híbrida (``search_hybrid``): texto con stemming en español +
vectores de OpenAI (migración 0010), combinados por posición (RRF), y delante
los de la categoría que se busca, votada por los 10 vecinos más cercanos de OpenAI. En el
banco api/eval da P@5 0,97 frente a 0,91 de las reglas de texto con MiniLM.

Si OpenAI no responde, no hay clave o aún no hay vectores, se usa
``search_rules`` (reglas de texto + MiniLM local): el buscador nunca se cae.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import time
from collections import Counter, OrderedDict
from typing import Dict, List, Optional

import numpy as np
import requests

# El modelo de embeddings vive en el paquete del scraper. Lo añadimos al path
# para reutilizar embed_texts sin duplicar el wrapper de fastembed.
_SCRAPER_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scraper")
if _SCRAPER_DIR not in sys.path:
    sys.path.insert(0, _SCRAPER_DIR)

from embeddings.model import embed_query  # noqa: E402

from matching.attributes import plain  # noqa: E402
from matching.search_taxonomy import LEAVES  # noqa: E402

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



def search_rules(user_id: str, query: str, k: int = 20, province: str = '') -> List[dict]:
    """Reglas de texto + MiniLM: la búsqueda de respaldo si OpenAI no está.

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


# --- Búsqueda híbrida (0010) ---------------------------------------------------

log = logging.getLogger(__name__)
OPENAI_MODEL = "text-embedding-3-small"
OPENAI_DIMENSIONS = 512            # igual que los vectores del catálogo (F7 y 0010)
CANDIDATES = 200                   # por cada lista antes de combinar, como en api/eval
RRF_K = 60
INTENT_VOTES = 10
_QUERY_CACHE: "OrderedDict[str, np.ndarray]" = OrderedDict()
_QUERY_CACHE_SIZE = 5000
_COOLDOWN_S = 60.0                 # tras un fallo de OpenAI, ni lo intentamos durante un minuto
_down_until = 0.0


def openai_query_vector(query: str) -> Optional[np.ndarray]:
    """Vector de la búsqueda, con caché en memoria; None si no hay clave o OpenAI falla."""
    global _down_until
    key = os.getenv("OPENAI_API_KEY")
    text = re.sub(r"\s+", " ", query.strip().lower())
    if not key or not text or time.monotonic() < _down_until:
        return None
    if text in _QUERY_CACHE:
        _QUERY_CACHE.move_to_end(text)
        return _QUERY_CACHE[text]
    try:
        resp = requests.post("https://api.openai.com/v1/embeddings", timeout=(1.5, 2.5),
                             headers={"Authorization": f"Bearer {key}"},
                             json={"model": OPENAI_MODEL, "input": [text], "dimensions": OPENAI_DIMENSIONS})
        resp.raise_for_status()
        vec = np.asarray(resp.json()["data"][0]["embedding"], dtype=np.float32)
    except Exception as exc:  # red, cuota, clave… cualquier fallo → reglas locales
        log.warning("OpenAI embeddings no disponible (%s); búsqueda por reglas durante %ds",
                    type(exc).__name__, int(_COOLDOWN_S))
        _down_until = time.monotonic() + _COOLDOWN_S
        return None
    vec /= np.linalg.norm(vec) or 1.0
    _QUERY_CACHE[text] = vec
    if len(_QUERY_CACHE) > _QUERY_CACHE_SIZE:
        _QUERY_CACHE.popitem(last=False)
    return vec


def rrf(*rankings: List[str]) -> List[str]:
    """Combina rankings por posición (reciprocal rank fusion); empata por orden de llegada."""
    score: Dict[str, float] = {}
    for ranking in rankings:
        for pos, pid in enumerate(ranking):
            score[pid] = score.get(pid, 0.0) + 1 / (RRF_K + pos + 1)
    return sorted(score, key=lambda p: -score[p])


def search_intent(ranking: List[str], category: Dict[str, Optional[str]]) -> Optional[str]:
    """La categoría que se busca: la más votada entre los primeros resultados."""
    votes = Counter(category.get(p) for p in ranking[:INTENT_VOTES] if category.get(p))
    return votes.most_common(1)[0][0] if votes else None


# Búsquedas de una palabra: el vector se empareja por ortografía («gel» → Ginebra,
# «ternera» → tetina) y el voto de vecinos elige mal la categoría («pollo» → platos
# preparados). La categoría la elige un LLM de la lista de tipos (search_category, 0011).
# Reescribir la consulta con el LLM salía peor (el vector se agarraba a «frescas», «blanco»…).
SEARCH_LLM_MODEL = os.getenv("SEARCH_LLM_MODEL", "gpt-4o-mini")
LLM_CATEGORY_PROMPT = (
    "Eres el buscador de una app de supermercados en España. Dada la búsqueda del "
    "usuario, responde SOLO con el identificador de la categoría de la lista que "
    "contiene el producto básico que quiere comprar (no platos preparados ni "
    "productos que solo lo llevan como ingrediente, salvo que lo pida). Si ninguna "
    "encaja, responde «ninguna».\n\nCategorías:\n")
MAX_KINDS = 4
# El LLM elige el tipo en todas las búsquedas (no solo las de una palabra), y si no da
# ninguno válido no se filtra por tipo (el voto de vecinos de tipos finos era peor).
LLM_EVERY_QUERY = os.getenv("SEARCH_LLM_EVERY_QUERY", "1") == "1"
LLM_NO_VOTE = os.getenv("SEARCH_LLM_NO_VOTE", "1") == "1"
# El LLM tiene su propia pausa, y solo tras varios fallos seguidos: con la pausa común de
# los vectores, un único timeout dejaba a todos los usuarios sin tipos durante un minuto.
_LLM_TIMEOUT = (1.5, 4.0)
_LLM_MAX_FAILS = 3
_LLM_COOLDOWN_S = 30.0
_llm_fails = 0
_llm_down_until = 0.0
_LLM_CACHE: Dict[str, List[str]] = {}
_categories: List[str] = []
_categories_at = 0.0


def _category_list(cur) -> List[str]:
    """Los tipos de producto del catálogo (search_category, o match_category donde falte),
    refrescados cada hora."""
    global _categories, _categories_at
    if not _categories or time.monotonic() - _categories_at > 3600:
        cur.execute("""SELECT DISTINCT COALESCE(search_category, match_category) AS kind FROM products
            WHERE COALESCE(search_category, match_category) IS NOT NULL ORDER BY 1""")
        _categories = [r["kind"] for r in cur.fetchall()]
        _categories_at = time.monotonic()
    return _categories


# Varios tipos, de más a menos probable: una palabra suele valer para más de una hoja
# («yogur», «gel» de ducha o íntimo, «ajo» fresco). Con una sola hoja el LLM respondía
# «ninguna» en esos casos, y el voto de vecinos que quedaba era peor que no filtrar.
LLM_KINDS_PROMPT = (
    "Eres el buscador de una app de supermercados en España. Dada la búsqueda del "
    "usuario, responde con los identificadores de la lista de los tipos de producto "
    "que quiere comprar, de más a menos probable, separados por comas, como mucho "
    f"{MAX_KINDS}. Pon primero el producto básico que más se compra con esas palabras "
    "(lo fresco o en su forma natural antes que en polvo, en salsa o procesado). Si la "
    "búsqueda es genérica o ambigua, da todos los tipos que encajan en vez de abstenerte. "
    "Solo tipos que SON lo buscado: no platos preparados ni productos que solo lo llevan "
    "como ingrediente o sabor, salvo que lo pida. Responde «ninguna» solo si ningún tipo "
    "de la lista tiene que ver con la búsqueda.\n\nTipos:\n")


def kinds_prompt(categories: List[str]) -> str:
    return LLM_KINDS_PROMPT + "\n".join(f"{c}: {LEAVES[c]}" if LEAVES.get(c) else c for c in categories)


def parse_kinds(answer: str, categories: List[str]) -> List[str]:
    """Los ids válidos de la respuesta, en orden. Acepta «id: descripción» y un id con la
    familia equivocada si la hoja es única («limpieza.papel_higienico» → higiene.…)."""
    valid = set(categories)
    by_leaf: Dict[str, List[str]] = {}
    for c in categories:
        by_leaf.setdefault(c.rsplit(".", 1)[-1], []).append(c)
    out: List[str] = []
    for part in re.split(r"[,\n]", answer):
        token = part.split(":")[0].strip().strip(".«»\"'- ")
        if token not in valid:
            same = by_leaf.get(token.rsplit(".", 1)[-1], [])
            token = same[0] if len(same) == 1 else ""
        if token and token not in out:
            out.append(token)
    return out[:MAX_KINDS]


def order_by_kinds(ranking: List[str], kinds: List[str], kind_of: Dict[str, Optional[str]]) -> List[str]:
    """Primero lo del tipo más probable, luego el siguiente…; dentro de cada bloque y en el
    resto, el orden que traía ``ranking``."""
    pos = {k: i for i, k in enumerate(kinds)}
    return sorted(ranking, key=lambda p: pos.get(kind_of.get(p), len(kinds)))  # sort estable


def llm_kinds(query: str, categories: List[str]) -> Optional[List[str]]:
    """Tipos de producto que busca quien escribe ``query`` según el LLM: [] si dice que
    ninguno, None si no se le puede preguntar o falla."""
    global _llm_fails, _llm_down_until
    key = os.getenv("OPENAI_API_KEY")
    text = re.sub(r"\s+", " ", query.strip().lower())
    if text in _LLM_CACHE:
        return _LLM_CACHE[text]
    if not key or not SEARCH_LLM_MODEL or not categories or time.monotonic() < _llm_down_until:
        return None
    try:
        resp = requests.post("https://api.openai.com/v1/chat/completions", timeout=_LLM_TIMEOUT,
                             headers={"Authorization": f"Bearer {key}"},
                             json={"model": SEARCH_LLM_MODEL, "temperature": 0, "max_tokens": 60, "messages": [
                                 {"role": "system", "content": kinds_prompt(categories)},
                                 {"role": "user", "content": text}]})
        resp.raise_for_status()
        answer = resp.json()["choices"][0]["message"]["content"]
    except Exception as exc:
        _llm_fails += 1
        if _llm_fails >= _LLM_MAX_FAILS:
            _llm_down_until = time.monotonic() + _LLM_COOLDOWN_S
            _llm_fails = 0
        log.warning("LLM de tipos no disponible (%s); sin filtro por tipo", type(exc).__name__)
        return None
    _llm_fails = 0
    # «ninguna» también se guarda: no se vuelve a preguntar. «otros» (bazar, menaje…) no
    # es un tipo buscable: subiría cientos de productos sin relación.
    _LLM_CACHE[text] = [k for k in parse_kinds(answer, categories) if k != "otros"]
    if len(_LLM_CACHE) > _QUERY_CACHE_SIZE:
        _LLM_CACHE.pop(next(iter(_LLM_CACHE)))
    return _LLM_CACHE[text]


def head_first(query: str, ranking: List[str], names: Dict[str, str]) -> List[str]:
    """Una palabra: primero los nombres que EMPIEZAN por ella («Pollo entero» antes que
    «Croquetas de pollo»), sin cambiar el orden dentro de cada grupo."""
    terms = query_terms(query)
    if len(terms) != 1:
        return ranking
    head = re.compile("^[^a-z]*" + re.escape(terms[0]))
    starts = [p for p in ranking if head.search(plain(names[p]))]
    chosen = set(starts)
    return starts + [p for p in ranking if p not in chosen]


def search_hybrid(user_id: str, query: str, k: int, province: str, qvec: np.ndarray) -> List[dict]:
    with app_conn(user_id) as conn, conn.cursor() as cur:
        cur.execute("""SELECT id FROM products
            WHERE to_tsvector('spanish', name) @@ plainto_tsquery('spanish', %s)
            ORDER BY ts_rank_cd(to_tsvector('spanish', name), plainto_tsquery('spanish', %s)) DESC,
                length(name), id
            LIMIT %s""", (query, query, CANDIDATES * 4))
        lexical = [r["id"] for r in cur.fetchall()]
        cur.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(CANDIDATES * 2),))
        cur.execute("""SELECT id FROM products WHERE search_embedding IS NOT NULL
            ORDER BY search_embedding <=> %s LIMIT %s""", (qvec, CANDIDATES * 2))
        semantic = [r["id"] for r in cur.fetchall()]
        source, params, _ = _source(province, set(lexical) | set(semantic))
        cur.execute(f"""SELECT p.id,p.name,p.supermarket,p.price,p.price_per_unit,p.unit,p.brand,p.image_url,
                p.master_category_id,COALESCE(p.search_category,p.match_category) AS kind,
                CASE WHEN p.search_embedding IS NOT NULL THEN 1-(p.search_embedding <=> %s) ELSE 0 END AS similarity
            FROM {source}""", [qvec, *params])
        rows = {r["id"]: r for r in cur.fetchall()}
        single = len(query_terms(query)) == 1
        # Sin clave o sin modelo no hay LLM: entonces votan los vecinos, como antes de 0011.
        ask = (single or LLM_EVERY_QUERY) and bool(os.getenv("OPENAI_API_KEY")) and bool(SEARCH_LLM_MODEL)
        categories = _category_list(cur) if ask else []
    # La provincia se aplica antes de cortar, como en search_rules.
    lexical = [p for p in lexical if p in rows][:CANDIDATES]
    semantic = [p for p in semantic if p in rows][:CANDIDATES]
    ranking = rrf(lexical, semantic)
    # El tipo de producto por producto (0011) donde lo hay; si no, la categoría F7.
    category = {p: rows[p]["kind"] for p in ranking}
    # El tipo lo dice el LLM. Si responde «ninguna» o falla, no se filtra por tipo: el voto
    # de vecinos con tipos finos era peor (banco: «uvas» → vinos «Mar de Uvas»). Solo se
    # vota cuando no se le pregunta (sin clave, o SEARCH_LLM_EVERY_QUERY=0 y varias palabras).
    kinds = llm_kinds(query, categories) if ask else None
    if (not ask) or (not kinds and not LLM_NO_VOTE):
        voted = search_intent(semantic, category)
        kinds = [voted] if voted else []
    kinds = kinds or []
    if single:
        ranking = head_first(query, ranking, {p: rows[p]["name"] for p in ranking})
    in_lexical = set(lexical)
    # Lo de la categoría buscada, delante; dentro y fuera, el orden combinado.
    ordered = order_by_kinds(ranking, kinds, category)
    wanted = set(kinds)
    out = []
    for pos, pid in enumerate(ordered[:k]):
        r = rows[pid]
        r.pop("kind", None)
        r["text_match"] = pid in in_lexical
        # ≥2 = tipo buscado, 1 = el resto; dentro, el orden combinado (como se midió en api/eval).
        # Con varios tipos, el más probable pesa más (rank_results no los mezcla al ordenar por precio).
        r["text_rank"] = 1 + len(kinds) - kinds.index(category[pid]) if category[pid] in wanted else 1
        # Relevancia para agrupar en api/compare: decrece con la posición del ranking.
        r["score"] = round(1 / (1 + pos / RRF_K), 4)
        for key in ("price", "price_per_unit", "similarity"):
            if r.get(key) is not None:
                r[key] = float(r[key])
        out.append(r)
    return out


def search_products(user_id: str, query: str, k: int = 20, province: str = '') -> List[dict]:
    """Búsqueda híbrida con OpenAI; si no se puede, las reglas de texto + MiniLM."""
    qvec = openai_query_vector(query)
    if qvec is not None:
        try:
            rows = search_hybrid(user_id, query, k, province, qvec)
            if rows:
                return rows
        except Exception:  # p. ej. BD sin la migración 0010
            log.exception("Búsqueda híbrida fallida; se usan las reglas")
    return search_rules(user_id, query, k, province)
