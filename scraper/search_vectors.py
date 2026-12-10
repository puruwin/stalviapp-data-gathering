#!/usr/bin/env python3
"""Vectores de búsqueda de OpenAI (0010) para los productos nuevos o con texto cambiado.

Usa la misma caché en disco que el emparejado F7 (``.cache/openai_vectors.npz``):
lo que ya está embebido no se vuelve a pagar. Lo lanza el scrape diario tras los
embeddings de MiniLM; también a mano para la primera carga:

    python scraper/search_vectors.py [--cache .cache/openai_vectors.npz] [--todos]
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

from embeddings.store import connect
from matching.openai_vectors import _digest, load_vectors, product_text, usage, PRICE_PER_MILLION_USD

log = logging.getLogger("search_vectors")
REPO = Path(__file__).resolve().parents[1]


def pending(conn, everything: bool = False) -> dict:
    """id → texto de los productos cuyo vector falta o se calculó con otro texto."""
    rows = conn.execute("SELECT id, name, brand, category, search_embedding_digest FROM products").fetchall()
    out = {}
    for pid, name, brand, category, digest in rows:
        text = product_text(name, brand or "", category or "")
        if everything or digest != _digest(text):
            out[pid] = text
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache", default=str(REPO / ".cache" / "openai_vectors.npz"))
    ap.add_argument("--todos", action="store_true", help="Reescribe todos los vectores")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    with connect() as conn:
        texts = pending(conn, args.todos)
        if not texts:
            print("vectores de búsqueda: 0 por actualizar")
            return 0
        vectors = load_vectors(texts, Path(args.cache))
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE products SET search_embedding = %s, search_embedding_digest = %s WHERE id = %s",
                [(vectors[pid], _digest(text), pid) for pid, text in texts.items()])
        conn.commit()
    print(f"vectores de búsqueda: {len(texts)} actualizados, {usage['tokens']} tokens nuevos "
          f"(~{usage['tokens'] / 1e6 * PRICE_PER_MILLION_USD:.4f} USD)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
