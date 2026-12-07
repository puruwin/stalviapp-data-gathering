/** Tipos compartidos con el API (ver api/schemas.py). */

export type User = {
  id: string;
  email: string;
  display_name?: string | null;
};

export type AuthResponse = {
  token: string;
  user: User;
};

export type Product = {
  id: string;
  name: string;
  price: number | null;
  price_per_unit: number | null;
  unit: string | null;
  brand: string | null;
  image_url: string | null;
  master_category_id: string | null;
  similarity: number;
};

export type ShoppingList = {
  id: string;
  name: string;
};

/** Resumen de lista para la pantalla índice: incluye nº de items y gasto estimado. */
export type ShoppingListSummary = ShoppingList & {
  is_example?: boolean;
  item_count: number;
  total: number;
};

export type ListItem = {
  id: string;
  product_id: string;
  quantity: number;
  checked: boolean;
  name: string;
  price: number | null;
  price_per_unit: number | null;
  unit: string | null;
  brand: string | null;
  image_url: string | null;
};

export type ListDetail = ShoppingList & { items: ListItem[] };


/** Catálogo público: se consulta a través de la sesión del API. */
export type CatalogueProduct = Omit<Product, 'similarity'> & {
  image_candidates?: string[] | null;
  price_scope?: { label: string; zone_id?: string; province?: string | null } | null;
  supermarket: string;
  category: string | null;
  category_group: string;
  url: string | null;
  created_at: string;
  last_seen: string;
  previous_price: number | null;
  change_percent: number | null;
};
export type CatalogueFilters = {
  province?: string; q?: string; category?: string; brand?: string; supermarket?: string;
  change?: 'all' | 'down' | 'up' | 'unknown';
  group_by?: 'category' | 'brand' | 'supermarket' | 'none';
  sort?: 'name' | 'price_asc' | 'price_desc' | 'updated' | 'drop';
  page?: number; page_size?: number; ids?: string[];
};
export type CataloguePage = {
  items: CatalogueProduct[]; total: number; page: number; page_size: number;
};
export type CatalogueFacet = { name: string; count: number };
export type CatalogueSummary = {
  province: string | null; provinces: { code: string; name: string }[];
  total: number; category_count: number; supermarket_count: number;
  price_drops: number; price_rises: number; last_seen: string | null;
  categories: CatalogueFacet[]; brands: CatalogueFacet[]; supermarkets: CatalogueFacet[];
};
export type PricePoint = { price: number | null; price_per_unit: number | null; changed_at: string };
export type ProductPriceHistory = {
  product_id: string; days: number; start: string; end: string;
  last_seen: string; observation_count: number; points: PricePoint[];
};

/** F8: oferta de un producto en una cadena, con €/kg-l-ud normalizado. */
export type Offer = {
  id: string;
  name: string;
  supermarket: string;
  price: number | null;
  price_per_unit: number | null;
  unit: string | null;
  brand: string | null;
  image_url: string | null;
  size: string | null;
  unit_price: number | null;
  unit_price_label: string | null;
  tier?: 'busqueda' | 'identico' | 'equivalente';
};

/** Resultado del buscador unificado: un producto con una fila por cadena. */
export type UnifiedResult = {
  id: string;
  name: string;
  brand: string | null;
  image_url: string | null;
  chains: { supermarket: string; offers: Offer[] }[];
  equivalents: Offer[];
};

export type Suggestion = Offer & {
  tier: 'identico' | 'equivalente';
  /** Euros que baja el ticket; null si los envases no son comparables (solo €/kg-l). */
  saving: number | null;
  unit_saving_pct: number;
  compared_on: string | null;
  confirmed: boolean;
};

export type PlanItem = Offer & {
  item_id: string;
  product_id: string;
  quantity: number;
  checked: boolean;
  line_total: number | null;
  available: boolean;
  suggestion: Suggestion | null;
};

export type ListPlan = {
  province: string | null;
  total: number;
  potential_saving: number;
  split_store_count: number;
  prices_as_of: string | null;
  stores: { supermarket: string; subtotal: number; items: PlanItem[] }[];
};

export type FeedbackVerdict = 'identico' | 'equivalente' | 'distinto';

/** Portada pública (F9): cesta de básicos con precios reales por cadena. */
export type BasketOffer = Offer & { cost: number };
export type PublicBasket = {
  province: string | null;
  items: { key: string; label: string; amount_label: string; unit_price_label: string;
    offers: Record<string, BasketOffer>; cheapest: string | null }[];
  totals: { supermarket: string; total: number; missing: string[] }[];
  split_total: number | null;
  prices_as_of: Record<string, string>;
  oldest_prices: string | null;
};
