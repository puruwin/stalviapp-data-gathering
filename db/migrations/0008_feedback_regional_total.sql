-- 0008 — F8: feedback de usuarios sobre el emparejado y total regional. Idempotente.

-- "Es lo mismo" (identico / equivalente) además de "no es equivalente" (distinto).
-- Una fila por par: el último veredicto manda. created_at = fecha de ese veredicto.
ALTER TABLE match_feedback DROP CONSTRAINT IF EXISTS match_feedback_verdict_check;
ALTER TABLE match_feedback ADD CONSTRAINT match_feedback_verdict_check
    CHECK (verdict IN ('distinto', 'identico', 'equivalente'));
CREATE INDEX IF NOT EXISTS idx_match_feedback_b ON match_feedback (product_b);
-- Nivel en que el job ya tenía juntos los dos productos al recibir el veredicto
-- (NULL = no los juntaba). Sirve para medir: un "es lo mismo" con NULL es un par
-- que el emparejado no encontró (recall); un "distinto" con nivel, un error suyo.
ALTER TABLE match_feedback ADD COLUMN IF NOT EXISTS job_tier TEXT;

-- La app escribe solo a través de esta función: fija user_id con la sesión,
-- ordena el par y evita que un usuario edite filas ajenas con la RLS de por medio.
CREATE OR REPLACE FUNCTION submit_match_feedback(p_product text, p_other text, p_verdict text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    uid uuid := current_app_user();
    had text;
BEGIN
    IF uid IS NULL THEN
        RAISE EXCEPTION 'sin usuario de sesión' USING ERRCODE = '42501';
    END IF;
    IF p_product = p_other THEN
        RAISE EXCEPTION 'un producto no se empareja consigo mismo' USING ERRCODE = '22023';
    END IF;
    -- Nivel en que el job los tenía juntos: idéntico si lo hay, si no equivalente.
    SELECT CASE WHEN bool_or(m.tier = 'identico') THEN 'identico' ELSE min(m.tier) END INTO had
    FROM product_group_members m
    JOIN product_group_members o ON o.group_id = m.group_id AND o.product_id = p_other
    WHERE m.product_id = p_product;
    INSERT INTO match_feedback (product_a, product_b, verdict, user_id, created_at, job_tier)
    VALUES (LEAST(p_product, p_other), GREATEST(p_product, p_other), p_verdict, uid, now(), had)
    ON CONFLICT (product_a, product_b)
    DO UPDATE SET verdict = EXCLUDED.verdict, user_id = EXCLUDED.user_id, created_at = now(),
                  job_tier = EXCLUDED.job_tier;
END $$;
REVOKE ALL ON FUNCTION submit_match_feedback(text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION submit_match_feedback(text, text, text) TO app_user;

-- La app lee los pares (no quién los marcó) para aplicar el feedback al momento,
-- sin esperar al emparejado nocturno.
GRANT SELECT (product_a, product_b, verdict) ON match_feedback TO app_user;

-- Precio de un producto en una provincia: el del primer centro con stock, como
-- api/catalogue.py:_source; si la cadena no publica precio por zona, el general.
CREATE OR REPLACE FUNCTION product_price_in(p_product_id text, p_province text)
RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT COALESCE(
        (SELECT a.price
         FROM product_availability a
         JOIN catalogue_zone_provinces zp ON zp.market = a.market AND zp.zone_id = a.zone_id
         WHERE a.product_id = p_product_id AND zp.province_code = p_province AND a.available
         ORDER BY a.zone_id LIMIT 1),
        (SELECT p.price FROM products p WHERE p.id = p_product_id));
$$;

-- Total de la lista con precios de la provincia ('' o NULL = precio general).
CREATE OR REPLACE FUNCTION list_total(p_list_id uuid, p_province text)
RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT COALESCE(SUM(i.quantity *
        CASE WHEN COALESCE(p_province, '') = '' THEN p.price
             ELSE product_price_in(p.id, p_province) END), 0)::numeric(12,2)
    FROM shopping_list_items i
    JOIN products p ON p.id = i.product_id
    WHERE i.list_id = p_list_id;
$$;

GRANT EXECUTE ON FUNCTION product_price_in(text, text) TO app_user;
GRANT EXECUTE ON FUNCTION list_total(uuid, text) TO app_user;
