/**
 * Detalle de una lista, repartida por supermercado (F8): items con cantidad
 * ajustable, marcar comprado, quitar, subtotal por súper y GASTO TOTAL con los
 * precios de la provincia elegida. Bajo cada item, la alternativa más barata
 * por €/kg-l-ud en otra cadena (idéntica o equivalente), con "Cambiar" y
 * "No es equivalente"; y "Buscar en otras cadenas" para emparejar a mano.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { SectionList, StyleSheet, View } from 'react-native';
import {
  ActivityIndicator,
  Button,
  Checkbox,
  Dialog,
  Divider,
  FAB,
  IconButton,
  Menu,
  Portal,
  Surface,
  Snackbar,
  Text,
  TextInput,
  useTheme,
} from 'react-native-paper';

import { api } from '../../../src/api/client';
import { contentMaxWidth } from '../../../src/components/Screen';
import { ProductRow } from '../../../src/components/ProductRow';
import { chainName, euros, offerSummary, pricesDate, unitPrice } from '../../../src/compare/format';
import { useRegion } from '../../../src/region/RegionContext';
import type { PlanItem } from '../../../src/api/types';

export default function ListDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const qc = useQueryClient();
  const router = useRouter();
  const theme = useTheme();

  const [menuOpen, setMenuOpen] = useState(false);
  const [renameName, setRenameName] = useState<string | null>(null);
  const [confirmEmpty, setConfirmEmpty] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const mutationError = () => setActionError('No se pudo guardar el cambio. Inténtalo de nuevo.');

  const { province, ready: regionReady } = useRegion();
  const list = useQuery({ queryKey: ['list', id], queryFn: () => api.getList(id) });
  // Items por súper, subtotales, total regional y sugerencias en una sola llamada.
  const plan = useQuery({
    queryKey: ['list', id, 'plan', province],
    queryFn: () => api.listPlan(id, province),
    enabled: regionReady,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['list', id] });
  };
  // Además del detalle, refresca el índice (nº items / total de la card).
  const refreshAll = () => {
    refresh();
    qc.invalidateQueries({ queryKey: ['lists'] });
  };

  const setQty = useMutation({
    mutationFn: ({ itemId, quantity }: { itemId: string; quantity: number }) =>
      api.updateItem(id, itemId, { quantity }),
    onSuccess: refreshAll,
    onError: mutationError,
  });
  const toggle = useMutation({
    mutationFn: ({ itemId, checked }: { itemId: string; checked: boolean }) =>
      api.updateItem(id, itemId, { checked }),
    onSuccess: refresh,
    onError: mutationError,
  });
  const remove = useMutation({
    mutationFn: (itemId: string) => api.deleteItem(id, itemId),
    onSuccess: refreshAll,
    onError: mutationError,
  });
  const swap = useMutation({
    mutationFn: ({ itemId, productId }: { itemId: string; productId: string }) =>
      api.swapItem(id, itemId, productId),
    onSuccess: refreshAll,
    onError: mutationError,
  });
  const reject = useMutation({
    mutationFn: ({ productId, otherId }: { productId: string; otherId: string }) =>
      api.matchFeedback(productId, otherId, 'distinto'),
    onSuccess: refresh,
    onError: mutationError,
  });
  const rename = useMutation({
    mutationFn: (name: string) => api.renameList(id, name),
    onSuccess: () => {
      refreshAll();
      setRenameName(null);
    },
    onError: mutationError,
  });
  const emptyList = useMutation({
    mutationFn: () => api.emptyList(id),
    onSuccess: () => {
      refreshAll();
      setConfirmEmpty(false);
    },
    onError: mutationError,
  });
  const removeList = useMutation({
    mutationFn: () => api.deleteList(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['lists'] });
      setConfirmDelete(false);
      router.dismissTo('/(app)');
    },
    onError: mutationError,
  });

  if (list.isLoading) {
    return <ActivityIndicator style={styles.center} size="large" />;
  }
  if (list.isError || !list.data) {
    return (
      <View style={styles.center}>
        <Text accessibilityRole="alert">No se pudo cargar la lista.</Text>
        <Button onPress={() => list.refetch()}>Reintentar</Button>
      </View>
    );
  }

  const updating = setQty.isPending || toggle.isPending || remove.isPending
    || swap.isPending || reject.isPending;
  const renderItem = ({ item }: { item: PlanItem }) => (
    <View>
      <ProductRow
        name={item.name}
        compactControls
        description={(
          <Text style={styles.itemDesc}>
            <Text style={[styles.price, { color: theme.colors.primary }]}>
              {euros(item.price)}
            </Text>
            {`  ·  ${item.quantity} ud`}
            {item.size ? `  ·  ${item.size}` : ''}
            {unitPrice(item) ? `  ·  ${unitPrice(item)}` : ''}
            {!item.available ? '  ·  sin precio en tu provincia' : ''}
          </Text>
        )}
        left={(
          <Checkbox.Android
            accessibilityLabel={`Comprado: ${item.name}`}
            aria-checked={item.checked}
            disabled={updating}
            status={item.checked ? 'checked' : 'unchecked'}
            onPress={() => toggle.mutate({ itemId: item.item_id, checked: !item.checked })}
          />
        )}
        controls={(
          <View style={styles.qtyRow}>
            <IconButton
              icon="minus"
              accessibilityLabel={`Reducir cantidad de ${item.name}`}
              size={18}
              mode="outlined"
              disabled={item.quantity <= 1 || updating}
              onPress={() =>
                setQty.mutate({ itemId: item.item_id, quantity: item.quantity - 1 })
              }
            />
            <Text style={styles.qty}>{item.quantity}</Text>
            <IconButton
              icon="plus"
              accessibilityLabel={`Aumentar cantidad de ${item.name}`}
              disabled={updating}
              size={18}
              mode="outlined"
              onPress={() =>
                setQty.mutate({ itemId: item.item_id, quantity: item.quantity + 1 })
              }
            />
            <IconButton
              icon="store-search-outline"
              accessibilityLabel={`Buscar ${item.name} en otras cadenas`}
              disabled={updating}
              size={18}
              onPress={() => goToPair(item)}
            />
            <IconButton icon="delete-outline" accessibilityLabel={`Quitar ${item.name}`} disabled={updating} size={18} onPress={() => remove.mutate(item.item_id)} />
          </View>
        )}
      />
      {item.suggestion && (
        <Surface style={[styles.suggestion, { backgroundColor: theme.colors.secondaryContainer }]} elevation={0}>
          <Text style={styles.suggestionText} accessibilityLabel={`Sugerencia para ${item.name}`}>
            <Text style={styles.price}>
              {item.suggestion.saving != null
                ? `Ahorras ${euros(item.suggestion.saving)} en ${chainName(item.suggestion.supermarket)}`
                // Envase de otro tamaño: el ahorro en euros no sería real, solo por kg/l/ud.
                : `${item.suggestion.unit_saving_pct} % más barato por ${(item.suggestion.compared_on ?? '').replace('€/', '')} en ${chainName(item.suggestion.supermarket)}`}
            </Text>
            {`  ${item.suggestion.name} · ${offerSummary(item.suggestion)}`}
            {item.suggestion.tier === 'equivalente' ? ' · equivalente' : ' · mismo producto'}
            {item.suggestion.confirmed ? ' (confirmado por usuarios)' : ''}
          </Text>
          <View style={styles.qtyRow}>
            <Button
              compact
              disabled={updating}
              accessibilityLabel={`Cambiar ${item.name} por ${item.suggestion.name}`}
              onPress={() => swap.mutate({ itemId: item.item_id, productId: item.suggestion!.id })}
            >
              Cambiar
            </Button>
            <Button
              compact
              disabled={updating}
              accessibilityLabel={`No es equivalente: ${item.suggestion.name}`}
              onPress={() => reject.mutate({ productId: item.product_id, otherId: item.suggestion!.id })}
            >
              No es equivalente
            </Button>
          </View>
        </Surface>
      )}
    </View>
  );

  const goToPair = (item: PlanItem) =>
    router.push({
      pathname: '/(app)/search',
      params: { listId: id, pairWith: item.product_id, pairName: item.name, pairChain: item.supermarket },
    });

  const goToSearch = () =>
    router.push({
      pathname: '/(app)/search',
      params: { listId: id, listName: list.data.name },
    });

  const isEmpty = list.data.items.length === 0;

  return (
    <View style={styles.container}>
      <Stack.Screen
        options={{
          title: list.data.name,
          headerRight: () => (
            <Menu
              visible={menuOpen}
              onDismiss={() => setMenuOpen(false)}
              anchor={
                <IconButton
                  icon="dots-vertical"
                  accessibilityLabel="Opciones de la lista"
                  iconColor="#fff"
                  onPress={() => setMenuOpen(true)}
                />
              }
            >
              <Menu.Item
                leadingIcon="pencil-outline"
                title="Renombrar"
                accessibilityLabel="Renombrar"
                onPress={() => {
                  setMenuOpen(false);
                  setRenameName(list.data.name);
                }}
              />
              <Menu.Item
                leadingIcon="notification-clear-all"
                title="Vaciar lista"
                accessibilityLabel="Vaciar lista"
                disabled={isEmpty}
                onPress={() => {
                  setMenuOpen(false);
                  setConfirmEmpty(true);
                }}
              />
              <Divider />
              <Menu.Item
                leadingIcon="delete-outline"
                title="Borrar lista"
                accessibilityLabel="Borrar lista"
                onPress={() => {
                  setMenuOpen(false);
                  setConfirmDelete(true);
                }}
              />
            </Menu>
          ),
        }}
      />
      <SectionList
        sections={(plan.data?.stores ?? []).map((store) => ({ ...store, data: store.items }))}
        keyExtractor={(i) => i.item_id}
        renderItem={renderItem}
        renderSectionHeader={({ section }) => (
          <View style={[styles.storeHeader, { borderBottomColor: theme.colors.outlineVariant }]}>
            <Text variant="titleMedium" accessibilityRole="header">{chainName(section.supermarket)}</Text>
            <Text variant="titleMedium" accessibilityLabel={`Subtotal ${chainName(section.supermarket)}`}>
              {euros(section.subtotal)}
            </Text>
          </View>
        )}
        ItemSeparatorComponent={Divider}
        ListHeaderComponent={plan.data && plan.data.stores.length > 0 ? (
          <Surface style={[styles.headline, { backgroundColor: theme.colors.primaryContainer }]} elevation={0}>
            {plan.data.potential_saving > 0 ? (
              <Text variant="titleLarge" style={styles.price} accessibilityLabel="Ahorro posible">
                {plan.data.split_store_count > 1
                  ? `Repartiendo entre ${plan.data.split_store_count} súpers ahorras ${euros(plan.data.potential_saving)}`
                  : `Cambiando de producto ahorras ${euros(plan.data.potential_saving)}`}
              </Text>
            ) : (
              <Text variant="titleMedium" style={styles.price}>Ya tienes lo más barato que conocemos</Text>
            )}
            <Text variant="bodySmall" style={styles.saving}>
              {[plan.data.potential_saving > 0 ? 'Acepta las sugerencias de cada producto con «Cambiar»' : null,
                pricesDate(plan.data.prices_as_of)].filter(Boolean).join(' · ')}
            </Text>
          </Surface>
        ) : null}
        stickySectionHeadersEnabled={false}
        contentContainerStyle={styles.listContent}
        ListEmptyComponent={
          plan.isLoading || !regionReady ? (
            <ActivityIndicator style={styles.empty} />
          ) : plan.isError ? (
            <View style={styles.empty}>
              <Text accessibilityRole="alert">No se pudieron cargar los productos.</Text>
              <Button onPress={() => plan.refetch()}>Reintentar</Button>
            </View>
          ) : (
            <Text style={styles.empty}>
              Lista vacía. Toca «Añadir productos» para buscar y añadir.
            </Text>
          )
        }
      />
      <FAB
        icon="magnify"
        label="Añadir productos"
        style={styles.fab}
        onPress={goToSearch}
      />
      <Surface
        style={[styles.totalBar, { borderTopColor: theme.colors.outlineVariant }]}
        elevation={2}
      >
        <View style={styles.totalRow}>
          <Text variant="titleMedium">Total estimado</Text>
          <Text
            accessibilityLabel="Total estimado de la lista"
            accessibilityLiveRegion="polite"
            variant="headlineSmall"
            style={[styles.totalValue, { color: theme.colors.primary }]}
          >
            {plan.isError ? 'No disponible' : plan.isLoading || !regionReady ? '…' : euros(plan.data?.total)}
          </Text>
        </View>
        {plan.isError && <Button onPress={() => plan.refetch()}>Reintentar total</Button>}
      </Surface>

      <Portal>
        <Dialog visible={renameName !== null} onDismiss={() => setRenameName(null)}>
          <Dialog.Title>Renombrar lista</Dialog.Title>
          <Dialog.Content>
            <TextInput
              label="Nombre"
              accessibilityLabel="Nombre de la lista"
              value={renameName ?? ''}
              onChangeText={setRenameName}
              mode="outlined"
              autoFocus
              onSubmitEditing={() => {
                const n = renameName?.trim();
                if (n) rename.mutate(n);
              }}
            />
          </Dialog.Content>
          <Dialog.Actions>
            <Button onPress={() => setRenameName(null)}>Cancelar</Button>
            <Button
              disabled={!renameName?.trim() || rename.isPending}
              loading={rename.isPending}
              onPress={() => rename.mutate((renameName ?? '').trim())}
            >
              Guardar
            </Button>
          </Dialog.Actions>
        </Dialog>

        <Dialog visible={confirmEmpty} onDismiss={() => setConfirmEmpty(false)}>
          <Dialog.Title>Vaciar lista</Dialog.Title>
          <Dialog.Content>
            <Text>Se quitarán todos los productos de «{list.data.name}».</Text>
          </Dialog.Content>
          <Dialog.Actions>
            <Button onPress={() => setConfirmEmpty(false)}>Cancelar</Button>
            <Button
              loading={emptyList.isPending}
              onPress={() => emptyList.mutate()}
            >
              Vaciar
            </Button>
          </Dialog.Actions>
        </Dialog>

        <Dialog visible={confirmDelete} onDismiss={() => setConfirmDelete(false)}>
          <Dialog.Title>Borrar lista</Dialog.Title>
          <Dialog.Content>
            <Text>
              ¿Seguro que quieres borrar «{list.data.name}»? Se perderán sus
              productos.
            </Text>
          </Dialog.Content>
          <Dialog.Actions>
            <Button onPress={() => setConfirmDelete(false)}>Cancelar</Button>
            <Button
              textColor={theme.colors.error}
              loading={removeList.isPending}
              onPress={() => removeList.mutate()}
            >
              Borrar
            </Button>
          </Dialog.Actions>
        </Dialog>
      </Portal>
      <Snackbar visible={!!actionError} onDismiss={() => setActionError(null)}>
        {actionError}
      </Snackbar>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center' },
  qtyRow: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  qty: { minWidth: 20, textAlign: 'center', fontVariant: ['tabular-nums'] },
  itemDesc: { marginTop: 2, opacity: 0.8 },
  price: { fontWeight: '700' },
  itemChecked: { opacity: 0.55 },
  empty: { textAlign: 'center', marginTop: 48, opacity: 0.6, paddingHorizontal: 24 },
  listContent: { ...contentMaxWidth, paddingVertical: 8, paddingBottom: 96 },
  fab: { position: 'absolute', right: 16, bottom: 80 },
  totalBar: {
    paddingVertical: 14,
    paddingHorizontal: 24,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
  totalValue: { fontWeight: 'bold', flexShrink: 0, marginLeft: 12 },
  totalRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  flex: { flex: 1, minWidth: 0 },
  saving: { opacity: 0.8 },
  headline: { borderRadius: 12, padding: 16, marginTop: 8, gap: 4 },
  suggestionText: { width: '100%' },
  storeHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingTop: 16,
    paddingBottom: 6,
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
  suggestion: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'flex-end',
    gap: 4,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 6,
    marginLeft: 40,
    marginBottom: 8,
  },
});
