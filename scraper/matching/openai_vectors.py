"""Embeddings de OpenAI para el emparejado (F7), en prueba.

El modelo local (MiniLM) deja lejos nombres casi iguales de cadenas que
redactan distinto ("Ganchitos sabor queso" / "Ganchito Maíz Sabor Queso":
coseno 0,54). Aquí se calculan vectores de ``text-embedding-3-small`` para
comparar. No se guardan en la BD: van a una caché en disco (``.npz``) para no
pagar dos veces el mismo texto. Requiere ``OPENAI_API_KEY`` en el entorno.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from pathlib import Path
from typing import Dict, List

import numpy as np
import requests

log = logging.getLogger(__name__)

MODEL = "text-embedding-3-small"
DIMENSIONS = 512          # la API recorta el vector; basta para vecinos y ahorra memoria
BATCH = 512
URL = "https://api.openai.com/v1/embeddings"
PRICE_PER_MILLION_USD = 0.02  # text-embedding-3-small (precio público, dic. 2026)
usage = {"tokens": 0}


def product_text(name: str, brand: str, category: str) -> str:
    """Texto que se embebe: nombre, marca y ruta de categoría de la cadena."""
    return " | ".join(p for p in (name, brand, category) if p)


def _digest(text: str) -> str:
    return hashlib.sha1(f"{MODEL}:{DIMENSIONS}:{text}".encode()).hexdigest()


def _embed_batch(texts: List[str], key: str) -> np.ndarray:
    for attempt in range(5):
        resp = requests.post(URL, headers={"Authorization": f"Bearer {key}"},
                             json={"model": MODEL, "input": texts, "dimensions": DIMENSIONS}, timeout=120)
        if resp.status_code == 200:
            body = resp.json()
            usage["tokens"] += body.get("usage", {}).get("total_tokens", 0)
            data = sorted(body["data"], key=lambda d: d["index"])
            return np.asarray([d["embedding"] for d in data], dtype=np.float32)
        if resp.status_code in (429, 500, 502, 503) and attempt < 4:
            time.sleep(2 ** attempt * 5)
            continue
        # No se imprime la clave: solo el estado y el mensaje de la API.
        raise RuntimeError(f"OpenAI embeddings {resp.status_code}: {resp.text[:300]}")
    raise RuntimeError("OpenAI embeddings: sin respuesta")


def load_vectors(texts: Dict[str, str], cache: Path) -> Dict[str, np.ndarray]:
    """Vector normalizado por id de producto; usa y amplía la caché."""
    key = os.environ.get("OPENAI_API_KEY")
    stored: Dict[str, np.ndarray] = {}
    if cache.exists():
        with np.load(cache) as data:
            stored = dict(zip(data["digests"].tolist(), data["vectors"]))
    digests = {pid: _digest(t) for pid, t in texts.items()}
    missing = sorted({d: pid for pid, d in digests.items() if d not in stored}.items())
    if missing:
        if not key:
            raise RuntimeError("Falta OPENAI_API_KEY en el entorno")
        log.info("OpenAI: %d textos nuevos que embeber (%d en caché)", len(missing), len(stored))
        for start in range(0, len(missing), BATCH):
            chunk = missing[start:start + BATCH]
            vectors = _embed_batch([texts[pid] for _, pid in chunk], key)
            for (d, _), v in zip(chunk, vectors):
                stored[d] = v
        log.info("OpenAI: %d tokens, unos %.4f USD", usage["tokens"],
                 usage["tokens"] / 1e6 * PRICE_PER_MILLION_USD)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez(cache, digests=np.asarray(list(stored)), vectors=np.stack(list(stored.values())))
    out = {}
    for pid, d in digests.items():
        v = stored[d].astype(np.float32)
        out[pid] = v / (np.linalg.norm(v) or 1.0)
    return out
