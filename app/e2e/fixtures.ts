import { execFileSync } from 'node:child_process';
import { randomBytes, randomUUID } from 'node:crypto';
import { resolve } from 'node:path';
import { test as base, expect, type Page } from '@playwright/test';

export const apiURL = process.env.E2E_API_URL ?? 'http://127.0.0.1:8000';
type Account = { email: string; password: string; token: string; user: { id: string; email: string } };

export const test = base.extend<{ accounts: Account[]; account: Account }>({
  accounts: async ({ request }, use) => {
    const accounts: Account[] = [];
    try {
      for (let i = 0; i < 2; i++) {
        const email = `e2e-${randomUUID()}@example.com`;
        const password = randomBytes(24).toString('hex');
        const response = await request.post(`${apiURL}/auth/register`,
          { data: { email, password, invite_code: process.env.E2E_INVITE_CODE ?? 'e2e' } });
        expect(response.status()).toBe(201);
        accounts.push({ email, password, ...await response.json() });
      }
      await use(accounts);
    } finally {
      // Solo borra las cuentas creadas por este test, con cascada sobre sus listas.
      const root = resolve(__dirname, '../..');
      execFileSync(process.env.E2E_PYTHON ?? resolve(root, '.venv/bin/python'), [
        '-c',
        [
          'import sys, json',
          'sys.path.insert(0, sys.argv[1])',
          'from api.db import owner_conn',
          'with owner_conn() as conn:',
          "    conn.execute('DELETE FROM profiles WHERE email = ANY(%s)', (json.loads(sys.argv[2]),))",
        ].join('\n'),
        root, JSON.stringify(accounts.map((a) => a.email)),
      ], { cwd: root, stdio: 'pipe' });
    }
  },
  account: async ({ accounts }, use) => { await use(accounts[0]); },
});

export { expect };

export async function login(page: Page, account: Account, province = '') {
  // Los productos de las pruebas no tienen precio regional: sin provincia, salvo
  // que el test pida una (la app arranca en Alicante por defecto).
  await page.addInitScript(([key, value]) => {
    if (window.localStorage.getItem(key) === null) window.localStorage.setItem(key, value);
  }, [`stalvi.province.${account.user.id}`, province]);
  await page.goto('/login');
  await page.getByLabel('Email', { exact: true }).fill(account.email);
  await page.getByLabel('Contraseña', { exact: true }).fill(account.password);
  await page.getByRole('button', { name: 'Entrar', exact: true }).last().click();
  await expect(signedIn(page)).toBeVisible();
}

/** Con sesión siempre está el menú de la cabecera de inicio. */
export const signedIn = (page: Page) => page.getByRole('button', { name: 'Opciones de la lista', exact: true });

/** Elige "mis súpers": la lista solo propone cambios sueltos cuando el usuario los ha elegido. */
export async function chooseStores(page: Page, stores: string[]) {
  await menu(page, 'Elegir mis súpers');
  for (const s of stores) await page.getByRole('button', { name: `Voy a ${s}`, exact: true }).click();
  await page.getByRole('button', { name: 'Guardar', exact: true }).click();
}

export async function createList(page: Page, name: string) {
  // Sin listas hay un botón en la pantalla; con alguna (la de ejemplo), en el selector de listas.
  const direct = page.getByRole('button', { name: 'Crear lista', exact: true });
  if (!(await direct.isVisible())) await page.getByRole('button', { name: 'Cambiar de lista', exact: true }).click();
  await direct.click();
  await page.getByLabel('Nombre de la lista', { exact: true }).fill(name);
  await page.getByRole('button', { name: 'Crear', exact: true }).click();
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible();
  await expect(page.getByLabel('Total estimado de la lista', { exact: true })).toBeVisible();
}

export async function menu(page: Page, name: string) {
  await page.getByRole('button', { name: 'Opciones de la lista', exact: true }).click();
  await page.getByRole('button', { name, exact: true }).click();
}

/** Opción de la hoja de un producto de la lista. */
export async function itemAction(page: Page, product: string, label: string) {
  await page.getByRole('button', { name: `Opciones de ${product}`, exact: true }).click();
  await page.getByRole('button', { name: label, exact: true }).click();
}

/** Importe como lo enseña la app: "1,05 €". */
export const eur = (n: number) => `${n.toFixed(2).replace('.', ',')} €`;
