/**
 * Inicio de la app: abre directamente la lista de la compra (la última que se
 * usó en este dispositivo, o la más reciente). El nombre de la lista es un
 * selector para cambiar de lista o crear otra; el menú (⋯) tiene renombrar,
 * vaciar, borrar, mis súpers, zona de precios y cerrar sesión.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { api } from '../../src/api/client';
import type { ShoppingListSummary } from '../../src/api/types';
import { useAuth } from '../../src/auth/AuthContext';
import { euros } from '../../src/compare/format';
import { ListView, StoresSheet } from '../../src/list/ListView';
import { useRegion } from '../../src/region/RegionContext';
import { useStores } from '../../src/region/StoresContext';
import { Button, Field, Icon, IconButton, Sheet, SheetItem, Spinner, T, colors } from '../../src/ui';
import { MAX_WIDTH } from '../../src/ui/tokens';

type Dialog = 'create' | 'rename' | 'empty' | 'delete' | 'switch' | 'menu' | 'stores' | 'zone' | null;

export default function HomeScreen() {
  const { user, logout } = useAuth();
  const router = useRouter();
  const qc = useQueryClient();
  const { lista } = useLocalSearchParams<{ lista?: string }>();
  const { province, setProvince, ready: regionReady } = useRegion();
  const { stores, chosen } = useStores();
  const storageKey = `stalvi.list.${user?.id}`;

  const [current, setCurrent] = useState<string | null>(lista ?? null);
  const [storedReady, setStoredReady] = useState(!!lista);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [name, setName] = useState('');

  useEffect(() => {
    if (lista) return;
    AsyncStorage.getItem(storageKey).then((v) => { if (v) setCurrent(v); })
      .finally(() => setStoredReady(true));
  }, [storageKey, lista]);
  const choose = (id: string) => {
    setCurrent(id);
    AsyncStorage.setItem(storageKey, id).catch(() => {});
  };

  const lists = useQuery({
    queryKey: ['lists', province],
    queryFn: () => api.getLists(province),
    enabled: regionReady,
  });
  const zones = useQuery({
    queryKey: ['catalogue-summary', ''],
    queryFn: () => api.getCatalogueSummary(),
    enabled: dialog === 'zone',
    staleTime: 60_000,
  });

  const all = lists.data ?? [];
  const active: ShoppingListSummary | undefined = all.find((l) => l.id === current) ?? all[0];

  const close = () => { setDialog(null); setName(''); };
  const invalidate = () => qc.invalidateQueries({ queryKey: ['lists'] });

  const createList = useMutation({
    mutationFn: (n: string) => api.createList(n),
    onSuccess: (l) => { invalidate(); choose(l.id); close(); },
  });
  const renameList = useMutation({
    mutationFn: (n: string) => api.renameList(active!.id, n),
    onSuccess: () => { invalidate(); close(); },
  });
  const emptyList = useMutation({
    mutationFn: () => api.emptyList(active!.id),
    onSuccess: () => { invalidate(); qc.invalidateQueries({ queryKey: ['list', active!.id] }); close(); },
  });
  const removeList = useMutation({
    mutationFn: () => api.deleteList(active!.id),
    onSuccess: () => { setCurrent(null); AsyncStorage.removeItem(storageKey).catch(() => {}); invalidate(); close(); },
  });
  const saving = createList.isPending || renameList.isPending;
  const submitName = () => {
    const n = name.trim();
    if (!n) return;
    if (dialog === 'rename') renameList.mutate(n); else createList.mutate(n);
  };
  const openCreate = () => { createList.reset(); setName(''); setDialog('create'); };

  if (lists.isLoading || !regionReady || !storedReady) {
    return <View style={styles.centerFill}><Spinner /></View>;
  }

  const header = (
    <View style={styles.header}>
      <Pressable accessibilityRole="button" accessibilityLabel="Cambiar de lista" style={styles.titleBtn}
        onPress={() => setDialog('switch')} disabled={!active}>
        <T variant="tiny" color={colors.muted} style={styles.kicker}>
          {user?.display_name ? `HOLA, ${user.display_name.toUpperCase()}` : 'TU LISTA'}
        </T>
        <View style={styles.titleRow}>
          <T variant="title" accessibilityRole="header" numberOfLines={1} style={styles.shrink}>
            {active?.name ?? 'Stalvi'}
          </T>
          {active && <Icon name="chevron-down" size={22} color={colors.muted} />}
        </View>
      </Pressable>
      <IconButton icon="more-horizontal" accessibilityLabel="Opciones de la lista" onPress={() => setDialog('menu')} />
    </View>
  );

  return (
    <SafeAreaView style={styles.root} edges={['top']}>
      {lists.isError ? (
        <View style={styles.centerFill}>
          <T accessibilityRole="alert">No se pudieron cargar las listas.</T>
          <Button kind="secondary" onPress={() => lists.refetch()}>Reintentar</Button>
        </View>
      ) : active ? (
        <ListView key={active.id} list={active} header={header} />
      ) : (
        <View style={styles.page}>
          {header}
          <View style={styles.centerFill}>
            <View style={styles.emptyIcon}><Icon name="list" size={30} color={colors.green} /></View>
            <T variant="heading">Aún no tienes listas</T>
            <T color={colors.muted} style={styles.center}>Crea una y apunta lo que compras cada semana.</T>
            <Button icon="plus" onPress={openCreate} accessibilityLabel="Crear lista">Crear lista</Button>
          </View>
        </View>
      )}

      {/* Cambiar de lista */}
      <Sheet visible={dialog === 'switch'} onClose={close} title="Tus listas">
        {all.map((l) => (
          <SheetItem key={l.id} icon="list" selected={l.id === active?.id}
            label={`${l.name}${l.item_count ? ` · ${euros(l.total)}` : ''}`}
            accessibilityLabel={l.name}
            onPress={() => { choose(l.id); close(); }} />
        ))}
        <SheetItem icon="plus" label="Nueva lista" accessibilityLabel="Crear lista" onPress={openCreate} />
      </Sheet>

      {/* Menú */}
      <Sheet visible={dialog === 'menu'} onClose={close}>
        {active && (
          <>
            <SheetItem icon="edit-2" label="Renombrar" onPress={() => { renameList.reset(); setName(active.name); setDialog('rename'); }} />
            <SheetItem icon="rotate-ccw" label="Vaciar lista" disabled={active.item_count === 0}
              onPress={() => { emptyList.reset(); setDialog('empty'); }} />
            <SheetItem icon="trash-2" label="Borrar lista" danger onPress={() => { removeList.reset(); setDialog('delete'); }} />
          </>
        )}
        <View style={styles.sep} />
        <SheetItem icon="shopping-cart" label={chosen ? `Mis súpers (${stores.length})` : 'Elegir mis súpers'}
          onPress={() => setDialog('stores')} />
        <SheetItem icon="map-pin" label={`Zona de precios: ${province === '03' ? 'Alicante' : province ? `provincia ${province}` : 'toda España'}`}
          onPress={() => setDialog('zone')} />
        <SheetItem icon="database" label="Catálogo (avanzado)" accessibilityLabel="Abrir backoffice"
          onPress={() => { close(); router.push('/(app)/backoffice'); }} />
        <SheetItem icon="log-out" label="Cerrar sesión" onPress={() => { close(); logout(); }} />
      </Sheet>

      <StoresSheet key={String(dialog === 'stores')} visible={dialog === 'stores'} onClose={close} />

      <Sheet visible={dialog === 'zone'} onClose={close} title="Zona de precios">
        <T variant="small" color={colors.muted} style={styles.sheetText}>
          Los súpers online cambian algún precio según la zona. Elige la tuya.
        </T>
        {zones.isLoading && <Spinner />}
        {(zones.data?.provinces ?? []).map((p) => (
          <SheetItem key={p.code} icon="map-pin" label={p.name} selected={p.code === province}
            onPress={() => { setProvince(p.code); close(); }} />
        ))}
      </Sheet>

      {/* Crear o renombrar */}
      <Sheet visible={dialog === 'create' || dialog === 'rename'} onClose={close}
        title={dialog === 'rename' ? 'Renombrar lista' : 'Nueva lista'}>
        <Field label="Nombre de la lista" value={name} onChangeText={setName} autoFocus
          placeholder="Compra de la semana" onSubmitEditing={submitName} />
        {(createList.isError || renameList.isError) && (
          <T variant="small" color={colors.red} accessibilityRole="alert" style={styles.error}>
            No se pudo guardar la lista. Inténtalo de nuevo.
          </T>
        )}
        <View style={styles.actions}>
          <Button kind="secondary" onPress={close}>Cancelar</Button>
          <Button onPress={submitName} disabled={!name.trim() || saving} loading={saving}
            accessibilityLabel={dialog === 'rename' ? 'Guardar' : 'Crear'}>
            {dialog === 'rename' ? 'Guardar' : 'Crear'}
          </Button>
        </View>
      </Sheet>

      <Sheet visible={dialog === 'empty'} onClose={close} title="Vaciar lista">
        <T style={styles.sheetText}>{`Se quitarán todos los productos de «${active?.name}».`}</T>
        {emptyList.isError && <T variant="small" color={colors.red} accessibilityRole="alert">No se pudo vaciar. Inténtalo de nuevo.</T>}
        <View style={styles.actions}>
          <Button kind="secondary" onPress={close}>Cancelar</Button>
          <Button onPress={() => emptyList.mutate()} loading={emptyList.isPending}>Vaciar</Button>
        </View>
      </Sheet>

      <Sheet visible={dialog === 'delete'} onClose={close} title="Borrar lista">
        <T style={styles.sheetText}>{`¿Seguro que quieres borrar «${active?.name}»? Se perderán sus productos.`}</T>
        {removeList.isError && <T variant="small" color={colors.red} accessibilityRole="alert">No se pudo borrar la lista. Inténtalo de nuevo.</T>}
        <View style={styles.actions}>
          <Button kind="secondary" onPress={close}>Cancelar</Button>
          <Button onPress={() => removeList.mutate()} loading={removeList.isPending}
            style={{ backgroundColor: colors.red, borderColor: colors.red }}>Borrar</Button>
        </View>
      </Sheet>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  page: { flex: 1, width: '100%', maxWidth: MAX_WIDTH, alignSelf: 'center', paddingHorizontal: 16 },
  centerFill: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 12, padding: 24 },
  center: { textAlign: 'center' },
  header: { flexDirection: 'row', alignItems: 'center', paddingTop: 12 },
  titleBtn: { flex: 1, minWidth: 0 },
  kicker: { letterSpacing: 0.8 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  shrink: { flexShrink: 1 },
  emptyIcon: { width: 64, height: 64, borderRadius: 32, backgroundColor: colors.greenSoft, alignItems: 'center', justifyContent: 'center' },
  sep: { height: 1, backgroundColor: colors.line, marginVertical: 6 },
  sheetText: { paddingHorizontal: 4, paddingBottom: 8 },
  error: { marginTop: 8 },
  actions: { flexDirection: 'row', justifyContent: 'flex-end', gap: 10, marginTop: 18 },
});
