-- 0007 — Emparejado de productos entre cadenas (F7). Idempotente.

-- Categoría de la taxonomía maestra según las reglas de F7
-- (scraper/matching/categories.py). Va aparte de master_category_id, que
-- sigue escribiendo el mapeador de F2 en cada scrape.
ALTER TABLE products ADD COLUMN IF NOT EXISTS match_category TEXT;

-- Grupos de productos de distintas cadenas.
--   identico    -> el mismo artículo (EAN, o marca + formato + variante)
--   equivalente -> sustituto comparable por €/kg-l-ud (marca blanca, otro formato)
-- Se recalculan enteros en cada ejecución del job: las listas guardan
-- product_id, nunca group_id.
CREATE TABLE IF NOT EXISTS product_groups (
    id                  BIGSERIAL PRIMARY KEY,
    tier                TEXT NOT NULL CHECK (tier IN ('identico', 'equivalente')),
    master_category_id  TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS product_group_members (
    group_id    BIGINT NOT NULL REFERENCES product_groups(id) ON DELETE CASCADE,
    product_id  TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    tier        TEXT NOT NULL CHECK (tier IN ('identico', 'equivalente')),
    PRIMARY KEY (group_id, product_id),
    UNIQUE (product_id, tier)
);

-- "No es equivalente": pares que el job no vuelve a juntar. Par ordenado.
CREATE TABLE IF NOT EXISTS match_feedback (
    product_a   TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    product_b   TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    verdict     TEXT NOT NULL DEFAULT 'distinto' CHECK (verdict IN ('distinto')),
    user_id     UUID REFERENCES profiles(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (product_a, product_b),
    CHECK (product_a < product_b)
);

CREATE INDEX IF NOT EXISTS idx_products_match_category ON products (match_category);

GRANT SELECT ON product_groups, product_group_members TO app_user;
