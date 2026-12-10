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
from typing import Callable, Dict, List, Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scraper"))

from embeddings.model import embed_query  # noqa: E402

from matching.attributes import plain  # noqa: E402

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


def rules_rank(query: str, catalogue: Dict[str, dict], semantic_ranking: List[str]) -> List[str]:
    """Las reglas de texto de producción (niveles 3/2/1/0 de search_products) con
    otro orden semántico dentro de cada nivel, para cambiar solo el modelo."""
    import re
    terms = search.query_terms(query) or [plain(query)]
    head = re.compile("^[^a-z]*" + re.escape(terms[0]))
    pos = {p: i for i, p in enumerate(semantic_ranking)}
    match = {p for p, r in catalogue.items() if all(t in plain(r["name"]) for t in terms)}
    heads = {p for p in match if head.search(plain(catalogue[p]["name"]))}
    votes = Counter(catalogue[p]["match_category"] for p in heads if catalogue[p]["match_category"])
    target = votes.most_common(1)[0][0] if votes else None

    def level(p: str) -> int:
        if p not in match:
            return 0
        cat = catalogue[p]["match_category"]
        if p in heads and (target is None or cat is None or cat == target):
            return 3
        return 2 if cat == target else 1
    pool = match | set(semantic_ranking)
    return sorted(pool, key=lambda p: (-level(p), pos.get(p, len(pos)), p))


def load_judgement(path: Path) -> Dict[tuple, bool]:
    """consulta<TAB>id<TAB>1|0 (más columnas informativas permitidas)."""
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        out[(parts[0], parts[1])] = parts[2].strip() == "1"
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--province", default="03")
    ap.add_argument("--openai", action="store_true")
    ap.add_argument("--detalle", action="store_true", help="top 5 de las consultas que fallan")
    ap.add_argument("--volcar", type=Path, help="TSV con el top 10 de todas las variantes, para juzgar")
    ap.add_argument("--intencion", action="store_true", help="categorías votadas por los vecinos de OpenAI")
    ap.add_argument("--juicio", type=Path, help="TSV juzgado (consulta, id, 1|0): sustituye a la categoría")
    ap.add_argument("--categorias", type=Path, help="TSV id<TAB>categoría fina (salida de search_categories.py)")
    ap.add_argument("--solo", help="Solo las variantes cuyo nombre contiene alguno de estos textos (separados por ;)")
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
    variants["reglas + MiniLM (en Python)"] = lambda q: rules_rank(q, catalogue, semantic(embed_query(q), mini_ids, mini, 2000))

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
                v = ov._embed_batch([q], os.environ["OPENAI_API_KEY"])[0]
                qcache[q] = v / np.linalg.norm(v)
            return qcache[q]
        variants["OpenAI"] = lambda q: semantic(oq(q), oa_ids, oa)
        variants["híbrido OpenAI"] = lambda q: rrf(lexical(q, ids), semantic(oq(q), oa_ids, oa))
        variants["híbrido OpenAI + intención"] = lambda q: with_intent(variants["híbrido OpenAI"](q), catalogue)
        variants["reglas + OpenAI"] = lambda q: rules_rank(q, catalogue, semantic(oq(q), oa_ids, oa, 2000))

        def first(ranking: List[str], intent) -> List[str]:
            if not intent:
                return ranking
            return ([p for p in ranking if catalogue[p]["match_category"] == intent]
                    + [p for p in ranking if catalogue[p]["match_category"] != intent])

        # Intención votada solo por los vecinos de OpenAI (el texto recupera, no decide el tipo).
        def intent_semantic(q: str) -> List[str]:
            sem = semantic(oq(q), oa_ids, oa)
            votes = Counter(catalogue[p]["match_category"] for p in sem[:10] if catalogue[p]["match_category"])
            return first(rrf(lexical(q, ids), sem), votes.most_common(1)[0][0] if votes else None)
        variants["híbrido OpenAI + intención semántica"] = intent_semantic

        # ¿Cuántos vecinos votan, y pesa el parecido? (búsquedas genéricas: «pollo»)
        def intent_votes(n: int, weighted: bool = False):
            def run(q: str) -> List[str]:
                qv = oq(q)
                sem = semantic(qv, oa_ids, oa)
                votes: Counter = Counter()
                for p in sem[:n]:
                    c = catalogue[p]["match_category"]
                    if c:
                        votes[c] += float(oa[oa_pos[p]] @ qv) if weighted else 1
                return first(rrf(lexical(q, ids), sem), votes.most_common(1)[0][0] if votes else None)
            return run
        oa_pos = {p: i for i, p in enumerate(oa_ids)}

        # --- Búsquedas genéricas: qué se embebe y cómo se decide la categoría ---
        # Una palabra suelta en minúscula se parece por cómo se escribe («gel» → Ginebra).
        def embed_text(text: str) -> np.ndarray:
            return oq(text)

        templates = {
            "Mayúscula": lambda q: q[:1].upper() + q[1:],
            "plantilla": lambda q: f"Producto de supermercado: {q}",
        }
        llm_model = os.getenv("EVAL_LLM_MODEL")
        llm_cache: Dict[str, str] = {}

        def expand(q: str) -> str:
            """Una frase que describe el producto básico que busca quien escribe q (LLM, con caché)."""
            if q not in llm_cache:
                import requests
                body = {"model": llm_model, "temperature": 0, "max_tokens": 60, "messages": [
                    {"role": "system", "content": (
                        "Eres el buscador de una app de supermercados en España. Reescribe la búsqueda del "
                        "usuario como una frase corta que describa el producto básico que quiere comprar "
                        "(tipo de producto y, si cabe, formatos o cortes típicos). Sin marcas, sin "
                        "explicaciones, solo la frase en español.")},
                    {"role": "user", "content": q}]}
                r = requests.post("https://api.openai.com/v1/chat/completions", timeout=30,
                                  headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}, json=body)
                r.raise_for_status()
                llm_cache[q] = r.json()["choices"][0]["message"]["content"].strip()
            return llm_cache[q]
        if llm_model:
            templates["LLM"] = expand

        # Nombres de categoría embebidos («carnes, pollo»): 211 textos limpios, sin el ruido del catalogado.
        all_cats = sorted({r["match_category"] for r in catalogue.values() if r["match_category"]})
        cat_vecs = np.stack([oq("Categoría de supermercado: " + c.replace(".", ", ").replace("_", " "))
                             for c in all_cats])

        def head_first(q: str, ranking: List[str]) -> List[str]:
            """Una sola palabra: primero los nombres que EMPIEZAN por ella («Pollo entero» antes que
            «Croquetas de pollo»), sin salir del orden del resto."""
            terms = search.query_terms(q)
            if len(terms) != 1:
                return ranking
            import re as _re
            head = _re.compile("^[^a-z]*" + _re.escape(terms[0]))
            return ([p for p in ranking if head.search(plain(catalogue[p]["name"]))]
                    + [p for p in ranking if not head.search(plain(catalogue[p]["name"]))])

        def generic(transform=None, intent_by="vecinos", heads=False):
            def run(q: str) -> List[str]:
                qv = embed_text(transform(q)) if transform else oq(q)
                sem = semantic(qv, oa_ids, oa)
                if intent_by == "nombres":
                    intent = all_cats[int(np.argmax(cat_vecs @ qv))]
                else:
                    votes = Counter(catalogue[p]["match_category"] for p in sem[:10] if catalogue[p]["match_category"])
                    intent = votes.most_common(1)[0][0] if votes else None
                ranking = rrf(lexical(q, ids), sem)
                if heads:
                    ranking = head_first(q, ranking)
                    # el bloque de la intención conserva el orden «empieza por» dentro
                return first(ranking, intent)
            return run
        for label, fn in templates.items():
            variants[f"consulta {label}"] = generic(fn)
            variants[f"consulta {label} + intención por nombres"] = generic(fn, "nombres")
        variants["intención por nombres de categoría"] = generic(None, "nombres")
        variants["empieza por la palabra (1 palabra)"] = generic(None, heads=True)
        if llm_model:
            variants["consulta LLM + empieza por"] = generic(expand, heads=True)

            # El LLM no reescribe (el embedding se agarra a los adjetivos): elige la categoría.
            cat_cache: Dict[str, Optional[str]] = {}
            cat_list = "\n".join(all_cats)

            def llm_category(q: str) -> Optional[str]:
                if q not in cat_cache:
                    import requests
                    body = {"model": llm_model, "temperature": 0, "max_tokens": 20, "messages": [
                        {"role": "system", "content": search.LLM_CATEGORY_PROMPT + cat_list},
                        {"role": "user", "content": q}]}
                    r = requests.post("https://api.openai.com/v1/chat/completions", timeout=30,
                                      headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}, json=body)
                    r.raise_for_status()
                    answer = r.json()["choices"][0]["message"]["content"].strip().strip(".«»\"'")
                    cat_cache[q] = answer if answer in all_cats else None
                return cat_cache[q]

            def llm_intent(heads: bool, only_single: bool):
                def run(q: str) -> List[str]:
                    sem = semantic(oq(q), oa_ids, oa)
                    single = len(search.query_terms(q)) == 1
                    if only_single and not single:
                        votes = Counter(catalogue[p]["match_category"] for p in sem[:10] if catalogue[p]["match_category"])
                        intent = votes.most_common(1)[0][0] if votes else None
                    else:
                        intent = llm_category(q)
                        if intent is None:  # sin respuesta válida: el voto de siempre
                            votes = Counter(catalogue[p]["match_category"] for p in sem[:10] if catalogue[p]["match_category"])
                            intent = votes.most_common(1)[0][0] if votes else None
                    ranking = rrf(lexical(q, ids), sem)
                    return first(head_first(q, ranking) if heads else ranking, intent)
                return run
            variants["categoría por LLM"] = llm_intent(False, False)
            variants["categoría por LLM + empieza por"] = llm_intent(True, False)
            variants["categoría por LLM solo 1 palabra + empieza por"] = llm_intent(True, True)

            # Taxonomía fina del buscador (0011): categoría por producto según scraper/search_categories.py.
            if args.categorias:
                from matching.search_taxonomy import LEAVES
                fine: Dict[str, str] = {}
                for line in args.categorias.read_text(encoding="utf-8").splitlines():
                    parts = line.split("\t")
                    if len(parts) >= 2 and parts[1]:
                        fine[parts[0]] = parts[1]
                fine_ids = sorted(set(fine.values()))
                fine_prompt = search.LLM_CATEGORY_PROMPT + "\n".join(
                    f"{c}: {LEAVES[c]}" if LEAVES.get(c) else c for c in fine_ids)
                fine_cache: Dict[str, Optional[str]] = {}
                print(f"Categorías finas: {len(fine)} productos en {len(fine_ids)} categorías "
                      f"({sum(p in fine for p in ids)}/{len(ids)} del catálogo)")

                def llm_fine(q: str) -> Optional[str]:
                    if q not in fine_cache:
                        import requests
                        body = {"model": llm_model, "temperature": 0, "max_tokens": 20, "messages": [
                            {"role": "system", "content": fine_prompt}, {"role": "user", "content": q}]}
                        r = requests.post("https://api.openai.com/v1/chat/completions", timeout=30,
                                          headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}, json=body)
                        r.raise_for_status()
                        answer = r.json()["choices"][0]["message"]["content"].split(":")[0].strip().strip(".«»\"'")
                        fine_cache[q] = answer if answer in fine_ids else None
                        if fine_cache[q] is None:
                            print(f"  LLM sin categoría válida para «{q}»: {answer!r}")
                    return fine_cache[q]

                def fine_intent(only_single: bool):
                    def run(q: str) -> List[str]:
                        sem = semantic(oq(q), oa_ids, oa)
                        single = len(search.query_terms(q)) == 1
                        intent = llm_fine(q) if single or not only_single else None
                        if intent is None:
                            votes = Counter(fine[p] for p in sem[:10] if p in fine)
                            intent = votes.most_common(1)[0][0] if votes else None
                        ranking = head_first(q, rrf(lexical(q, ids), sem))
                        if not intent:
                            return ranking
                        return [p for p in ranking if fine.get(p) == intent] + [p for p in ranking if fine.get(p) != intent]
                    return run
                variants["categoría fina: LLM 1 palabra + empieza por"] = fine_intent(True)
                variants["categoría fina: LLM siempre + empieza por"] = fine_intent(False)
        variants["intención semántica, 25 votos"] = intent_votes(25)
        variants["intención semántica, 50 votos"] = intent_votes(50)
        variants["intención semántica, 50 votos ponderados"] = intent_votes(50, True)

        # Intención = categoría cuyo centro (media de vectores) está más cerca de la búsqueda.
        cat_of = np.array([catalogue[p]["match_category"] or "" for p in oa_ids])
        centroid_cats = [c for c, n in Counter(cat_of.tolist()).items() if c and n >= 5]
        centroids = np.stack([oa[cat_of == c].mean(axis=0) for c in centroid_cats])
        centroids /= np.linalg.norm(centroids, axis=1, keepdims=True)

        def intent_centroid(q: str) -> List[str]:
            return first(rrf(lexical(q, ids), semantic(oq(q), oa_ids, oa)), centroid_cats[int(np.argmax(centroids @ oq(q)))])
        variants["híbrido OpenAI + intención centroide"] = intent_centroid

    if args.solo:
        keep = [t.strip() for t in args.solo.split(";") if t.strip()]
        chosen = {n: f for n, f in variants.items() if any(t in n for t in keep)}
    else:
        chosen = variants
    judgement = load_judgement(args.juicio) if args.juicio else None
    if args.volcar:
        seen = set()
        with args.volcar.open("w", encoding="utf-8") as out:
            out.write("# consulta\tid\tbueno(1/0, por rellenar)\tnombre\tmarca\tcadena\tcategoria_cadena\n")
            for query, _ in queries:
                for fn in chosen.values():
                    for p in [p for p in fn(query) if p in ids][:10]:
                        if (query, p) in seen:
                            continue
                        seen.add((query, p))
                        r = catalogue[p]
                        out.write(f"{query}\t{p}\t\t{r['name']}\t{r['brand'] or ''}\t{r['supermarket']}\t{r['category'] or ''}\n")
        print(f"Volcados {len(seen)} pares en {args.volcar}")
        return

    results = {}
    missing = 0
    for name, fn in chosen.items():
        p5, hit1, fails = [], [], []
        for query, cats in queries:
            top = [p for p in fn(query) if p in ids][:K]
            if judgement is not None:
                missing += sum((query, p) not in judgement for p in top)
                good = [judgement.get((query, p), False) for p in top]
            else:
                good = [catalogue[p]["match_category"] in cats for p in top]
            p5.append(sum(good) / K)
            hit1.append(bool(good[:1] and good[0]))
            if sum(good) < 3:
                fails.append((query, [(catalogue[p]["name"], catalogue[p]["supermarket"]) for p in top]))
        results[name] = (np.mean(p5), np.mean(hit1), fails)
        print(f"{name:30s} P@5 {np.mean(p5):.2f}   acierto@1 {np.mean(hit1):.2f}   "
              f"consultas con <3/5 buenas: {len(fails)}/{len(queries)}")
    if judgement is not None and missing:
        print(f"Aviso: {missing} resultados sin juzgar contados como malos")
    if args.openai and os.getenv("EVAL_LLM_MODEL"):
        print("\nExpansiones y categorías del LLM:")
        for query, _ in queries:
            print(f"  {query} → {llm_cache.get(query, '?')} · {cat_cache.get(query, '?')}")
    if args.intencion:
        for query, _ in queries:
            sem = semantic(oq(query), oa_ids, oa)[:50]
            top = Counter(catalogue[p]["match_category"] for p in sem[:10])
            top50 = Counter(catalogue[p]["match_category"] for p in sem)
            print(f"  {query}: top10 {top.most_common(3)} · top50 {top50.most_common(3)} · "
                  + " | ".join(catalogue[p]["name"] for p in sem[:5]))
    if args.detalle:
        for name, (_, _, fails) in results.items():
            print(f"\n== {name}: fallos ==")
            for query, top in fails:
                print(f"  {query}: " + " | ".join(f"{n} ({s})" for n, s in top))


if __name__ == "__main__":
    main()
