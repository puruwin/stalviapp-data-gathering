#!/usr/bin/env python3
"""Tipo de producto para el buscador (0011): un LLM clasifica cada producto por su nombre.

Clasifica en ``matching/search_taxonomy.py`` los productos nuevos o cuyo texto
(o la taxonomía) ha cambiado, por lotes, con ``gpt-4o-mini``. La caché en disco
(digest → categoría) evita pagar dos veces lo mismo: una pasada en seco deja
hecho el trabajo de la que escribe.

    python scraper/search_categories.py --salida /tmp/cats.tsv     # en seco: no toca la BD
    python scraper/search_categories.py --escribir                 # guarda products.search_category

Coste de la primera pasada (~40.000 productos): menos de 1 USD. El diario: céntimos.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

import requests

from embeddings.store import connect
from matching.search_taxonomy import LEAVES, VERSION, prompt_list

log = logging.getLogger("search_categories")
REPO = Path(__file__).resolve().parents[1]
MODEL = os.getenv("SEARCH_CATEGORY_MODEL", "gpt-4o-mini")
URL = "https://api.openai.com/v1/chat/completions"
BATCH = 40
WORKERS = 6
# gpt-4o-mini, USD por millón de tokens (entrada, salida); solo para el informe.
PRICE = (0.15, 0.60)
usage = {"in": 0, "out": 0}

PROMPT = (
    "Clasificas productos de supermercados españoles para un buscador. Para cada "
    "producto (nombre | marca | categoría de la tienda) elige el identificador de la "
    "lista que dice QUÉ ES el producto, por su nombre: «Ajo molido» es una especia, no "
    "ajo fresco; «Pizza de pollo» es pizza, no pollo; una fregona es un utensilio, no "
    "fregasuelos. La categoría de la tienda solo orienta: a veces mezcla cosas. Si "
    "encajan varias, elige la más específica (fresas → frutas.fresas, no frutos rojos). "
    "Responde solo un JSON {\"1\": \"id\", \"2\": \"id\", ...} con todos los números.\n\n"
    "Categorías:\n")


def product_text(name: str, brand: str, category: str) -> str:
    return " | ".join(p for p in (name, brand, category) if p)


def digest(text: str) -> str:
    return hashlib.sha1(f"{MODEL}:{VERSION}:{text}".encode()).hexdigest()


def _ask(texts: List[str], key: str) -> List[Optional[str]]:
    """Categoría de cada texto (None si el modelo responde algo fuera de la lista)."""
    numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(texts, 1))
    body = {"model": MODEL, "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": PROMPT + prompt_list()},
                         {"role": "user", "content": numbered}]}
    for attempt in range(5):
        try:
            resp = requests.post(URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=120)
        except requests.RequestException:
            resp = None
        if resp is not None and resp.status_code == 200:
            data = resp.json()
            usage["in"] += data.get("usage", {}).get("prompt_tokens", 0)
            usage["out"] += data.get("usage", {}).get("completion_tokens", 0)
            try:
                answer = json.loads(data["choices"][0]["message"]["content"])
            except (ValueError, KeyError):
                answer = {}
            return [answer.get(str(i)) if answer.get(str(i)) in LEAVES else None
                    for i in range(1, len(texts) + 1)]
        if resp is not None and resp.status_code not in (429, 500, 502, 503):
            # No se imprime la clave: solo el estado y el mensaje de la API.
            raise RuntimeError(f"OpenAI chat {resp.status_code}: {resp.text[:300]}")
        time.sleep(2 ** attempt * 3)
    raise RuntimeError("OpenAI chat: sin respuesta")


def classify(texts: Dict[str, str], cache: Path) -> Dict[str, Optional[str]]:
    """id → categoría; usa y amplía la caché (digest → categoría)."""
    stored: Dict[str, str] = json.loads(cache.read_text()) if cache.exists() else {}
    digests = {pid: digest(t) for pid, t in texts.items()}
    missing = sorted({d: texts[pid] for pid, d in digests.items() if d not in stored}.items())
    if missing:
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("Falta OPENAI_API_KEY en el entorno")
        log.info("%d textos que clasificar (%d en caché)", len(missing), len(stored))
        chunks = [missing[i:i + BATCH] for i in range(0, len(missing), BATCH)]

        def run(chunk):
            return chunk, _ask([t for _, t in chunk], key)
        retry = []
        try:
            with ThreadPoolExecutor(WORKERS) as pool:
                for n, (chunk, cats) in enumerate(pool.map(run, chunks), 1):
                    for (d, t), c in zip(chunk, cats):
                        if c:
                            stored[d] = c
                        else:
                            retry.append((d, t))
                    if n % 50 == 0:
                        log.info("%d/%d lotes", n, len(chunks))
            # Lo que vino fuera de la lista se pregunta otra vez en lotes pequeños, en paralelo.
            small = [retry[i:i + 5] for i in range(0, len(retry), 5)]
            with ThreadPoolExecutor(WORKERS) as pool:
                for chunk, cats in pool.map(run, small):
                    for (d, _), c in zip(chunk, cats):
                        if c:
                            stored[d] = c
        finally:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(stored, ensure_ascii=False))
        log.info("OpenAI: %d tokens de entrada, %d de salida, unos %.3f USD",
                 usage["in"], usage["out"], usage["in"] / 1e6 * PRICE[0] + usage["out"] / 1e6 * PRICE[1])
    return {pid: stored.get(d) for pid, d in digests.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache", default=str(REPO / ".cache" / "search_categories.json"))
    ap.add_argument("--escribir", action="store_true", help="Guarda products.search_category (si no, en seco)")
    ap.add_argument("--salida", type=Path, help="TSV id, categoría, texto (en seco o no)")
    ap.add_argument("--todos", action="store_true", help="Todos los productos, no solo los pendientes")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    with connect() as conn:
        everything = args.todos or not args.escribir  # en seco no hay columna que comparar
        if everything:
            rows = conn.execute("SELECT id, name, brand, category, NULL FROM products").fetchall()
        else:
            rows = conn.execute("SELECT id, name, brand, category, search_category_digest FROM products").fetchall()
        texts = {}
        for pid, name, brand, category, old in rows:
            text = product_text(name, brand or "", category or "")
            if everything or old != digest(text):
                texts[pid] = text
        cats = classify(texts, Path(args.cache)) if texts else {}
        if args.salida:
            with args.salida.open("w", encoding="utf-8") as out:
                for pid, text in texts.items():
                    out.write(f"{pid}\t{cats.get(pid) or ''}\t{text}\n")
        if args.escribir and cats:
            with conn.cursor() as cur:
                cur.executemany(
                    "UPDATE products SET search_category = %s, search_category_digest = %s WHERE id = %s",
                    [(c, digest(texts[pid]) if c else None, pid) for pid, c in cats.items()])
            conn.commit()
    done = sum(1 for c in cats.values() if c)
    print(f"categorías de búsqueda: {len(texts)} pendientes, {done} clasificados, "
          f"{len(texts) - done} sin categoría{'' if args.escribir else ' (en seco)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
