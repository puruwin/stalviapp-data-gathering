import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { resolve } from 'node:path';
import { test, expect, login, createList, chooseStores, itemAction, eur } from './fixtures';

/**
 * F8: buscador unificado, lista por súper, "no es equivalente" y "es lo mismo".
 * Crea productos propios (con un marcador único en el nombre, para que la
 * búsqueda textual los encuentre sin depender del catálogo) y los borra al final.
 */
const root = resolve(__dirname, '../..');
function python(code: string, ...args: string[]) {
  execFileSync(process.env.E2E_PYTHON ?? resolve(root, '.venv/bin/python'), ['-c', code, root, ...args],
    { cwd: root, stdio: 'pipe' });
}

const SEED = `
import sys, json
sys.path.insert(0, sys.argv[1])
from api.db import owner_conn
tag = sys.argv[2]
rows = [
  ('m1', f'Leche {tag} Asturiana', 'mercadona', 1.20, 1.20, 'L', None),
  ('m6', f'Leche {tag} Asturiana', 'mercadona', 6.60, 1.10, 'L', None),
  ('c', f'Leche {tag} Asturiana Brik 1 L', 'consum', 1.05, 1.05, 'L', 'ASTURIANA'),
  ('a', f'Leche {tag} 1 L', 'aldi', 0.81, 0.81, 'l', 'MILSANI'),
  ('q', f'Queso {tag} 250 g', 'mercadona', 2.50, 1.00, '100 Gr', None),
  ('cq', f'Queso {tag} cuña 250 g', 'consum', 2.00, 8.00, 'Kg', 'CONSUM'),
]
with owner_conn() as conn:
    for key, name, market, price, ppu, unit, brand in rows:
        conn.execute("INSERT INTO products (id,name,supermarket,price,price_per_unit,unit,brand) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                     (f'{tag}-{key}', name, market, price, ppu, unit, brand))
    for tier, members in [('identico', ['m1', 'm6', 'c']), ('equivalente', ['m1', 'm6', 'c', 'a'])]:
        gid = conn.execute('INSERT INTO product_groups (tier) VALUES (%s) RETURNING id', (tier,)).fetchone()['id']
        for m in members:
            conn.execute('INSERT INTO product_group_members VALUES (%s,%s,%s)', (gid, f'{tag}-{m}', tier))
`;
const CLEAN = `
import sys
sys.path.insert(0, sys.argv[1])
from api.db import owner_conn
tag = sys.argv[2]
with owner_conn() as conn:
    conn.execute("DELETE FROM product_groups WHERE id IN (SELECT group_id FROM product_group_members WHERE product_id LIKE %s)", (tag + '-%',))
    conn.execute("DELETE FROM products WHERE id LIKE %s", (tag + '-%',))
`;

test('compara cadenas, sugiere el más barato y aprende del usuario', async ({ page, account }) => {
  const tag = `e2e${randomUUID().slice(0, 8)}`;
  python(SEED, tag);
  try {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await login(page, account);
    await createList(page, 'Comparar');
    // Sin elegir súpers no se proponen cambios sueltos.
    await chooseStores(page, ['Mercadona', 'Consum', 'Aldi']);

    // Buscador: un resultado con una fila por cadena y los formatos de Mercadona.
    await page.getByRole('button', { name: 'Añadir productos', exact: true }).click();
    await page.getByLabel('Buscar productos', { exact: true }).fill(`Leche ${tag} Asturiana`);
    await expect(page.getByLabel(`Formatos en Mercadona`, { exact: true })).toBeVisible();
    await page.getByRole('button', { name: `Formato 1 l en Mercadona`, exact: true }).click();
    await page.getByRole('button', { name: `Añadir Leche ${tag} Asturiana de Mercadona`, exact: true }).click();
    await page.getByLabel('Buscar productos', { exact: true }).fill(`Queso ${tag}`);
    await page.getByRole('button', { name: `Añadir Queso ${tag} 250 g de Mercadona`, exact: true }).click();
    await page.getByRole('button', { name: 'Ver lista', exact: true }).click();

    // Lista por súper: subtotal de Mercadona y sugerencia de Aldi (0,81 €/l frente a 1,20 €/l).
    const total = page.getByLabel('Total estimado de la lista', { exact: true });
    await expect(total).toHaveText(eur(3.70));
    await expect(page.getByLabel('Subtotal Mercadona', { exact: true })).toHaveText(eur(3.70));
    const leche = page.getByLabel(`Sugerencia para Leche ${tag} Asturiana`, { exact: true });
    await expect(leche).toContainText('Ahorras 0,39 € en Aldi');

    // "No es equivalente": pasa a la siguiente más barata (Consum, idéntico).
    await itemAction(page, `Leche ${tag} Asturiana`, `No es equivalente: Leche ${tag} 1 L`);
    await expect(leche).toContainText('en Consum');

    // "Es lo mismo" a mano: el queso de Consum aparece como sugerencia confirmada.
    await itemAction(page, `Queso ${tag} 250 g`, `Buscar Queso ${tag} 250 g en otras cadenas`);
    await page.getByLabel('Buscar productos', { exact: true }).fill(`Queso ${tag}`);
    await page.getByRole('button', { name: `Sustituto: Queso ${tag} cuña 250 g (Consum)`, exact: true }).click();
    const queso = page.getByLabel(`Sugerencia para Queso ${tag} 250 g`, { exact: true });
    await expect(queso).toContainText('confirmado por usuarios');

    // Tu compra en cada súper: toda la lista en Consum (leche idéntica y queso confirmado)
    // sale más barata que en Mercadona; Aldi ya no tiene leche (vetada) ni queso.
    await expect(page.getByLabel('Total en Mercadona', { exact: true })).toContainText(eur(3.70));
    await expect(page.getByLabel('Total en Consum', { exact: true })).toContainText(eur(3.05));
    await expect(page.getByLabel('Total en Aldi', { exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Pasar la lista a Consum', exact: true })).toBeVisible();

    // Cambiar: el queso pasa a Consum y la lista se reparte en dos súpers.
    await page.getByRole('button', { name: `Cambiar Queso ${tag} 250 g por Queso ${tag} cuña 250 g`, exact: true }).click();
    await expect(page.getByLabel('Subtotal Consum', { exact: true })).toHaveText(eur(2));
    await expect(total).toHaveText(eur(3.20));
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  } finally {
    python(CLEAN, tag);
  }
});
