/**
 * Portada pública (F9, rediseñada para la beta). El gancho es una pregunta que
 * cualquiera se hace: ¿en qué súper me sale más barata la compra? Se responde
 * con una cesta de básicos real, entera en cada súper (sin proponer repartirla
 * entre varios, que obligaría a desplazarse). Nada inventado: si el API no
 * responde, se enseña el texto y los botones sin cifras.
 */
import { useQuery } from '@tanstack/react-query';
import { useRouter } from 'expo-router';
import { ScrollView, StyleSheet, View } from 'react-native';

import { api } from '../api/client';
import type { PublicBasket } from '../api/types';
import { chainColor, chainName, euros, pricesDate } from '../compare/format';
import { Button, Card, Icon, Spinner, T, colors, radius, type IconName } from '../ui';

const STEPS: { icon: IconName; title: string; text: string }[] = [
  { icon: 'edit-3', title: 'Apunta tu compra', text: '«Leche entera», «huevos»… sin elegir marca.' },
  { icon: 'bar-chart-2', title: 'Compara tus súpers', text: 'Cuánto te cuesta la lista entera en cada uno.' },
  { icon: 'check-circle', title: 'Compra en uno', text: 'Sin cruzar el pueblo por un paquete de arroz.' },
];

/**
 * Qué comparar: no todos los súpers tienen todos los básicos (Aldi sin arroz
 * redondo, Dia sin huevos…). Se busca el grupo de súpers y de básicos que
 * todos tienen que deja comparar más (súpers × básicos; al menos 2 súpers y 3
 * básicos), y se suma cada súper sobre esos mismos básicos.
 */
export function comparable(data: PublicBasket) {
  const markets = data.totals.map((t) => t.supermarket);
  let best: { markets: string[]; keys: string[] } | null = null;
  for (let mask = 1; mask < 1 << markets.length; mask++) {
    const chosen = markets.filter((_, i) => mask & (1 << i));
    if (chosen.length < 2) continue;
    const keys = data.items.filter((it) => chosen.every((m) => it.offers[m])).map((it) => it.key);
    if (keys.length < 3) continue;
    const score = chosen.length * keys.length;
    if (!best || score > best.markets.length * best.keys.length) best = { markets: chosen, keys };
  }
  if (!best) return null;
  const { keys } = best;
  const rows = best.markets.map((m) => ({
    supermarket: m,
    total: data.items.filter((it) => keys.includes(it.key)).reduce((sum, it) => sum + it.offers[m].cost, 0),
  })).sort((a, b) => a.total - b.total);
  return {
    rows,
    items: data.items.filter((it) => keys.includes(it.key)),
    left: markets.filter((m) => !best!.markets.includes(m)),
  };
}

export function Landing({ invite }: { invite?: string }) {
  const router = useRouter();
  const basket = useQuery({ queryKey: ['public-basket'], queryFn: () => api.publicBasket('03') });
  // Sin ningún precio (API caída o catálogo vacío) no se enseña una tabla de rayas.
  const data = basket.data?.items.some((i) => i.cheapest) ? basket.data : undefined;
  const cmp = data ? comparable(data) : null;
  const complete = cmp?.rows ?? [];
  const cheapest = complete[0];
  const dearest = complete[complete.length - 1];
  const gap = cheapest && dearest ? dearest.total - cheapest.total : 0;
  const date = pricesDate(data?.oldest_prices);

  const goLogin = (mode: 'login' | 'register') =>
    router.push({ pathname: '/login', params: { modo: mode, ...(invite ? { invitacion: invite } : {}) } });

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.page}>
      <View style={styles.topBar}>
        <View style={styles.brand}>
          <View style={styles.logo}><Icon name="shopping-bag" size={18} color="#fff" /></View>
          <T variant="heading">Stalvi</T>
        </View>
        <Button kind="ghost" small onPress={() => goLogin('login')} accessibilityLabel="Ya tengo cuenta">Entrar</Button>
      </View>

      <View style={styles.hero}>
        <T variant="tiny" color={colors.green} style={styles.kicker}>BENIDORM · LA NUCÍA · BETA PRIVADA</T>
        <T variant="display" accessibilityRole="header">¿En qué súper te sale más barata la compra?</T>
        <T color={colors.muted}>
          Apunta lo que compras y Stalvi te dice cuánto te cuesta en Mercadona, Consum, Aldi, Dia,
          Masymas e Hiperber. Tú eliges a cuáles vas.
        </T>
        <Button onPress={() => goLogin('register')} accessibilityLabel="Tengo una invitación" full icon="arrow-right">
          Tengo una invitación
        </Button>
      </View>

      <Card style={styles.card}>
        <T variant="tiny" color={colors.muted} style={styles.kicker}>LA MISMA CESTA, HOY</T>
        {basket.isLoading && <Spinner style={styles.spinner} />}
        {!basket.isLoading && !data && <T color={colors.muted}>No se pudieron cargar los precios de hoy.</T>}
        {data && !cmp && <T color={colors.muted}>Hoy no hay datos suficientes para comparar.</T>}
        {data && cmp && (
          <>
            {cheapest && gap >= 0.1 && (
              <T variant="title" accessibilityLabel="Diferencia de la cesta">
                {`${euros(gap)} de diferencia `}
                <T variant="title" color={colors.muted}>{`en solo ${cmp.items.length} básicos`}</T>
              </T>
            )}
            <T variant="small" color={colors.muted}>
              {cmp.items.map((i) => `${i.label.toLowerCase()} (${i.amount_label})`).join(', ')}.
            </T>
            <View style={styles.bars}>
              {complete.map((t) => (
                <View key={t.supermarket} style={styles.barRow} accessibilityLabel={`${chainName(t.supermarket)}: ${euros(t.total)}`}>
                  <T variant="small" style={styles.barName} numberOfLines={1}>{chainName(t.supermarket)}</T>
                  <View style={styles.barTrack}>
                    <View style={[styles.bar, {
                      width: `${Math.max(20, (t.total / dearest.total) * 100)}%`,
                      backgroundColor: t === cheapest ? colors.green : chainColor(t.supermarket) + '55',
                    }]} />
                  </View>
                  <T variant={t === cheapest ? 'bodyStrong' : 'small'} style={styles.barAmount}>{euros(t.total)}</T>
                </View>
              ))}
            </View>
            {cmp.left.length > 0 && (
              <T variant="tiny" color={colors.muted}>
                {`${cmp.left.map(chainName).join(', ')}: no tienen todos estos básicos en su web.`}
              </T>
            )}
            <T variant="tiny" color={colors.muted}>
              {`Lo más barato por kilo o litro de cada súper (casi siempre su marca blanca), con el precio de su tienda online${date ? `, ${date}` : ''}. Se actualiza cada día.`}
            </T>
          </>
        )}
      </Card>

      <View style={styles.steps}>
        {STEPS.map((s) => (
          <View key={s.title} style={styles.step}>
            <View style={styles.stepIcon}><Icon name={s.icon} size={20} color={colors.green} /></View>
            <View style={styles.flex}>
              <T variant="bodyStrong">{s.title}</T>
              <T variant="small" color={colors.muted}>{s.text}</T>
            </View>
          </View>
        ))}
      </View>

      <T variant="tiny" color={colors.muted} style={styles.center}>
        Beta cerrada para amigos. Sin publicidad y sin vender datos.
      </T>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { backgroundColor: colors.bg },
  page: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: 20, paddingTop: 12, paddingBottom: 40, gap: 22 },
  flex: { flex: 1, minWidth: 0 },
  center: { textAlign: 'center' },
  kicker: { letterSpacing: 0.8, fontWeight: '700' },
  topBar: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  logo: { width: 32, height: 32, borderRadius: 10, backgroundColor: colors.green, alignItems: 'center', justifyContent: 'center' },
  hero: { gap: 14 },
  card: { gap: 10 },
  spinner: { marginVertical: 16 },
  bars: { gap: 8, marginTop: 4 },
  barRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  barName: { width: 84 },
  barTrack: { flex: 1, height: 12, borderRadius: radius.pill, backgroundColor: colors.surfaceAlt, overflow: 'hidden' },
  bar: { height: 12, borderRadius: radius.pill },
  barAmount: { width: 70, textAlign: 'right', fontVariant: ['tabular-nums'] },
  steps: { gap: 14 },
  step: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  stepIcon: { width: 44, height: 44, borderRadius: 22, backgroundColor: colors.greenSoft, alignItems: 'center', justifyContent: 'center' },
});
