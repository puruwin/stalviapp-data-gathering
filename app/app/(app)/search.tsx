/**
 * Buscador unificado entre cadenas (F8), rediseñado para la beta.
 *
 * Arriba, lo más barato por €/kg-l-ud entre los resultados más relevantes
 * («leche entera» sin pensar en marcas). Los resultados igual de relevantes
 * van del más barato al más caro (src/search/rank.ts). Debajo, cada producto con una fila por súper, la más
 * barata marcada, y sus equivalentes de otras marcas plegados. Con «mis
 * súpers» elegidos solo se enseñan esos (con opción de ver todos).
 *
 * Con `pairWith` la pantalla sirve para emparejar: el usuario marca qué
 * producto de otra cadena «es el mismo» o «sirve de sustituto» del de su lista.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { FlatList, Image, Pressable, StyleSheet, TextInput, View } from 'react-native';

import { api } from '../../src/api/client';
import type { FeedbackVerdict, Offer, UnifiedResult } from '../../src/api/types';
import { safeURL } from '../../src/backoffice/format';
import { chainColor, chainName, euros, unitPrice } from '../../src/compare/format';
import { STARTER_QUERIES } from '../../src/list/ListView';
import { useRegion } from '../../src/region/RegionContext';
import { useStores } from '../../src/region/StoresContext';
import { mostRelevant, rankWithinTiers } from '../../src/search/rank';
import { Button, Card, Icon, IconButton, Pill, Spinner, T, Toast, colors, radius, type } from '../../src/ui';
import { MAX_WIDTH } from '../../src/ui/tokens';

export default function SearchScreen() {
  const { listId, q, pairWith, pairName, pairChain } = useLocalSearchParams<{
    listId: string; listName?: string; q?: string; pairWith?: string; pairName?: string; pairChain?: string;
  }>();
  const qc = useQueryClient();
  const { province, ready: regionReady } = useRegion();
  const { stores, chosen } = useStores();
  const router = useRouter();

  // Al emparejar se busca el nombre sin el formato: "Queso curado 250 g" → "Queso curado".
  const initial = q ?? withoutSize(pairName ?? '');
  const [query, setQuery] = useState(initial);
  const [debounced, setDebounced] = useState(initial);
  const [toast, setToast] = useState<string | null>(null);
  const [added, setAdded] = useState<Record<string, number>>({});
  const [allStores, setAllStores] = useState(false);

  // Debounce de 350 ms para no embeber en cada pulsación.
  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 350);
    return () => clearTimeout(t);
  }, [query]);

  const results = useQuery({
    queryKey: ['search-unified', debounced, province],
    queryFn: () => api.searchUnified(debounced, 20, province),
    enabled: regionReady && debounced.length > 0,
  });

  const refreshList = () => {
    qc.invalidateQueries({ queryKey: ['list', listId] });
    qc.invalidateQueries({ queryKey: ['lists'] });
  };

  const add = useMutation({
    mutationFn: (offer: Offer) => api.addItem(listId, offer.id, 1),
    onSuccess: (_d, offer) => {
      refreshList();
      setAdded((a) => ({ ...a, [offer.id]: (a[offer.id] ?? 0) + 1 }));
      setToast(`Añadido: ${offer.name}`);
    },
    onError: () => setToast('No se pudo añadir el producto'),
  });
  const pair = useMutation({
    mutationFn: ({ offer, verdict }: { offer: Offer; verdict: FeedbackVerdict }) =>
      api.matchFeedback(pairWith!, offer.id, verdict),
    onSuccess: () => { refreshList(); router.back(); },
    onError: () => setToast('No se pudo guardar. Inténtalo de nuevo.'),
  });

  // Filtra por mis súpers (y, al emparejar, quita la cadena del producto de la lista).
  const filterOn = chosen && !allStores && !pairWith;
  const data = useMemo(() => {
    const keep = (o: { supermarket: string }) =>
      (!filterOn || stores.includes(o.supermarket)) && (!pairWith || o.supermarket !== pairChain);
    const kept = (results.data ?? [])
      .map((r) => ({ ...r, chains: r.chains.filter(keep), equivalents: r.equivalents.filter(keep) }))
      .filter((r) => r.chains.length > 0 || r.equivalents.length > 0);
    // Sin cadenas quitadas el orden del API ya vale; con filtro, el más barato puede ser otro.
    return filterOn || pairWith ? rankWithinTiers(kept) : kept;
  }, [results.data, filterOn, stores, pairWith, pairChain]);
  const hidden = (results.data?.length ?? 0) - data.length;
  const best = useMemo(() => (pairWith ? null : cheapestOf(mostRelevant(data))), [data, pairWith]);

  const busy = add.isPending || pair.isPending;
  const renderItem = ({ item }: { item: UnifiedResult }) => (
    <ResultCard result={item} pairWith={pairWith} busy={busy} added={added}
      onAdd={(o) => add.mutate(o)} onPair={(o, v) => pair.mutate({ offer: o, verdict: v })} />
  );

  return (
    <View style={styles.container}>
      <Stack.Screen options={{ title: pairWith ? 'Buscar en otros súpers' : 'Añadir productos' }} />
      <View style={styles.top}>
        {pairWith && (
          <Card tone="amber" style={styles.pairHint}>
            <T variant="small">
              {`¿Cuál de estos es «${pairName}» en otro súper? Pulsa «Es el mismo» si es el mismo artículo `}
              {'(misma marca, cualquier tamaño) o «Sustituto» si es otra marca que te vale igual.'}
            </T>
          </Card>
        )}
        <View style={styles.searchBox}>
          <Icon name="search" size={20} color={colors.muted} />
          <TextInput
            accessibilityLabel="Buscar productos"
            placeholder="¿Qué necesitas? Ej.: leche entera"
            placeholderTextColor={colors.faint}
            value={query}
            onChangeText={setQuery}
            autoFocus
            autoCorrect={false}
            returnKeyType="search"
            style={[type.body, styles.searchInput]}
          />
          {query.length > 0 && <IconButton icon="x" size={18} accessibilityLabel="Borrar búsqueda" onPress={() => setQuery('')} />}
        </View>
        {chosen && !pairWith && debounced.length > 0 && (
          <Pressable accessibilityRole="button" onPress={() => setAllStores((v) => !v)} hitSlop={6}>
            <T variant="small" color={colors.muted}>
              {allStores ? 'Mostrando todos los súpers · ' : 'Solo tus súpers · '}
              <T variant="small" color={colors.green} style={styles.bold}>{allStores ? 'ver solo los míos' : 'ver todos'}</T>
            </T>
          </Pressable>
        )}
      </View>

      {debounced.length === 0 ? (
        <View style={styles.starter}>
          <T variant="small" color={colors.muted}>Escribe lo que compras, sin marca. Prueba con:</T>
          <View style={styles.chips}>
            {STARTER_QUERIES.map((s) => <Pill key={s} onPress={() => setQuery(s)}>{s}</Pill>)}
          </View>
        </View>
      ) : results.isLoading ? (
        <Spinner style={styles.spinner} />
      ) : results.isError ? (
        <View style={styles.starter}>
          <T accessibilityRole="alert">Error al buscar. Inténtalo de nuevo.</T>
          <Button kind="secondary" onPress={() => results.refetch()}>Reintentar búsqueda</Button>
        </View>
      ) : (
        <FlatList
          data={data}
          keyExtractor={(r) => r.id}
          renderItem={renderItem}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={styles.listContent}
          ListHeaderComponent={best ? (
            <Card tone="green" style={styles.best}>
              <T variant="tiny" color={colors.greenInk} style={styles.kicker}>{`LO MÁS BARATO PARA «${debounced.toUpperCase()}»`}</T>
              <View style={styles.bestRow}>
                <View style={styles.flex}>
                  <T variant="bodyStrong" numberOfLines={2}>{best.name}</T>
                  <View style={styles.chainLine}>
                    <View style={[styles.dot, { backgroundColor: chainColor(best.supermarket) }]} />
                    <T variant="small" color={colors.muted}>
                      {[chainName(best.supermarket), best.size, unitPrice(best)].filter(Boolean).join(' · ')}
                    </T>
                  </View>
                </View>
                <T variant="title">{euros(best.price)}</T>
              </View>
              <AddButton offer={best} added={added[best.id]} busy={busy} onAdd={() => add.mutate(best)} primary />
            </Card>
          ) : null}
          ListEmptyComponent={
            <View style={styles.starter}>
              <T color={colors.muted} style={styles.center}>
                {hidden > 0 ? `Nada en tus súpers para «${debounced}».` : `Sin resultados para «${debounced}».`}
              </T>
              {hidden > 0 && <Button kind="secondary" onPress={() => setAllStores(true)}>Ver todos los súpers</Button>}
            </View>
          }
        />
      )}

      <Toast message={toast} onDismiss={() => setToast(null)}
        action={pairWith ? undefined : { label: 'Ver lista', onPress: () => router.back() }} />
    </View>
  );
}

const SIZE = /\b\d+(?:[.,]\d+)?\s*(?:x\s*\d+(?:[.,]\d+)?\s*)?(?:kg|gr?|l|ml|cl|uds?|u|unidades)\b\.?/gi;
const withoutSize = (name: string) => name.replace(SIZE, '').replace(/\s+/g, ' ').trim();

/** La oferta más barata por €/base entre todos los resultados, en la base más común. */
function cheapestOf(results: UnifiedResult[]): Offer | null {
  const offers = results.flatMap((r) => [...r.chains.flatMap((c) => c.offers), ...r.equivalents])
    .filter((o) => o.unit_price != null && o.unit_price_label && o.price != null);
  if (offers.length < 2) return null;
  const count: Record<string, number> = {};
  offers.forEach((o) => { count[o.unit_price_label!] = (count[o.unit_price_label!] ?? 0) + 1; });
  const label = Object.entries(count).sort((a, b) => b[1] - a[1])[0][0];
  return offers.filter((o) => o.unit_price_label === label)
    .reduce((a, b) => (b.unit_price! < a.unit_price! ? b : a));
}

function AddButton({ offer, added, busy, onAdd, primary }: {
  offer: Offer; added?: number; busy: boolean; onAdd: () => void; primary?: boolean;
}) {
  return (
    <Button small={!primary} kind={added ? 'soft' : primary ? 'primary' : 'secondary'}
      icon={added ? 'check' : 'plus'} disabled={busy} onPress={onAdd}
      accessibilityLabel={`Añadir ${offer.name} de ${chainName(offer.supermarket)}`}>
      {added ? (added > 1 ? `Añadido ×${added}` : 'Añadido') : 'Añadir'}
    </Button>
  );
}

/**
 * Foto del producto enlazada desde la web de la cadena. Si falta, no es una
 * URL http(s) o no carga (404, bloqueo de hotlinking), se ve el icono gris en
 * vez de un hueco vacío.
 */
function Thumb({ url }: { url: string | null }) {
  const [failed, setFailed] = useState(false);
  const src = safeURL(url);
  useEffect(() => setFailed(false), [src]);
  if (!src || failed) {
    return (
      <View style={[styles.thumb, styles.thumbEmpty]} testID="thumb-placeholder">
        <Icon name="shopping-bag" size={20} color={colors.faint} />
      </View>
    );
  }
  // Marco blanco: las fotos de las cadenas vienen sobre blanco y con margen.
  return (
    <View style={[styles.thumb, styles.thumbPhoto]}>
      <Image source={{ uri: src }} style={styles.thumbImage} resizeMode="contain"
        accessibilityIgnoresInvertColors onError={() => setFailed(true)} testID="thumb-image" />
    </View>
  );
}

function ResultCard({ result, pairWith, busy, added, onAdd, onPair }: {
  result: UnifiedResult; pairWith?: string; busy: boolean; added: Record<string, number>;
  onAdd: (offer: Offer) => void; onPair: (offer: Offer, verdict: FeedbackVerdict) => void;
}) {
  const [showEquivalents, setShowEquivalents] = useState(false);
  const cheapestEq = result.equivalents[0];
  return (
    <View style={styles.card} accessibilityLabel={`Resultado ${result.name}`}>
      <View style={styles.cardHeader}>
        <Thumb url={result.image_url} />
        <View style={styles.flex}>
          <T variant="bodyStrong">{result.name}</T>
          {!!result.brand && <T variant="small" color={colors.muted}>{result.brand}</T>}
        </View>
      </View>
      {result.chains.map((chain, i) => (
        <ChainRow key={chain.supermarket} offers={chain.offers.filter((o) => o.id !== pairWith)}
          cheapest={i === 0 && result.chains.length > 1} pairWith={pairWith} busy={busy} added={added}
          onAdd={onAdd} onPair={onPair} />
      ))}
      {cheapestEq && (
        <Pressable accessibilityRole="button" onPress={() => setShowEquivalents((v) => !v)} style={styles.eqToggle}>
          <Icon name={showEquivalents ? 'chevron-up' : 'chevron-down'} size={18} color={colors.green} />
          <T variant="small" color={colors.green} style={styles.bold}>
            {`${result.equivalents.length === 1 ? 'Otra marca parecida' : `${result.equivalents.length} marcas parecidas`}`}
            {unitPrice(cheapestEq) ? ` desde ${unitPrice(cheapestEq)}` : ''}
          </T>
        </Pressable>
      )}
      {showEquivalents && result.equivalents.map((offer) => (
        <ChainRow key={offer.id} offers={offer.id === pairWith ? [] : [offer]} equivalent
          pairWith={pairWith} busy={busy} added={added} onAdd={onAdd} onPair={onPair} />
      ))}
    </View>
  );
}

/** Una cadena: la oferta elegida (por defecto la de menor €/kg-l) y sus formatos. */
function ChainRow({ offers, equivalent = false, cheapest = false, pairWith, busy, added, onAdd, onPair }: {
  offers: Offer[]; equivalent?: boolean; cheapest?: boolean; pairWith?: string; busy: boolean;
  added: Record<string, number>; onAdd: (offer: Offer) => void; onPair: (offer: Offer, verdict: FeedbackVerdict) => void;
}) {
  const [selected, setSelected] = useState(0);
  if (offers.length === 0) return null;
  const offer = offers[Math.min(selected, offers.length - 1)];
  const chain = chainName(offer.supermarket);
  return (
    <View style={styles.chainRow}>
      <View style={styles.flex}>
        <View style={styles.chainLine}>
          <View style={[styles.dot, { backgroundColor: chainColor(offer.supermarket) }]} />
          <T variant="small" style={styles.bold}>{chain}</T>
          {cheapest && <View style={styles.tag}><T variant="tiny" color={colors.greenInk} style={styles.bold}>más barato</T></View>}
        </View>
        {(equivalent || offer.name !== offers[0].name) && <T variant="small" numberOfLines={2}>{offer.name}</T>}
        <T variant="small" color={colors.muted}>
          <T variant="small" style={styles.bold}>{euros(offer.price)}</T>
          {[offer.size, unitPrice(offer)].filter(Boolean).map((x) => `  ·  ${x}`).join('')}
        </T>
        {offers.length > 1 && (
          <View style={styles.formats} accessibilityLabel={`Formatos en ${chain}`}>
            {offers.map((o, i) => (
              <Pill key={o.id} selected={o.id === offer.id} onPress={() => setSelected(i)}
                accessibilityLabel={`Formato ${o.size ?? o.name} en ${chain}`}>
                {o.size ?? euros(o.price)}
              </Pill>
            ))}
          </View>
        )}
      </View>
      {pairWith ? (
        <View style={styles.pairButtons}>
          <Button small kind="soft" disabled={busy} onPress={() => onPair(offer, 'identico')}
            accessibilityLabel={`Es el mismo: ${offer.name} (${chain})`}>Es el mismo</Button>
          <Button small kind="secondary" disabled={busy} onPress={() => onPair(offer, 'equivalente')}
            accessibilityLabel={`Sustituto: ${offer.name} (${chain})`}>Sustituto</Button>
        </View>
      ) : (
        <AddButton offer={offer} added={added[offer.id]} busy={busy} onAdd={() => onAdd(offer)} />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.bg },
  flex: { flex: 1, minWidth: 0 },
  bold: { fontWeight: '700' },
  center: { textAlign: 'center' },
  kicker: { letterSpacing: 0.6 },
  top: { width: '100%', maxWidth: MAX_WIDTH, alignSelf: 'center', paddingHorizontal: 16, paddingTop: 8, paddingBottom: 10, gap: 10 },
  pairHint: { padding: 12 },
  searchBox: {
    flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 54, paddingLeft: 16, paddingRight: 4,
    borderRadius: radius.pill, borderWidth: 1.5, borderColor: colors.green, backgroundColor: colors.surface,
  },
  searchInput: { flex: 1, minWidth: 0, paddingVertical: 12, color: colors.ink, outlineStyle: 'none' } as object,
  starter: { width: '100%', maxWidth: MAX_WIDTH, alignSelf: 'center', paddingHorizontal: 16, paddingTop: 16, gap: 12, alignItems: 'flex-start' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  spinner: { marginTop: 48 },
  listContent: { width: '100%', maxWidth: MAX_WIDTH, alignSelf: 'center', paddingHorizontal: 16, paddingBottom: 96, gap: 12 },
  best: { gap: 10 },
  bestRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  card: { backgroundColor: colors.surface, borderRadius: radius.lg, borderWidth: 1, borderColor: colors.line, padding: 14, gap: 4 },
  cardHeader: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 4 },
  thumb: { width: 56, height: 56, borderRadius: radius.sm, overflow: 'hidden' },
  thumbPhoto: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line, padding: 2 },
  thumbImage: { width: '100%', height: '100%' },
  thumbEmpty: { backgroundColor: colors.surfaceAlt, alignItems: 'center', justifyContent: 'center' },
  chainRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 8, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line },
  chainLine: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  dot: { width: 10, height: 10, borderRadius: 5 },
  tag: { backgroundColor: colors.greenSoft, borderRadius: radius.pill, paddingHorizontal: 8, paddingVertical: 1 },
  formats: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 6 },
  pairButtons: { gap: 6 },
  eqToggle: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingTop: 8, minHeight: 36 },
});
