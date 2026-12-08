/** Formato compartido del comparador (F8): nombres de cadena, precios y €/kg-l-ud. */
import type { Offer } from '../api/types';

const CHAINS: Record<string, string> = {
  mercadona: 'Mercadona', consum: 'Consum', hiperber: 'Hiperber', masymas: 'Masymas',
  aldi: 'Aldi', dia: 'Dia', alcampo: 'Alcampo',
};

/** Cadenas del comparador, en el orden en que se ofrecen al usuario. */
export const ALL_CHAINS = ['mercadona', 'consum', 'aldi', 'dia', 'masymas', 'hiperber'];

export const chainName = (market: string) =>
  CHAINS[market] ?? market.charAt(0).toUpperCase() + market.slice(1);

/** Importe en formato español: "1,05 €". */
export const euros = (n: number | null | undefined) =>
  n == null ? '—' : `${n.toFixed(2).replace('.', ',')} €`;

/** Color de cada cadena para el punto que la identifica. Se eligen distintos
 * entre sí (no los de la marca, que son casi todos rojos) y siempre van con el nombre. */
const CHAIN_COLORS: Record<string, string> = {
  mercadona: '#15803d', consum: '#ea580c', hiperber: '#0e7490', masymas: '#be123c',
  aldi: '#1d4ed8', dia: '#7c3aed', alcampo: '#a16207',
};
export const chainColor = (market: string) => CHAIN_COLORS[market] ?? '#6b7280';

/** "1,10 €/l" o null si la cadena no da forma de comparar. */
export const unitPrice = (o: Pick<Offer, 'unit_price' | 'unit_price_label'>) =>
  o.unit_price == null || !o.unit_price_label
    ? null
    : `${o.unit_price.toFixed(2).replace('.', ',')} ${o.unit_price_label}`;

/** "precios del 7 dic, 06:00" (hora de España). El scrape es diario: nunca "tiempo real". */
export const pricesDate = (iso: string | null | undefined) => {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const fmt = (o: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat('es-ES', { timeZone: 'Europe/Madrid', ...o }).format(d);
  return `precios del ${fmt({ day: 'numeric', month: 'short' }).replace('.', '')}, ${fmt({ hour: '2-digit', minute: '2-digit' })}`;
};

/** Precio, formato y €/unidad en una línea: "1,20 € · 1 l · 1,20 €/l". */
export const offerSummary = (o: Offer) =>
  [euros(o.price), o.size, unitPrice(o)].filter(Boolean).join(' · ');
