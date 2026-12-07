#!/usr/bin/env python3
"""CLI del emparejado de productos entre cadenas (F7).

Uso (desde la raíz del repo):
    python scraper/match.py categorias [--salida DIR]     # cobertura del mapeo por reglas (solo lectura)
    python scraper/match.py emparejar [--salida DIR]      # calcula grupos sin escribir (solo lectura)
    python scraper/match.py emparejar --escribir          # además guarda categorías y grupos
    python scraper/match.py feedback                      # efecto del feedback de usuarios (F8)

Por defecto no escribe nada en la BD: sirve para medir en la VPS antes de
activar el job diario.
"""

from __future__ import annotations

import argparse
import csv
import logging
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from matching.attributes import extract  # noqa: E402
from matching.brands import BrandIndex, brand_family, chain_group  # noqa: E402
from matching.categories import map_category  # noqa: E402
from matching import matcher  # noqa: E402
from matching.matcher import VARIANT_WORDS, EQUIVALENTE, IDENTICO, Item, build_groups, family, judge  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("match")

# Vecinos por producto y cadena destino, y coseno mínimo para ser candidato.
TOP_K = 5
MAX_NAME_BLOCK = 60  # bloques mayores son nombres genéricos ("leche"): ya los cubre el top-K
MIN_CANDIDATE_COSINE = 0.70


def _connect(read_only: bool):
    from embeddings.store import connect
    conn = connect()
    if read_only:
        conn.execute("SET default_transaction_read_only = on")
    return conn


def _write_tsv(path: Path, header: List[str], rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(header)
        writer.writerows(rows)


# --- categorias ---------------------------------------------------------------

def cmd_categorias(args) -> None:
    with _connect(read_only=True) as conn:
        cats = conn.execute(
            "SELECT supermarket, category, count(*) FROM products GROUP BY 1, 2 ORDER BY 1, 2").fetchall()
        ean_rows = conn.execute(
            """SELECT ltrim(source_metadata->>'ean', '0') AS ean, supermarket, category
                 FROM products
                WHERE coalesce(source_metadata->>'ean', '') <> ''
                  AND length(ltrim(source_metadata->>'ean', '0')) >= 8""").fetchall()

    mapped = {(m, c): map_category(c or "") for m, c, _ in cats}
    by_chain: Dict[str, Counter] = defaultdict(Counter)
    for market, category, n in cats:
        leaf = mapped[(market, category)]
        kind = "sin" if not leaf else ("familia" if "." not in leaf else "hoja")
        by_chain[market][kind] += n
    print("Cobertura por cadena (productos): hoja / solo familia / sin categoría")
    for market, counts in sorted(by_chain.items()):
        total = sum(counts.values())
        print(f"  {market:10} {total:6}  " + "  ".join(
            f"{k} {counts[k] / total:6.1%}" for k in ("hoja", "familia", "sin")))

    # Coherencia: el mismo EAN en dos cadenas debería caer en la misma familia/hoja.
    by_ean: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for ean, market, category in ean_rows:
        by_ean[ean].append((market, category))
    pairs = family_ok = leaf_ok = 0
    disagreements: Counter = Counter()
    for items in by_ean.values():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                (ma, ca), (mb, cb) = items[i], items[j]
                if ma == mb:
                    continue
                la, lb = mapped.get((ma, ca)), mapped.get((mb, cb))
                if not la or not lb:
                    continue
                pairs += 1
                if family(la) == family(lb):
                    family_ok += 1
                    leaf_ok += la == lb or "." not in la or "." not in lb
                else:
                    disagreements[(f"{ma}: {ca} → {la}", f"{mb}: {cb} → {lb}")] += 1
    if pairs:
        print(f"\nMismo EAN en cadenas distintas: {pairs} pares con categoría en ambos lados")
        print(f"  misma familia {family_ok / pairs:.1%} · misma hoja (o solo familia) {leaf_ok / pairs:.1%}")
        print("  Discrepancias de familia más frecuentes:")
        for (a, b), n in disagreements.most_common(25):
            print(f"    {n:4}  {a}  ≠  {b}")

    unmapped = [(m, c, n) for m, c, n in cats if not mapped[(m, c)] and n >= args.min_productos]
    print(f"\nCategorías sin mapear con ≥{args.min_productos} productos: {len(unmapped)}")
    for market, category, n in sorted(unmapped, key=lambda r: -r[2])[:60]:
        print(f"  {n:5}  {market:10} {category}")
    if args.salida:
        _write_tsv(Path(args.salida) / "categorias_mapeo.tsv", ["cadena", "categoria", "n", "hoja"],
                   [(m, c, n, mapped[(m, c)] or "") for m, c, n in cats])


# --- emparejar ----------------------------------------------------------------

def _load_items(conn) -> Tuple[Dict[str, Item], Dict[str, dict]]:
    rows = conn.execute(
        """SELECT id, supermarket, name, brand, category, price, price_per_unit, unit,
                  source_metadata, embedding
             FROM products WHERE embedding IS NOT NULL""").fetchall()
    brands = BrandIndex.build((r[1], r[3]) for r in rows if r[3])
    items: Dict[str, Item] = {}
    info: Dict[str, dict] = {}
    for pid, market, name, brand, category, price, ppu, unit, meta, emb in rows:
        leaf = map_category(category or "")
        resolved = brands.resolve(market, brand, name)
        vec = np.asarray(emb.to_numpy() if hasattr(emb, "to_numpy") else emb, dtype=np.float32)
        vec /= np.linalg.norm(vec) or 1.0
        items[pid] = Item(
            pid, market, name, leaf, resolved, brands.is_own_label(resolved, market),
            extract(name, float(price) if price is not None else None,
                    float(ppu) if ppu is not None else None, unit, meta or {}, resolved),
            vec)
        info[pid] = {"price": price, "ppu": ppu, "unit": unit, "category": category}
    return items, info


def _alt_edges(items: Dict[str, Item], alt: Dict[str, np.ndarray], k: int = 5) -> List[Tuple[str, str, float]]:
    """Top-K vecinos con otros vectores (OpenAI) entre cada par de cadenas, sin
    filtrar por familia ni umbral. El coseno de la arista es el de los vectores
    con que se juzga (items[].embedding), para no cambiar los umbrales."""
    edges: List[Tuple[str, str, float]] = []
    by_chain: Dict[str, List[str]] = defaultdict(list)
    for pid in items:
        if pid in alt:
            by_chain[items[pid].chain].append(pid)
    names = sorted(by_chain)
    mats = {c: np.stack([alt[i] for i in by_chain[c]]) for c in names}
    for x, ca in enumerate(names):
        for cb in names[x + 1:]:
            for left, right, ids_l, ids_r in ((ca, cb, by_chain[ca], by_chain[cb]), (cb, ca, by_chain[cb], by_chain[ca])):
                kk = min(k, len(ids_r))
                for start in range(0, len(ids_l), 2000):
                    sims = mats[left][start:start + 2000] @ mats[right].T
                    top = np.argpartition(-sims, kk - 1, axis=1)[:, :kk]
                    for i, row in enumerate(top):
                        a = items[ids_l[start + i]]
                        for j in row:
                            b = items[ids_r[j]]
                            edges.append((a.id, b.id, float(np.dot(a.embedding, b.embedding))))
    return edges


def _openai_vectors(items: Dict[str, Item], info: Dict[str, dict], cache: str) -> Dict[str, np.ndarray]:
    from matching.openai_vectors import load_vectors, product_text
    texts = {pid: product_text(it.name, it.brand or "", info[pid].get("category") or "") for pid, it in items.items()}
    return load_vectors(texts, Path(cache))


def _candidate_edges(items: Dict[str, Item]) -> List[Tuple[str, str, float]]:
    """Top-K vecinos por coseno en cada otra cadena, dentro de la misma familia, más los pares por EAN."""
    edges: List[Tuple[str, str, float]] = []
    by_family: Dict[str, Dict[str, List[str]]] = defaultdict(lambda: defaultdict(list))
    for it in items.values():
        if it.master_category:
            by_family[family(it.master_category)][it.chain].append(it.id)
    for fam, chains in by_family.items():
        names = sorted(chains)
        mats = {c: np.stack([items[i].embedding for i in chains[c]]) for c in names}
        for x, ca in enumerate(names):
            for cb in names[x + 1:]:
                sims = mats[ca] @ mats[cb].T
                k = min(TOP_K, sims.shape[1])
                top = np.argpartition(-sims, k - 1, axis=1)[:, :k]
                for i, row in enumerate(top):
                    for j in row:
                        if sims[i, j] >= MIN_CANDIDATE_COSINE:
                            edges.append((chains[ca][i], chains[cb][j], float(sims[i, j])))
                k = min(TOP_K, sims.shape[0])
                top = np.argpartition(-sims.T, k - 1, axis=1)[:, :k]
                for j, col in enumerate(top):
                    for i in col:
                        if sims[i, j] >= MIN_CANDIDATE_COSINE:
                            edges.append((chains[ca][i], chains[cb][j], float(sims[i, j])))
    # Misma marca (o fabricante) y mismo nombre, o marcas blancas con el mismo nombre: se comparan
    # siempre, aunque el embedding los separe (Danacol, caldos Gallina Blanca:
    # coseno 0,5-0,6 entre cadenas que redactan distinto).
    by_name: Dict[tuple, List[str]] = defaultdict(list)
    for it in items.values():
        if it.brand and not it.own_label:
            maker, words = brand_family(it.brand)
            tokens = it.attrs.tokens - words - VARIANT_WORDS
            if tokens:
                # Sin familia: las cadenas clasifican distinto el mismo artículo.
                by_name[(maker, tokens)].append(it.id)
        elif it.master_category:
            # Marca blanca o sin marca: mismo nombre dentro de la familia.
            tokens = it.attrs.tokens - set((it.brand or "").split()) - VARIANT_WORDS
            if tokens:
                by_name[("", family(it.master_category), tokens)].append(it.id)
    for ids in by_name.values():
        if 1 < len(ids) <= MAX_NAME_BLOCK and len({items[i].market for i in ids}) > 1:
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    a, b = items[ids[i]], items[ids[j]]
                    if a.market != b.market:
                        edges.append((a.id, b.id, float(np.dot(a.embedding, b.embedding))))
    by_ean: Dict[str, List[str]] = defaultdict(list)
    for it in items.values():
        if it.attrs.ean and len(it.attrs.ean.lstrip("0")) >= 8:
            by_ean[it.attrs.ean.lstrip("0")].append(it.id)
    for ids in by_ean.values():
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                # Coseno real: el veto por nombre de _ean_clash lo necesita.
                ea, eb = items[ids[i]].embedding, items[ids[j]].embedding
                c = float(np.dot(ea, eb)) if ea is not None and eb is not None else 1.0
                edges.append((ids[i], ids[j], c))
    return edges


def cmd_emparejar(args) -> None:
    started = time.monotonic()
    with _connect(read_only=not args.escribir) as conn:
        items, info = _load_items(conn)
        log.info("%d productos con embedding", len(items))
        if args.openai:
            alt = _openai_vectors(items, info, args.cache_openai)
            for pid, it in items.items():
                if args.openai == "todo":
                    # Se juzga solo con los vectores de OpenAI (umbrales por CLI).
                    it.embedding = alt[pid]
                else:
                    # Segunda señal para el juez (umbrales MIN_ALT_* del matcher).
                    it.alt = alt.get(pid)
        if args.umbral_identico is not None:
            matcher.MIN_COSINE_IDENTICO = args.umbral_identico
        if args.umbral_equivalente is not None:
            matcher.MIN_COSINE_EQUIVALENTE = args.umbral_equivalente
        edges = _candidate_edges(items)
        if args.openai:
            extra = _alt_edges(items, alt)
            log.info("%d aristas candidatas por OpenAI", len(extra))
            edges += extra
        log.info("%d aristas candidatas", len(edges))
        verdicts = Counter(judge(items[a], items[b], c).reason for a, b, c in edges)
        from matching.store import load_confirmed, load_vetoes
        vetoes = load_vetoes(conn)
        confirmed = load_confirmed(conn)
        log.info("feedback de usuarios: %d vetos, %d pares idénticos, %d equivalentes",
                 len(vetoes), len(confirmed[IDENTICO]), len(confirmed[EQUIVALENTE]))
        groups = {tier: build_groups(items, edges, tier, vetoes, confirmed[tier])
                  for tier in (IDENTICO, EQUIVALENTE)}
        if args.escribir:
            from matching.store import save_groups
            save_groups(conn, items, groups)
            conn.commit()
    log.info("hecho en %.0f s", time.monotonic() - started)

    print("Veredictos de las aristas candidatas:")
    for reason, n in verdicts.most_common():
        print(f"  {n:8}  {reason}")
    chains = sorted({it.market for it in items.values()})
    for tier, tier_groups in groups.items():
        sizes = Counter(len({items[m].market for m in g.members}) for g in tier_groups)
        covered = Counter(items[m].market for g in tier_groups for m in g.members)
        print(f"\n{tier}: {len(tier_groups)} grupos · cadenas por grupo " +
              " ".join(f"{k}:{sizes[k]}" for k in sorted(sizes)))
        totals = Counter(it.market for it in items.values())
        print("  productos en algún grupo: " + " · ".join(
            f"{c} {covered[c] / totals[c]:.0%}" for c in chains))

    if args.salida:
        out = Path(args.salida)
        rng = random.Random(7)
        identico_of = {m: n for n, g in enumerate(groups[IDENTICO]) for m in g.members}
        for tier, tier_groups in groups.items():
            if tier == EQUIVALENTE:
                # Solo los que añaden algo: no todos sus miembros en el mismo grupo idéntico.
                tier_groups = [g for g in tier_groups
                               if len({identico_of.get(m, m) for m in g.members}) > 1]
            sample = rng.sample(tier_groups, min(args.muestra, len(tier_groups)))
            rows = []
            for n, g in enumerate(sample):
                first = items[g.members[0]]
                for m in g.members:
                    it = items[m]
                    reason = "" if it is first else judge(
                        first, it, float(np.dot(first.embedding, it.embedding))).reason
                    rows.append((n, it.market, it.name, it.brand or "", it.master_category or "",
                                 info[m]["price"], info[m]["ppu"], info[m]["unit"], reason, m))
            _write_tsv(out / f"muestra_{tier}.tsv",
                       ["grupo", "cadena", "nombre", "marca", "categoria", "precio", "ppu", "unidad", "motivo", "id"],
                       rows)
        if args.volcar_motivo:
            dump = [(a, b, c, judge(items[a], items[b], c).reason) for a, b, c in edges]
            dump = [d for d in dump if d[3].startswith(args.volcar_motivo)]
            rng.shuffle(dump)
            _write_tsv(out / "aristas_motivo.tsv",
                       ["motivo", "coseno", "cadena_a", "nombre_a", "marca_a", "formato_a",
                        "cadena_b", "nombre_b", "marca_b", "formato_b"],
                       [(r, round(c, 3), items[a].market, items[a].name, items[a].brand or "", items[a].attrs.format,
                         items[b].market, items[b].name, items[b].brand or "", items[b].attrs.format)
                        for a, b, c, r in dump[:300]])
        log.info("muestras en %s", out)


# --- feedback -----------------------------------------------------------------
# Criterio acordado con David (2026-12-07): si en 4 semanas hay menos de 20 pares
# nuevos, el feedback no es una palanca de recall.
MIN_NEW_PAIRS_4W = 20


def cmd_feedback(args) -> None:
    from matching.store import feedback_report
    with _connect(read_only=True) as conn:
        report = feedback_report(conn)
    print("Feedback de usuarios por semana (lunes):")
    print(f"  {'semana':10}  {'nuevos':>6}  {'confirm.':>8}  {'errores':>7}  {'vetos s/e':>9}  {'usuarios':>8}")
    for w in report["semanas"]:
        print(f"  {w['semana']:10}  {w['nuevos']:6}  {w['confirmados']:8}  {w['errores']:7}  "
              f"{w['vetos_sin_efecto']:9}  {w['usuarios']:8}")
    last4 = sum(w["nuevos"] for w in report["semanas"][-4:])
    print(f"\nPares nuevos en las últimas 4 semanas: {last4} (criterio: ≥ {MIN_NEW_PAIRS_4W})")
    lists = report["listas"]
    if lists["productos"]:
        print(f"Productos en listas: {lists['productos']} · con idéntico en otra cadena "
              f"{lists['con_identico'] / lists['productos']:.0%} · con alguna pareja "
              f"{lists['con_pareja'] / lists['productos']:.0%}")
    print("\nnuevos = 'es lo mismo' que el job no tenía (recall); errores = 'no es equivalente' "
          "sobre pares que sí tenía (precisión).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Emparejado de productos entre cadenas (F7)")
    sub = parser.add_subparsers(dest="command", required=True)
    p_cat = sub.add_parser("categorias", help="Cobertura y coherencia del mapeo de categorías")
    p_cat.add_argument("--salida", help="Directorio para el TSV del mapeo")
    p_cat.add_argument("--min-productos", type=int, default=5)
    p_cat.set_defaults(func=cmd_categorias)
    p_match = sub.add_parser("emparejar", help="Calcula grupos idéntico/equivalente")
    p_match.add_argument("--escribir", action="store_true", help="Guarda categorías y grupos en la BD")
    p_match.add_argument("--salida", help="Directorio para muestras de grupos (TSV)")
    p_match.add_argument("--muestra", type=int, default=150, help="Grupos por nivel en la muestra")
    p_match.add_argument("--openai", choices=["candidatos", "todo"],
                         help="Prueba: vecinos de OpenAI como candidatos extra (candidatos) o también para juzgar (todo)")
    p_match.add_argument("--cache-openai", default=".cache/openai_vectors.npz", help="Caché de vectores de OpenAI")
    p_match.add_argument("--umbral-identico", type=float, help="Coseno mínimo para idéntico (por defecto el del código)")
    p_match.add_argument("--umbral-equivalente", type=float, help="Coseno mínimo para equivalente")
    p_match.add_argument("--volcar-motivo", help="Vuelca 300 aristas cuyo veredicto empiece así (con --salida)")
    p_match.set_defaults(func=cmd_emparejar)
    p_fb = sub.add_parser("feedback", help="Efecto del feedback de usuarios en el emparejado (F8)")
    p_fb.set_defaults(func=cmd_feedback)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
