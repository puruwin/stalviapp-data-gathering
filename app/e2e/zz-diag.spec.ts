import { test, expect, login, createList } from './fixtures';

test('diag: escribir en la búsqueda', async ({ page, account }) => {
  const logs: string[] = [];
  page.on('console', (m) => logs.push(`console.${m.type()}: ${m.text()}`));
  page.on('pageerror', (e) => logs.push(`pageerror: ${e.message}`));
  page.on('request', (r) => { if (r.url().includes('8000')) logs.push(`req ${r.method()} ${r.url()}`); });
  page.on('framenavigated', (f) => logs.push(`nav ${f.url()}`));
  await login(page, account);
  await createList(page, 'Diag');
  await page.getByRole('button', { name: 'Añadir productos', exact: true }).click();
  const input = page.getByLabel('Buscar productos', { exact: true });
  await input.waitFor();
  logs.push(`count=${await input.count()} focused=${await page.evaluate(() => document.activeElement?.getAttribute('aria-label'))}`);
  await input.fill('leche');
  logs.push(`after fill value=${await input.inputValue()}`);
  await page.waitForTimeout(1500);
  logs.push(`after 1.5s value=${await input.inputValue()} count=${await input.count()}`);
  await input.fill('');
  await input.pressSequentially('arroz', { delay: 50 });
  await page.waitForTimeout(1500);
  logs.push(`after type value=${await input.inputValue()}`);
  await page.evaluate(() => {
    const el = document.querySelector('input[aria-label="Buscar productos"]') as HTMLInputElement;
    (window as any).__ev = [];
    for (const t of ['input', 'change', 'focus', 'blur', 'beforeinput', 'compositionstart']) el.addEventListener(t, (e) => (window as any).__ev.push(t + ':' + (e as any).isTrusted));
  });
  await input.fill('aceite');
  await page.waitForTimeout(800);
  logs.push(`events=${await page.evaluate(() => (window as any).__ev.join(','))} value=${await input.inputValue()}`);
  console.log('DIAG\n' + logs.join('\n'));
  expect(true).toBe(true);
});
