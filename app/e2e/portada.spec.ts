import { randomBytes, randomUUID } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { test, expect } from '@playwright/test';

/** F9: portada pública sin login y registro con el código del enlace de invitación. */
test('portada pública y registro con invitación', async ({ page }) => {
  await page.goto('/?invitacion=' + (process.env.E2E_INVITE_CODE ?? 'e2e'));
  await expect(page.getByRole('heading', { name: '¿En qué súper te sale más barata la compra?' })).toBeVisible();
  await page.getByRole('button', { name: 'Tengo una invitación' }).click();
  await expect(page.getByLabel('Código de invitación', { exact: true })).toHaveValue(process.env.E2E_INVITE_CODE ?? 'e2e');
  const email = `e2e-${randomUUID()}@example.com`;
  try {
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByLabel('Contraseña', { exact: true }).fill(randomBytes(12).toString('hex'));
    await page.getByRole('button', { name: 'Crear cuenta', exact: true }).last().click();
    await expect(page.getByRole('button', { name: 'Opciones de la lista', exact: true })).toBeVisible();
  } finally {
    const root = resolve(__dirname, '../..');
    execFileSync(process.env.E2E_PYTHON ?? resolve(root, '.venv/bin/python'), ['-c', [
      'import sys', 'sys.path.insert(0, sys.argv[1])', 'from api.db import owner_conn',
      'with owner_conn() as conn:', "    conn.execute('DELETE FROM profiles WHERE email = %s', (sys.argv[2],))",
    ].join('\n'), root, email], { cwd: root, stdio: 'pipe' });
  }
});

test('código de invitación incorrecto', async ({ page }) => {
  await page.goto('/login?modo=register');
  await page.getByLabel('Código de invitación', { exact: true }).fill('no-vale');
  await page.getByLabel('Email', { exact: true }).fill(`e2e-${randomUUID()}@example.com`);
  await page.getByLabel('Contraseña', { exact: true }).fill('una-clave-larga');
  await page.getByRole('button', { name: 'Crear cuenta', exact: true }).last().click();
  await expect(page.getByText('Código de invitación no válido', { exact: true })).toBeVisible();
});
