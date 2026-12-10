import { test, expect, login, createList } from './fixtures';

/**
 * Fotos del buscador: se enlazan desde la web de cada cadena. Si una no carga
 * (404, bloqueo de hotlinking) o la URL no es http(s), se ve el icono gris en
 * lugar de un hueco vacío. Se simulan el API de búsqueda y el CDN de fotos.
 */
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64');

function result(id: string, name: string, image_url: string | null) {
  const offer = {
    id, name, supermarket: 'mercadona', price: 1, price_per_unit: 1, unit: 'L', brand: null,
    image_url, size: '1 l', unit_price: 1, unit_price_label: '€/l', tier: 'busqueda',
  };
  return { id, name, brand: null, image_url, chains: [{ supermarket: 'mercadona', offers: [offer] }], equivalents: [] };
}

test('las fotos rotas o ausentes muestran el icono gris', async ({ page, account }) => {
  await page.route('https://fotos.e2e.test/**', (route) =>
    route.request().url().endsWith('/ok.png')
      ? route.fulfill({ status: 200, contentType: 'image/png', body: PNG })
      : route.fulfill({ status: 404, body: '' }));
  await page.route('**/search/unified?**', (route) => route.fulfill({
    json: [
      result('e2e-ok', 'Foto que carga', 'https://fotos.e2e.test/ok.png'),
      result('e2e-rota', 'Foto rota', 'https://fotos.e2e.test/rota.png'),
      result('e2e-sin', 'Sin foto', null),
      result('e2e-js', 'URL peligrosa', 'javascript:alert(1)'),
    ],
  }));

  await login(page, account);
  await createList(page, 'Fotos');
  await page.getByRole('button', { name: 'Añadir productos', exact: true }).click();
  await page.getByLabel('Buscar productos', { exact: true }).fill('leche');

  const card = (name: string) => page.getByLabel(`Resultado ${name}`, { exact: true });
  await expect(card('Foto que carga').getByTestId('thumb-image')).toBeVisible();
  for (const name of ['Foto rota', 'Sin foto', 'URL peligrosa']) {
    await expect(card(name).getByTestId('thumb-placeholder')).toBeVisible();
    await expect(card(name).getByTestId('thumb-image')).toHaveCount(0);
  }
});
