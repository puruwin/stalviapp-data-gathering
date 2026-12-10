-- 0010 — Búsqueda híbrida (texto + vectores de OpenAI). Idempotente.
--
-- MiniLM (embedding, 384) no distingue el tipo de producto en búsquedas cortas:
-- en el banco api/eval, P@5 0,35 frente a 0,92 de text-embedding-3-small.
-- El vector de búsqueda es de OpenAI (512 dimensiones, el mismo que usa F7 para
-- emparejar) sobre «nombre | marca | categoría de la cadena»; el digest dice
-- con qué texto se calculó, para recalcular solo lo que cambia.
ALTER TABLE products ADD COLUMN IF NOT EXISTS search_embedding vector(512);
ALTER TABLE products ADD COLUMN IF NOT EXISTS search_embedding_digest TEXT;

CREATE INDEX IF NOT EXISTS idx_products_search_embedding_hnsw
    ON products USING hnsw (search_embedding vector_cosine_ops);

-- Texto con stemming en español («huevos» = «huevo»), la otra mitad del híbrido.
CREATE INDEX IF NOT EXISTS idx_products_name_fts
    ON products USING gin (to_tsvector('spanish', name));
