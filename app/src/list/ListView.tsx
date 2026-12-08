/**
 * La lista de la compra: la pantalla principal de la app.
 *
 * 1. Barra para añadir productos (sin elegir marca: «leche entera»).
 * 2. «Tu compra en cada súper»: lo que costaría la lista entera en cada uno de
 *    los súpers del usuario y un botón para pasarla al más barato. No se
 *    propone repartir la compra: ir a otro sitio a por un producto no ahorra.
 * 3. Los productos por súper: casilla de comprado, nombre, precio y cantidad;
 *    debajo, si lo hay, algo más barato en uno de sus súpers con «Cambiar».
 *    Lo poco frecuente (buscar en otros súpers, «no es lo mismo», quitar) va
 *    en la hoja de opciones de cada producto.
 * 4. El total, fijo abajo.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'expo-router';
import { useState, type ReactNode } from 'react';
import { Pressable, SectionList, StyleSheet, View } from 'react-native';

import { api } from '../api/client';
import type { ListPlan, PlanItem, ShoppingListSummary, StoreTotal } from '../api/types';
import { ALL_CHAINS, chainColor, chainName, euros, pricesDate, unitPrice } from '../compare/format';
import { useRegion } from '../region/RegionContext';
import { useStores } from '../region/StoresContext';
import {
  Button, Card, Checkbox, Icon, IconButton, Pill, Sheet, SheetItem, Spinner, T, Toast, colors, radius,
} from '../ui';
import { MAX_WIDTH } from '../ui/tokens';

/** Ideas para empezar: búsquedas genéricas, sin marca. */
export const STARTER_QUERIES = ['leche entera', 'huevos', 'aceite de oliva', 'pan de molde', 'plátanos'];

const productos = (n: number) => `${n} ${n === 1 ? 'producto' : 'productos'}`;

export function ListView({ list, header }: { list: ShoppingListSummary; header: ReactNode }) {
  const id = list.id;
  const qc = useQueryClient();
  const router = useRouter();
  const { province, ready: regionReady } = useRegion();
  const { stores, chosen, ready: storesReady } = useStores();
  const [message, setMessage] = useState<string | null>(null);
  const [options, setOptions] = useState<PlanItem | null>(null);
  const [pickStores, setPickStores] = useState(false);

  const plan = useQuery({
    queryKey: ['list', id, 'plan', province, stores.join(',')],
    queryFn: () => api.listPlan(id, province, stores),
    enabled: regionReady && storesReady,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['list', id] });
    qc.invalidateQueries({ queryKey: ['lists'] });
  };
  const failed = () => setMessage('No se pudo guardar el cambio. Inténtalo de nuevo.');

  const setQty = useMutation({
    mutationFn: ({ itemId, quantity }: { itemId: string; quantity: number }) =>
      api.updateItem(id, itemId, { quantity }),
    onSuccess: refresh, onError: failed,
  });
  const toggle = useMutation({
    mutationFn: ({ itemId, checked }: { itemId: string; checked: boolean }) =>
      api.updateItem(id, itemId, { checked }),
    onSuccess: refresh, onError: failed,
  });
  const remove = useMutation({
    mutationFn: (itemId: string) => api.deleteItem(id, itemId),
    onSuccess: refresh, onError: failed,
  });
  const swap = useMutation({
    mutationFn: ({ itemId, productId }: { itemId: string; productId: string }) =>
      api.swapItem(id, itemId, productId),
    onSuccess: refresh, onError: failed,
  });
  const reject = useMutation({
    mutationFn: ({ productId, otherId }: { productId: string; otherId: string }) =>
      api.matchFeedback(productId, otherId, 'distinto'),
    onSuccess: () => { refresh(); setMessage('Gracias. No te lo volveremos a proponer.'); },
    onError: failed,
  });
  const moveTo = useMutation({
    mutationFn: async (store: StoreTotal) => {
      for (const s of store.swaps) await api.swapItem(id, s.item_id, s.product_id);
      return store;
    },
    onSuccess: (store) => setMessage(store.missing.length
      ? `Lista pasada a ${chainName(store.supermarket)}. ${productos(store.missing.length)} se quedan como estaban.`
      : `Lista pasada a ${chainName(store.supermarket)}.`),
    onError: failed,
    onSettled: refresh,
  });

  const busy = setQty.isPending || toggle.isPending || remove.isPending || swap.isPending
    || reject.isPending || moveTo.isPending;

  const openSearch = (q?: string) => router.push({
    pathname: '/(app)/search',
    params: { listId: id, listName: list.name, ...(q ? { q } : {}) },
  });
  const openPair = (item: PlanItem) => router.push({
    pathname: '/(app)/search',
    params: { listId: id, pairWith: item.product_id, pairName: item.name, pairChain: item.supermarket },
  });

  const data = plan.data;
  const itemCount = data?.stores.reduce((n, s) => n + s.items.length, 0) ?? 0;

  const top = (
    <View style={styles.top}>
      {header}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Añadir productos"
        onPress={() => openSearch()}
        style={({ pressed }) => [styles.addBar, pressed && styles.addBarPressed]}
      >
        <Icon name="search" size={20} color={colors.muted} />
        <T style={styles.flex} color={colors.faint} numberOfLines={1}>Añade algo: leche, huevos…</T>
        <View style={styles.addIcon}><Icon name="plus" size={18} color="#fff" /></View>
      </Pressable>
      {data && itemCount > 0 && (
        <StoresCard plan={data} chosen={chosen} busy={busy} moving={moveTo.isPending}
          onMove={(s) => moveTo.mutate(s)} onPickStores={() => setPickStores(true)} />
      )}
    </View>
  );

  return (
    <View style={styles.container}>
      <SectionList
        sections={(data?.stores ?? []).map((store) => ({ ...store, data: store.items }))}
        keyExtractor={(i) => i.item_id}
        stickySectionHeadersEnabled={false}
        contentContainerStyle={styles.listContent}
        ListHeaderComponent={top}
        renderSectionHeader={({ section }) => (
          <View style={styles.storeHeader}>
            <View style={[styles.dot, { backgroundColor: chainColor(section.supermarket) }]} />
            <T variant="heading" accessibilityRole="header">{chainName(section.supermarket)}</T>
            <T variant="small" color={colors.muted} style={styles.flex}>{`  ${productos(section.items.length)}`}</T>
            <T variant="bodyStrong" accessibilityLabel={`Subtotal ${chainName(section.supermarket)}`}>
              {euros(section.subtotal)}
            </T>
          </View>
        )}
        renderItem={({ item, index, section }) => (
          <ItemRow
            item={item}
            first={index === 0}
            last={index === section.items.length - 1}
            busy={busy}
            onToggle={() => toggle.mutate({ itemId: item.item_id, checked: !item.checked })}
            onQty={(q) => setQty.mutate({ itemId: item.item_id, quantity: q })}
            // Hasta que elija sus súpers no se proponen cambios sueltos: podrían ser de un súper al que no va.
            showSuggestion={chosen}
            onSwap={() => swap.mutate({ itemId: item.item_id, productId: item.suggestion!.id })}
            onOptions={() => setOptions(item)}
          />
        )}
        ListEmptyComponent={
          plan.isLoading || !regionReady || !storesReady ? (
            <Spinner style={styles.empty} />
          ) : plan.isError ? (
            <View style={styles.empty}>
              <T accessibilityRole="alert">No se pudieron cargar los productos.</T>
              <Button kind="secondary" onPress={() => plan.refetch()}>Reintentar</Button>
            </View>
          ) : (
            <View style={styles.empty}>
              <View style={styles.emptyIcon}><Icon name="shopping-bag" size={30} color={colors.green} /></View>
              <T variant="heading">Tu lista está vacía</T>
              <T color={colors.muted} style={styles.center}>
                Escribe lo que compras, sin pensar en marcas, y te decimos en qué súper sale más barato.
              </T>
              <View style={styles.chips}>
                {STARTER_QUERIES.map((q) => (
                  <Pill key={q} icon="search" onPress={() => openSearch(q)} accessibilityLabel={`Buscar ${q}`}>{q}</Pill>
                ))}
              </View>
            </View>
          )
        }
      />

      <View style={styles.totalBar}>
        <View style={styles.totalRow}>
          <View style={styles.flex}>
            <T variant="bodyStrong">Total</T>
            <T variant="tiny" color={colors.muted} numberOfLines={1}>
              {[itemCount > 0 ? productos(itemCount) : null, pricesDate(data?.prices_as_of)].filter(Boolean).join(' · ') || ' '}
            </T>
          </View>
          <T variant="title" accessibilityLabel="Total estimado de la lista" accessibilityLiveRegion="polite">
            {plan.isError ? 'No disponible' : plan.isLoading || !regionReady ? '…' : euros(data?.total)}
          </T>
        </View>
        {plan.isError && <Button kind="ghost" small onPress={() => plan.refetch()}>Reintentar total</Button>}
      </View>

      <Sheet visible={!!options} onClose={() => setOptions(null)} title={options?.name}>
        {options && (
          <>
            <SheetItem icon="shuffle" label="Buscar en otros súpers"
              accessibilityLabel={`Buscar ${options.name} en otras cadenas`} disabled={busy}
              onPress={() => { const it = options; setOptions(null); openPair(it); }} />
            {chosen && options.suggestion && (
              <SheetItem icon="x-circle" label={`«${options.suggestion.name}» no es lo mismo`}
                accessibilityLabel={`No es equivalente: ${options.suggestion.name}`} disabled={busy}
                onPress={() => {
                  const it = options; setOptions(null);
                  reject.mutate({ productId: it.product_id, otherId: it.suggestion!.id });
                }} />
            )}
            <SheetItem icon="trash-2" label="Quitar de la lista" danger accessibilityLabel={`Quitar ${options.name}`}
              disabled={busy} onPress={() => { const it = options; setOptions(null); remove.mutate(it.item_id); }} />
          </>
        )}
      </Sheet>
      <StoresSheet key={String(pickStores)} visible={pickStores} onClose={() => setPickStores(false)} />
      <Toast message={message} onDismiss={() => setMessage(null)} bottom={86} />
    </View>
  );
}

/** La lista entera en cada súper del usuario, de más barato a más caro. */
function StoresCard({ plan, chosen, busy, moving, onMove, onPickStores }: {
  plan: ListPlan; chosen: boolean; busy: boolean; moving: boolean;
  onMove: (s: StoreTotal) => void; onPickStores: () => void;
}) {
  const itemCount = plan.stores.reduce((n, s) => n + s.items.length, 0);
  // Un súper al que le falta más de la mitad de la lista no es una opción real.
  const totals = (plan.store_totals ?? []).filter((t) => t.missing.length <= itemCount / 2);
  const complete = totals.filter((t) => t.missing.length === 0);
  const best = complete[0];
  // Dónde está hoy la compra: si todo está en un súper, comparamos con ese.
  const single = plan.stores.length === 1 ? plan.stores[0].supermarket : null;
  const saving = best ? Math.round((plan.total - best.total) * 100) / 100 : 0;
  const worthIt = best && best.supermarket !== single && saving >= 0.1;

  return (
    <Card style={styles.storesCard}>
      <View style={styles.rowCenter}>
        <T variant="heading" style={styles.flex}>Tu compra en cada súper</T>
        <Pressable accessibilityRole="button" accessibilityLabel="Elegir mis súpers" onPress={onPickStores} hitSlop={8}>
          <T variant="small" color={colors.green} style={styles.bold}>{chosen ? 'Mis súpers' : 'Elegir súpers'}</T>
        </Pressable>
      </View>
      {!chosen && (
        <T variant="small" color={colors.muted}>
          Comparamos todos. Dinos a cuáles vas y solo te propondremos esos.
        </T>
      )}
      {worthIt ? (
        <View style={styles.verdict}>
          <T variant="title" color={colors.greenInk} accessibilityLabel="Ahorro posible">
            {`${euros(saving)} menos en ${chainName(best.supermarket)}`}
          </T>
          <T variant="small" color={colors.greenInk}>
            Toda la lista en un solo súper, con productos iguales o equivalentes.
          </T>
        </View>
      ) : best && best.supermarket === single ? (
        <View style={styles.rowCenter}>
          <Icon name="check-circle" size={18} color={colors.green} />
          <T variant="small" style={styles.flex}>{`${chainName(best.supermarket)} ya es el más barato para esta lista.`}</T>
        </View>
      ) : null}
      <View style={styles.storeRows}>
        {totals.slice(0, 6).map((t, i) => {
          const isBest = t === best;
          return (
            <View key={t.supermarket} style={[styles.storeRow, i > 0 && styles.storeRowLine]}
              accessibilityLabel={`Total en ${chainName(t.supermarket)}`}>
              <View style={[styles.dot, { backgroundColor: chainColor(t.supermarket) }]} />
              <T variant={isBest ? 'bodyStrong' : 'body'} style={styles.flex} numberOfLines={1}>
                {chainName(t.supermarket)}
                {t.missing.length > 0 ? <T variant="small" color={colors.muted}>{`  · le faltan ${t.missing.length}`}</T> : null}
              </T>
              {isBest && <View style={styles.badge}><T variant="tiny" color="#fff" style={styles.bold}>MÁS BARATO</T></View>}
              {/* Con productos que faltan, el total no es comparable: no se enseña. */}
              <T variant={isBest ? 'bodyStrong' : 'body'} style={styles.amount}
                color={t.missing.length ? colors.faint : colors.ink}>
                {t.missing.length ? '—' : `${t.estimated ? '≈ ' : ''}${euros(t.total)}`}
              </T>
            </View>
          );
        })}
      </View>
      {worthIt && (
        <Button icon="repeat" onPress={() => onMove(best)} loading={moving} disabled={busy} full>
          {`Pasar la lista a ${chainName(best.supermarket)}`}
        </Button>
      )}
    </Card>
  );
}

export function StoresSheet({ visible, onClose }: { visible: boolean; onClose: () => void }) {
  const { stores, setStores } = useStores();
  const [draft, setDraft] = useState<string[]>(stores);
  const toggle = (c: string) => setDraft((d) => (d.includes(c) ? d.filter((x) => x !== c) : [...d, c]));
  return (
    <Sheet visible={visible} onClose={onClose} title="¿A qué súpers vas?">
      <T variant="small" color={colors.muted} style={styles.sheetText}>
        Solo compararemos y te propondremos productos de estos. Puedes cambiarlo cuando quieras.
      </T>
      <View style={styles.chips}>
        {ALL_CHAINS.map((c) => (
          <Pill key={c} selected={draft.includes(c)} color={chainColor(c)} onPress={() => toggle(c)}
            accessibilityLabel={`Voy a ${chainName(c)}`}>{chainName(c)}</Pill>
        ))}
      </View>
      <Button style={styles.sheetButton} disabled={draft.length === 0}
        onPress={() => { setStores(draft); onClose(); }}>Guardar</Button>
    </Sheet>
  );
}

function ItemRow({ item, first, last, busy, showSuggestion, onToggle, onQty, onSwap, onOptions }: {
  item: PlanItem; first: boolean; last: boolean; busy: boolean; showSuggestion: boolean;
  onToggle: () => void; onQty: (q: number) => void; onSwap: () => void; onOptions: () => void;
}) {
  const s = showSuggestion ? item.suggestion : null;
  const meta = [item.quantity > 1 ? `${euros(item.price)} c/u` : null, item.size, unitPrice(item)]
    .filter(Boolean).join(' · ');
  return (
    <View style={[styles.item, first && styles.itemFirst, last && styles.itemLast, !first && styles.itemLine]}>
      <View style={styles.itemRow}>
        <Checkbox checked={item.checked} onPress={onToggle} disabled={busy}
          accessibilityLabel={`Comprado: ${item.name}`} />
        <Pressable style={[styles.flex, item.checked && styles.dim]} onPress={onOptions}
          accessibilityLabel={`Opciones de ${item.name}`} accessibilityRole="button">
          <T numberOfLines={2} style={item.checked ? styles.strike : undefined}>{item.name}</T>
          <T variant="small" color={colors.muted} numberOfLines={1}>{meta}</T>
          {!item.available && <T variant="small" color={colors.amber}>Sin precio en tu zona</T>}
        </Pressable>
        <View style={styles.right}>
          <T variant="bodyStrong">{euros(item.line_total ?? item.price)}</T>
          <View style={styles.stepper}>
            <IconButton icon="minus" size={16} outlined accessibilityLabel={`Reducir cantidad de ${item.name}`}
              disabled={item.quantity <= 1 || busy} onPress={() => onQty(item.quantity - 1)} />
            <T variant="bodyStrong" style={styles.qty}>{item.quantity}</T>
            <IconButton icon="plus" size={16} outlined accessibilityLabel={`Aumentar cantidad de ${item.name}`}
              disabled={busy} onPress={() => onQty(item.quantity + 1)} />
          </View>
        </View>
      </View>
      {s && !item.checked && (
        <View style={styles.suggestion} accessibilityLabel={`Sugerencia para ${item.name}`}>
          <Icon name="trending-down" size={18} color={colors.green} />
          <View style={styles.flex}>
            <T variant="small" color={colors.greenInk} style={styles.bold}>
              {s.saving != null
                ? `Ahorras ${euros(s.saving)} en ${chainName(s.supermarket)}`
                // Envase de otro tamaño: el ahorro en euros no sería real, solo por kg/l/ud.
                : `${s.unit_saving_pct} % más barato por ${(s.compared_on ?? '').replace('€/', '')} en ${chainName(s.supermarket)}`}
            </T>
            <T variant="tiny" color={colors.muted} numberOfLines={2}>
              {`${s.name} · ${euros(s.price)}`}
              {s.tier === 'equivalente' ? ' · otra marca' : ' · mismo producto'}
              {s.confirmed ? ' · confirmado por usuarios' : ''}
            </T>
          </View>
          <Button small kind="soft" disabled={busy} onPress={onSwap}
            accessibilityLabel={`Cambiar ${item.name} por ${s.name}`}>Cambiar</Button>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  flex: { flex: 1, minWidth: 0 },
  bold: { fontWeight: '700' },
  center: { textAlign: 'center' },
  dim: { opacity: 0.5 },
  strike: { textDecorationLine: 'line-through' },
  rowCenter: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  listContent: { width: '100%', maxWidth: MAX_WIDTH, alignSelf: 'center', paddingHorizontal: 16, paddingBottom: 32 },
  top: { gap: 14, paddingBottom: 6 },
  addBar: {
    flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 54, paddingLeft: 16, paddingRight: 7,
    borderRadius: radius.pill, borderWidth: 1.5, borderColor: colors.lineStrong, backgroundColor: colors.surface,
  },
  addBarPressed: { borderColor: colors.green },
  addIcon: { width: 40, height: 40, borderRadius: 20, backgroundColor: colors.green, alignItems: 'center', justifyContent: 'center' },
  storesCard: { gap: 10 },
  verdict: { backgroundColor: colors.greenSoft, borderRadius: radius.md, padding: 12, gap: 2 },
  storeRows: { marginTop: 2 },
  storeRow: { flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 40 },
  storeRowLine: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line },
  badge: { backgroundColor: colors.green, borderRadius: radius.pill, paddingHorizontal: 8, paddingVertical: 2 },
  amount: { minWidth: 78, textAlign: 'right', fontVariant: ['tabular-nums'] },
  dot: { width: 10, height: 10, borderRadius: 5 },
  storeHeader: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingTop: 18, paddingBottom: 8, paddingHorizontal: 4 },
  item: { backgroundColor: colors.surface, borderLeftWidth: 1, borderRightWidth: 1, borderColor: colors.line, paddingVertical: 6, paddingRight: 8 },
  itemFirst: { borderTopWidth: 1, borderTopLeftRadius: radius.lg, borderTopRightRadius: radius.lg },
  itemLast: { borderBottomWidth: 1, borderBottomLeftRadius: radius.lg, borderBottomRightRadius: radius.lg },
  itemLine: { borderTopWidth: StyleSheet.hairlineWidth },
  itemRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  right: { alignItems: 'flex-end', gap: 2 },
  stepper: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  qty: { minWidth: 22, textAlign: 'center', fontVariant: ['tabular-nums'] },
  suggestion: {
    flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: colors.greenSoft,
    borderRadius: radius.md, paddingVertical: 8, paddingLeft: 10, paddingRight: 6, marginLeft: 44, marginBottom: 6,
  },
  empty: { alignItems: 'center', gap: 10, marginTop: 36, paddingHorizontal: 12 },
  emptyIcon: { width: 64, height: 64, borderRadius: 32, backgroundColor: colors.greenSoft, alignItems: 'center', justifyContent: 'center' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: 8, marginTop: 6 },
  sheetText: { paddingHorizontal: 4, paddingBottom: 8 },
  sheetButton: { marginTop: 16 },
  totalBar: { backgroundColor: colors.surface, borderTopWidth: 1, borderTopColor: colors.line, paddingVertical: 10 },
  totalRow: { flexDirection: 'row', alignItems: 'center', gap: 12, width: '100%', maxWidth: MAX_WIDTH, alignSelf: 'center', paddingHorizontal: 20 },
});
