/**
 * Orden del buscador tras filtrar por «mis súpers».
 *
 * El API ya devuelve bloques de igual relevancia (`relevance_tier`) ordenados
 * del más barato al más caro por €/kg-l-ud, pero contando todas las cadenas.
 * Si la app quita cadenas, el más barato del bloque puede cambiar: aquí se
 * reordena dentro de cada bloque con las cadenas que quedan, en la base del
 * bloque (`tier_unit`), con la misma regla que `rank_results` en api/compare.py. Nunca se mueve nada entre bloques.
 */
import type { Offer, UnifiedResult } from '../api/types';

function bestUnitPrice(r: UnifiedResult): [string | null, number] {
  for (const chain of r.chains) {
    const o = chain.offers[0];
    if (o && o.unit_price != null) return [o.unit_price_label, o.unit_price];
  }
  return [null, Infinity];
}

export function rankWithinTiers(results: UnifiedResult[]): UnifiedResult[] {
  const out: UnifiedResult[] = [];
  let i = 0;
  while (i < results.length) {
    const tier = results[i].relevance_tier;
    let j = i;
    while (j < results.length && results[j].relevance_tier === tier) j++;
    const block = results.slice(i, j).map((r, index) => ({ r, index, best: bestUnitPrice(r) }));
    const common = results[i].tier_unit ?? null;
    const key = (e: (typeof block)[number]): [number, number, number] =>
      [e.best[0] === common ? 0 : 1, e.best[0] === common ? e.best[1] : 0, e.index];
    block.sort((a, b) => {
      const ka = key(a), kb = key(b);
      return ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2];
    });
    out.push(...block.map((e) => e.r));
    i = j;
  }
  return out;
}

/**
 * Lo más barato por €/base entre lo que de verdad es lo buscado: solo el bloque
 * más relevante y solo en su base (`tier_unit`). Buscando «leche de cabra» no
 * puede ganar un pan de leche a 3,15 €/kg ni un queso.
 */
export function cheapestRelevant(results: UnifiedResult[]): Offer | null {
  if (results.length === 0) return null;
  const top = Math.min(...results.map((r) => r.relevance_tier ?? 0));
  const block = results.filter((r) => (r.relevance_tier ?? 0) === top);
  const label = block[0].tier_unit;
  if (!label) return null;
  const offers = block.flatMap((r) => [...r.chains.flatMap((c) => c.offers), ...r.equivalents])
    .filter((o) => o.unit_price != null && o.unit_price_label === label && o.price != null);
  if (offers.length < 2) return null;
  return offers.reduce((a, b) => (b.unit_price! < a.unit_price! ? b : a));
}
