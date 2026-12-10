"""Banco de relevancia del buscador: ¿los 5 primeros resultados son lo buscado?

Compara variantes de ranking con la misma métrica en vez de mirar casos sueltos.
Cada consulta de ``consultas.tsv`` lleva las ``match_category`` aceptadas; un
resultado cuenta como bueno si su categoría está entre ellas (el catalogado F7
tiene ruido, igual para todas las variantes).

Solo lee la BD. Con ``--openai`` embebe el catálogo con text-embedding-3-small
(unos céntimos; caché en disco aparte de la de F7) y cada consulta.

  .venv/bin/python -m api.eval.relevancia --province 03 [--openai] [--detalle]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Callable, Dict, List

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scraper"))

from embeddings.model import embed_query  # noqa: E402

from api import search  # noqa: E402
from api.catalogue import _source  # noqa: E402
from api.db import owner_conn  # noqa: E402

K = 5
RRF_K = 60


def load_queries(path: Path) -> List[tuple]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        query, cats = line.split("\t")
        out.append((query, set(cats.split(","))))
    return out


def load_catalogue(province: str) -> Dict[str, dict]:
    source, params, _ = _source(province)
    with owner_conn() as conn:
        rows = conn.execute(f"""SELECT p.id, p.name, p.brand, p.category, p.match_category, p.supermarket,
            p.embedding::text AS emb FROM {source}""", params).fetchall()
    for r in rows:
        r["emb"] = np.asarray(json.loads(r["emb"]), dtype=np.float32) if r["emb"] else None
    return {r["id"]: r for r in rows}


def lexical(query: str, ids: set, limit: int = 200) -> List[str]:
    """Full-text de Postgres en español (stemming): «huevos» = «huevo»."""
    with owner_conn() as conn:
        rows = conn.execute("""SELECT id FROM products
            WHERE to_tsvector('spanish', name) @@ plainto_tsquery('spanish', %s)
            ORDER BY ts_rank_cd(to_tsvector('spanish', name), plainto_tsquery('spanish', %s)) DESC, length(name), id
            LIMIT %s""", (query, query, limit * 4)).fetchall()
    return [r["id"] for r in rows if r["id"] in ids][:limit]


def semantic(qvec: np.ndarray, ids: List[str], matrix: np.ndarray, limit: int = 200) -> List[str]:
    scores = matrix @ (qvec / np.linalg.norm(qvec))
    top = np.argsort(-scores)[:limit]
    return [ids[i] for i in top]


def rrf(*rankings: List[str]) -> List[str]:
    score: Counter = Counter()
    for ranking in rankings:
        for pos, pid in enumerate(ranking):
            score[pid] += 1 / (RRF_K + pos + 1)
    return [pid for pid, _ in score.most_common()]


def with_intent(ranking: List[str], catalogue: Dict[str, dict], votes: int = 10) -> List[str]:
    """Categoría de la búsqueda = la más votada entre los primeros resultados; esa va delante."""
    cats = Counter(catalogue[p]["match_category"] for p in ranking[:votes] if catalogue[p]["match_category"])
    if not cats:
        return ranking
    intent = cats.most_common(1)[0][0]
    return ([p for p in ranking if catalogue[p]["match_category"] == intent]
            + [p for p in ranking if catalogue[p]["match_category"] != intent])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--province", default="03")
    ap.add_argument("--openai", action="store_true")
    ap.add_argument("--detalle", action="store_true", help="top 5 de las consultas que fallan")
    args = ap.parse_args()

    queries = load_queries(Path(__file__).with_name("consultas.tsv"))
    catalogue = load_catalogue(args.province)
    ids = set(catalogue)
    mini_ids = [p for p in catalogue if catalogue[p]["emb"] is not None]
    mini = np.stack([catalogue[p]["emb"] for p in mini_ids])
    mini /= np.linalg.norm(mini, axis=1, keepdims=True)
    print(f"Catálogo provincia {args.province}: {len(ids)} productos, {len(mini_ids)} con vector MiniLM")

    variants: Dict[str, Callable[[str], List[str]]] = {}
    variants["actual (producción)"] = lambda q: [r["id"] for r in search.search_products("00000000-0000-0000-0000-000000000000", q, 50, args.province)]
    variants["texto (full-text es)"] = lambda q: lexical(q, ids)
    variants["MiniLM"] = lambda q: semantic(embed_query(q), mini_ids, mini)
    variants["híbrido MiniLM"] = lambda q: rrf(lexical(q, ids), semantic(embed_query(q), mini_ids, mini))
    variants["híbrido MiniLM + intención"] = lambda q: with_intent(variants["híbrido MiniLM"](q), catalogue)

    if args.openai:
        from matching import openai_vectors as ov
        cache = ROOT / ".cache" / "openai_search_vectors.npz"
        f7 = ROOT / ".cache" / "openai_vectors.npz"
        if not cache.exists() and f7.exists():
            shutil.copy(f7, cache)
        texts = {p: ov.product_text(r["name"], r["brand"] or "", r["category"] or "") for p, r in catalogue.items()}
        vectors = ov.load_vectors(texts, cache)
        oa_ids = list(vectors)
        oa = np.stack([vectors[p] for p in oa_ids])
        oa /= np.linalg.norm(oa, axis=1, keepdims=True)
        qcache: Dict[str, np.ndarray] = {}

        def oq(q: str) -> np.ndarray:
            if q not in qcache:
                qcache[q] = ov._embed_batch([q], os.environ["OPENAI_API_KEY"])[0]
            return qcache[q]
        variants["OpenAI"] = lambda q: semantic(oq(q), oa_ids, oa)
        variants["híbrido OpenAI"] = lambda q: rrf(lexical(q, ids), semantic(oq(q), oa_ids, oa))
        variants["híbrido OpenAI + intención"] = lambda q: with_intent(variants["híbrido OpenAI"](q), catalogue)

    results = {}
    for name, fn in variants.items():
        p5, hit1, fails = [], [], []
        for query, cats in queries:
            top = [p for p in fn(query) if p in ids][:K]
            good = [catalogue[p]["match_category"] in cats for p in top]
            p5.append(sum(good) / K)
            hit1.append(bool(good[:1] and good[0]))
            if sum(good) < 3:
                fails.append((query, [(catalogue[p]["name"], catalogue[p]["supermarket"]) for p in top]))
        results[name] = (np.mean(p5), np.mean(hit1), fails)
        print(f"{name:30s} P@5 {np.mean(p5):.2f}   acierto@1 {np.mean(hit1):.2f}   "
              f"consultas con <3/5 buenas: {len(fails)}/{len(queries)}")
    if args.detalle:
        for name, (_, _, fails) in results.items():
            print(f"\n== {name}: fallos ==")
            for query, top in fails:
                print(f"  {query}: " + " | ".join(f"{n} ({s})" for n, s in top))


if __name__ == "__main__":
    main()
