import numpy as np

from matching import openai_vectors


def test_cache_sin_llamar_a_la_api(tmp_path, monkeypatch):
    texts = {"p1": "Leche entera | Asturiana", "p2": "Leche desnatada"}
    calls = []

    def fake(batch, key):
        calls.append(len(batch))
        return np.ones((len(batch), 4), dtype=np.float32)

    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setattr(openai_vectors, "_embed_batch", fake)
    cache = tmp_path / "v.npz"
    first = openai_vectors.load_vectors(texts, cache)
    second = openai_vectors.load_vectors(texts, cache)
    assert calls == [2]
    assert np.allclose(np.linalg.norm(first["p1"]), 1.0)
    assert np.allclose(first["p2"], second["p2"])
