-- 0011 — Tipo de producto para el buscador, por producto. Idempotente.
--
-- match_category (F7) sale de reglas sobre la ruta de categorías de cada cadena:
-- todo lo de una ruta hereda la misma hoja (uvas y yuca en «tropicales», fresas
-- con frambuesas, fregonas con fregasuelos). search_category la elige un LLM por
-- el nombre de cada producto (scraper/search_categories.py, taxonomía en
-- scraper/matching/search_taxonomy.py). Solo la usa el buscador; F7 y la cesta
-- siguen con match_category. El digest dice con qué texto y taxonomía se calculó.
ALTER TABLE products ADD COLUMN IF NOT EXISTS search_category TEXT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS search_category_digest TEXT;
