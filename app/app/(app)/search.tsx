/**
 * Buscador unificado entre cadenas (F8). Cada resultado es un producto con una
 * fila por supermercado, de menor a mayor €/kg-l-ud, y aparte sus equivalentes
 * (marca blanca o sin marca del mismo tipo). Los formatos de una cadena
 * (Mercadona repite el nombre en cada uno) se eligen con un selector.
 *
 * Con `pairWith` la pantalla sirve para emparejar: el usuario marca qué
 * producto de otra cadena "es el mismo" o "sirve de sustituto" del de su lista.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { FlatList, StyleSheet, View } from 'react-native';
import {
  ActivityIndicator,
  Avatar,
  Button,
  Chip,
  Divider,
  IconButton,
  Searchbar,
  Snackbar,
  Text,
  useTheme,
} from 'react-native-paper';

import { RegionSelector } from '../../src/region/RegionSelector';
import { useRegion } from '../../src/region/RegionContext';
import { api } from '../../src/api/client';
import { contentMaxWidth } from '../../src/components/Screen';
import { chainName, offerSummary, unitPrice } from '../../src/compare/format';
import type { FeedbackVerdict, Offer, UnifiedResult } from '../../src/api/types';

export default function SearchScreen() {
  const { listId, listName, pairWith, pairName, pairChain } = useLocalSearchParams<{
    listId: string;
    listName?: string;
    pairWith?: string;
    pairName?: string;
    pairChain?: string;
  }>();
  const qc = useQueryClient();
  const { province, ready: regionReady } = useRegion();
  const router = useRouter();

  // Al emparejar se busca el nombre sin el formato: "Queso curado 250 g" → "Queso curado".
  const initial = withoutSize(pairName ?? '');
  const [query, setQuery] = useState(initial);
  const [debounced, setDebounced] = useState(initial);
  const [snack, setSnack] = useState<string | null>(null);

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
    onSuccess: (_data, offer) => {
      refreshList();
      setSnack(`Añadido: ${offer.name} (${chainName(offer.supermarket)})`);
    },
    onError: () => setSnack('No se pudo añadir el producto'),
  });

  const pair = useMutation({
    mutationFn: ({ offer, verdict }: { offer: Offer; verdict: FeedbackVerdict }) =>
      api.matchFeedback(pairWith!, offer.id, verdict),
    onSuccess: () => {
      refreshList();
      router.back();
    },
    onError: () => setSnack('No se pudo guardar. Inténtalo de nuevo.'),
  });

  const title = useMemo(() => {
    if (pairWith) return 'Buscar en otras cadenas';
    return listName ? `Añadir a "${listName}"` : 'Añadir a la lista';
  }, [listName, pairWith]);

  // Al emparejar solo interesan otras cadenas.
  const data = useMemo(() => {
    const rows = results.data ?? [];
    if (!pairWith) return rows;
    return rows
      .map((r) => ({
        ...r,
        chains: r.chains.filter((c) => c.supermarket !== pairChain),
        equivalents: r.equivalents.filter((o) => o.supermarket !== pairChain),
      }))
      .filter((r) => r.chains.length > 0 || r.equivalents.length > 0);
  }, [results.data, pairWith, pairChain]);

  const renderItem = ({ item }: { item: UnifiedResult }) => (
    <ResultCard
      result={item}
      pairWith={pairWith}
      busy={add.isPending || pair.isPending}
      onAdd={(offer) => add.mutate(offer)}
      onPair={(offer, verdict) => pair.mutate({ offer, verdict })}
    />
  );

  return (
    <View style={styles.container}>
      <Stack.Screen options={{ title }} />
      <View style={styles.searchWrap}>
        {pairWith ? (
          <Text style={styles.pairHint}>
            ¿Qué producto de otro súper es «{pairName}»? Marca «Es el mismo» si es el mismo
            artículo (misma marca, en cualquier tamaño) o «Sustituto» si es otra marca del
            mismo tipo. Lo usaremos para comparar precios en tu lista.
          </Text>
        ) : (
          <RegionSelector />
        )}
        <Searchbar
          placeholder="Buscar productos…"
          accessibilityLabel="Buscar productos"
          value={query}
          onChangeText={setQuery}
          autoFocus
          elevation={1}
        />
      </View>

      {debounced.length === 0 ? (
        <Text style={styles.hint}>Escribe para buscar (p. ej. «leche»).</Text>
      ) : results.isLoading ? (
        <ActivityIndicator style={styles.center} size="large" />
      ) : results.isError ? (
        <View style={styles.hint}>
          <Text accessibilityRole="alert">Error al buscar. Inténtalo de nuevo.</Text>
          <Button onPress={() => results.refetch()}>Reintentar búsqueda</Button>
        </View>
      ) : (
        <FlatList
          data={data}
          keyExtractor={(r) => r.id}
          renderItem={renderItem}
          ItemSeparatorComponent={Divider}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={styles.listContent}
          ListEmptyComponent={
            <Text style={styles.hint}>Sin resultados para «{debounced}».</Text>
          }
        />
      )}

      <Snackbar
        visible={!!snack}
        onDismiss={() => setSnack(null)}
        duration={2500}
        action={{ label: 'Ver lista', onPress: () => router.back() }}
      >
        {snack}
      </Snackbar>
    </View>
  );
}

const SIZE = /\b\d+(?:[.,]\d+)?\s*(?:x\s*\d+(?:[.,]\d+)?\s*)?(?:kg|gr?|l|ml|cl|uds?|u|unidades)\b\.?/gi;
const withoutSize = (name: string) => name.replace(SIZE, '').replace(/\s+/g, ' ').trim();

function ResultCard({ result, pairWith, busy, onAdd, onPair }: {
  result: UnifiedResult;
  pairWith?: string;
  busy: boolean;
  onAdd: (offer: Offer) => void;
  onPair: (offer: Offer, verdict: FeedbackVerdict) => void;
}) {
  const [showEquivalents, setShowEquivalents] = useState(false);
  const cheapest = result.equivalents[0];
  return (
    <View style={styles.card} accessibilityLabel={`Resultado ${result.name}`}>
      <View style={styles.cardHeader}>
        {result.image_url ? (
          <Avatar.Image size={44} source={{ uri: result.image_url }} />
        ) : (
          <Avatar.Icon size={44} icon="food" />
        )}
        <View style={styles.flex}>
          <Text variant="bodyLarge">{result.name}</Text>
          {!!result.brand && <Text style={styles.muted}>{result.brand}</Text>}
        </View>
      </View>
      {result.chains.map((chain) => (
        <ChainRow
          key={chain.supermarket}
          offers={chain.offers.filter((o) => o.id !== pairWith)}
          pairWith={pairWith}
          busy={busy}
          onAdd={onAdd}
          onPair={onPair}
        />
      ))}
      {cheapest && (
        <Button
          compact
          style={styles.left}
          icon={showEquivalents ? 'chevron-up' : 'chevron-down'}
          onPress={() => setShowEquivalents((v) => !v)}
        >
          {`${result.equivalents.length} ${result.equivalents.length === 1 ? 'equivalente' : 'equivalentes'}`}
          {unitPrice(cheapest) ? ` desde ${unitPrice(cheapest)}` : ''}
        </Button>
      )}
      {showEquivalents && result.equivalents.map((offer) => (
        <ChainRow
          key={offer.id}
          offers={offer.id === pairWith ? [] : [offer]}
          equivalent
          pairWith={pairWith}
          busy={busy}
          onAdd={onAdd}
          onPair={onPair}
        />
      ))}
    </View>
  );
}

/** Una cadena: la oferta elegida (por defecto la de menor €/kg-l) y sus formatos. */
function ChainRow({ offers, equivalent = false, pairWith, busy, onAdd, onPair }: {
  offers: Offer[];
  equivalent?: boolean;
  pairWith?: string;
  busy: boolean;
  onAdd: (offer: Offer) => void;
  onPair: (offer: Offer, verdict: FeedbackVerdict) => void;
}) {
  const theme = useTheme();
  const [selected, setSelected] = useState(0);
  if (offers.length === 0) return null;
  const offer = offers[Math.min(selected, offers.length - 1)];
  const chain = chainName(offer.supermarket);
  return (
    <View style={styles.chainRow}>
      <View style={styles.flex}>
        <Text>
          <Text style={[styles.chain, { color: theme.colors.primary }]}>{chain}</Text>
          {equivalent || offer.name !== offers[0].name ? `  ${offer.name}` : ''}
        </Text>
        <Text style={styles.muted}>{offerSummary(offer)}</Text>
        {offers.length > 1 && (
          <View style={styles.formats} accessibilityLabel={`Formatos en ${chain}`}>
            {offers.map((o, i) => (
              <Chip
                key={o.id}
                compact
                selected={o.id === offer.id}
                onPress={() => setSelected(i)}
                accessibilityLabel={`Formato ${o.size ?? o.name} en ${chain}`}
              >
                {o.size ?? `${o.price?.toFixed(2)} €`}
              </Chip>
            ))}
          </View>
        )}
      </View>
      {pairWith ? (
        <View style={styles.pairButtons}>
          <Button compact mode="outlined" disabled={busy} onPress={() => onPair(offer, 'identico')}
            accessibilityLabel={`Es el mismo: ${offer.name} (${chain})`}>
            Es el mismo
          </Button>
          <Button compact disabled={busy} onPress={() => onPair(offer, 'equivalente')}
            accessibilityLabel={`Sustituto: ${offer.name} (${chain})`}>
            Sustituto
          </Button>
        </View>
      ) : (
        <IconButton
          icon="plus-circle"
          accessibilityLabel={`Añadir ${offer.name} de ${chain}`}
          iconColor={theme.colors.primary}
          onPress={() => onAdd(offer)}
          disabled={busy}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  flex: { flex: 1, minWidth: 0 },
  searchWrap: { ...contentMaxWidth, paddingVertical: 12, gap: 8 },
  listContent: { ...contentMaxWidth, paddingVertical: 4 },
  card: { paddingVertical: 12, gap: 4 },
  cardHeader: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 4 },
  chainRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8, paddingLeft: 56 },
  chain: { fontWeight: '700' },
  formats: { flexDirection: 'row', flexWrap: 'wrap', gap: 4, marginTop: 4 },
  pairButtons: { flexDirection: 'row', gap: 4 },
  left: { alignSelf: 'flex-start', marginLeft: 48 },
  muted: { opacity: 0.7, marginTop: 2 },
  pairHint: { opacity: 0.8 },
  center: { marginTop: 48 },
  hint: { textAlign: 'center', marginTop: 32, opacity: 0.6, paddingHorizontal: 24 },
});
