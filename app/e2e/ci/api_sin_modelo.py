"""Arranca el API para las e2e sin descargar el modelo de embeddings.

`embed_query` devuelve un vector fijo: el catálogo de `seed.sql` no tiene
embeddings y se encuentra por texto. Uso, desde la raíz del repo:

    python app/e2e/ci/api_sin_modelo.py
"""
import os
import sys

import numpy as np
import uvicorn

root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path[:0] = [root, os.path.join(root, 'scraper')]

import embeddings.model as model  # noqa: E402

model.embed_query = lambda text: np.full(384, 1 / np.sqrt(384), dtype=np.float32)

if __name__ == '__main__':
    uvicorn.run('api.main:app', host='127.0.0.1', port=8000)
