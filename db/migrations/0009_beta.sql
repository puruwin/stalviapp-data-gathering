-- 0009 — F9: beta con amigos. Idempotente.

-- La lista de ejemplo que se crea al registrarse. Se marca para que la métrica
-- de la beta ("¿crea su propia lista?, ¿cuánto tarda?") no la cuente como suya.
ALTER TABLE shopping_lists ADD COLUMN IF NOT EXISTS is_example BOOLEAN NOT NULL DEFAULT false;

