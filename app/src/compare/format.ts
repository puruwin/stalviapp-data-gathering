/** Formato compartido del comparador (F8): nombres de cadena, precios y €/kg-l-ud. */
import type { Offer } from '../api/types';

const CHAINS: Record<string, string> = {
  mercadona: 'Mercadona', consum: 'Consum', hiperber: 'Hiperber', masymas: 'Masymas',
  aldi: 'Aldi', dia: 'Dia', alcampo: 'Alcampo',
};

export const chainName = (market: string) =>
  CHAINS[market] ?? market.charAt(0).toUpperCase() + market.slice(1);

export const euros = (n: number | null | undefined) =>
  n == null ? '—' : `${n.toFixed(2)} €`;

/** "1,10 €/l" o null si la cadena no da forma de comparar. */
export const unitPrice = (o: Pick<Offer, 'unit_price' | 'unit_price_label'>) =>
  o.unit_price == null || !o.unit_price_label
    ? null
    : `${o.unit_price.toFixed(2)} ${o.unit_price_label}`;

/** Precio, formato y €/unidad en una línea: "1,20 € · 1 l · 1,20 €/l". */
export const offerSummary = (o: Offer) =>
  [euros(o.price), o.size, unitPrice(o)].filter(Boolean).join(' · ');
