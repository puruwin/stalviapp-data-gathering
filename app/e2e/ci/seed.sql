-- Catálogo mínimo para las e2e de CI (sin scraper ni embeddings).
-- La búsqueda encuentra estos productos por texto (`name ILIKE`), igual que las
-- referencias nuevas sin vector. Mercadona y Consum tienen precio en Alicante (03).
INSERT INTO products (id,name,supermarket,price,price_per_unit,unit,brand) VALUES
 ('ci-m-leche','Leche entera Hacendado','mercadona',0.95,0.95,'L','HACENDADO'),
 ('ci-m-leche-semi','Leche semidesnatada Hacendado','mercadona',0.92,0.92,'L','HACENDADO'),
 ('ci-c-leche','Leche entera Consum Brik 1 L','consum',0.99,0.99,'L','CONSUM'),
 ('ci-m-arroz','Arroz redondo Hacendado 1 kg','mercadona',1.30,1.30,'Kg','HACENDADO'),
 ('ci-c-aceite','Aceite de oliva Consum 1 L','consum',7.50,7.50,'L','CONSUM')
ON CONFLICT DO NOTHING;

INSERT INTO price_history (product_id,price,price_per_unit,changed_at)
SELECT id,price+0.05,price_per_unit+0.05,now()-interval '60 days' FROM products WHERE id LIKE 'ci-%'
UNION ALL SELECT id,price,price_per_unit,now()-interval '10 days' FROM products WHERE id LIKE 'ci-%';

INSERT INTO catalogue_zones VALUES
 ('mercadona','alc1','Mercadona Alicante',now()),('consum','ci-03','Consum Alicante',now())
ON CONFLICT DO NOTHING;
INSERT INTO catalogue_zone_provinces (market,zone_id,province_code,province,evidence_kind) VALUES
 ('mercadona','alc1','03','Alicante','ci'),('consum','ci-03','03','Alicante','ci')
ON CONFLICT DO NOTHING;
INSERT INTO product_availability
SELECT id,supermarket,CASE supermarket WHEN 'mercadona' THEN 'alc1' ELSE 'ci-03' END,
       price,price_per_unit,unit,true,now()
FROM products WHERE id LIKE 'ci-%'
ON CONFLICT DO NOTHING;
