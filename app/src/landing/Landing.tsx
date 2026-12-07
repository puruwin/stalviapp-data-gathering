/**
 * Portada pública (F9): una frase de valor y una cesta de básicos con precios
 * reales del día por cadena, antes del login. Nada inventado: si el API no
 * responde, se enseña la frase y los botones sin cifras.
 */
import MaterialCommunityIcons from '@expo/vector-icons/MaterialCommunityIcons';
import { useQuery } from '@tanstack/react-query';
import { useRouter } from 'expo-router';
import { ScrollView, StyleSheet, View } from 'react-native';
import { ActivityIndicator, Button, Divider, Surface, Text, useTheme } from 'react-native-paper';

import { api } from '../api/client';
import { chainName, euros, pricesDate } from '../compare/format';
import { contentMaxWidth } from '../components/Screen';

export function Landing({ invite }: { invite?: string }) {
  const theme = useTheme();
  const router = useRouter();
  const basket = useQuery({ queryKey: ['public-basket'], queryFn: () => api.publicBasket('03') });
  // Sin ningún precio (API caída o catálogo vacío) no se enseña una tabla de rayas.
  const data = basket.data?.items.some((i) => i.cheapest) ? basket.data : undefined;
  const complete = data?.totals.filter((t) => t.missing.length === 0) ?? [];
  const cheapestOne = complete[0];
  const date = pricesDate(data?.oldest_prices);

  const goLogin = (mode: 'login' | 'register') =>
    router.push({ pathname: '/login', params: { modo: mode, ...(invite ? { invitacion: invite } : {}) } });

  return (
    <ScrollView style={{ backgroundColor: theme.colors.background }}
      contentContainerStyle={[contentMaxWidth, styles.page]}>
      <View style={styles.brand}>
        <View style={[styles.logo, { backgroundColor: theme.colors.primaryContainer }]}>
          <MaterialCommunityIcons name="cart-outline" size={34} color={theme.colors.primary} />
        </View>
        <Text variant="headlineMedium" style={styles.bold}>Stalvi</Text>
      </View>
      <Text variant="headlineSmall" style={[styles.center, styles.bold]} accessibilityRole="header">
        Lo mismo, más barato
      </Text>
      <Text variant="bodyLarge" style={[styles.center, styles.lead]}>
        Haz tu lista y Stalvi te dice en qué súper sale más barata cada cosa: Mercadona, Consum,
        Hiperber, Masymas, Aldi y Dia, con precios de Benidorm y La Nucía.
      </Text>

      <Surface style={styles.card} elevation={1}>
        <Text variant="titleMedium" style={styles.bold}>Una cesta de básicos hoy</Text>
        {basket.isLoading && <ActivityIndicator style={styles.spinner} />}
        {!basket.isLoading && !data && <Text style={styles.muted}>No se pudieron cargar los precios de hoy.</Text>}
        {data && (
          <>
            {data.split_total != null && cheapestOne && (
              <Text variant="bodyLarge" style={styles.headline} accessibilityLabel="Ahorro de la cesta">
                {`Comprando cada cosa donde es más barata: `}
                <Text style={[styles.bold, { color: theme.colors.primary }]}>{euros(data.split_total)}</Text>
                {`. En un solo súper, lo mínimo es ${euros(cheapestOne.total)} en ${chainName(cheapestOne.supermarket)}.`}
              </Text>
            )}
            {data.items.map((item) => {
              const best = item.cheapest ? item.offers[item.cheapest] : null;
              return (
                <View key={item.key} style={styles.row}>
                  <Text style={styles.flex}>{`${item.label} · ${item.amount_label}`}</Text>
                  <Text style={styles.muted}>{best ? chainName(best.supermarket) : '—'}</Text>
                  <Text style={[styles.bold, styles.amount]}>{best ? euros(best.cost) : '—'}</Text>
                </View>
              );
            })}
            <Divider style={styles.divider} />
            <Text variant="labelLarge" style={styles.subtitle}>Toda la cesta en un solo súper</Text>
            {data.totals.filter((t) => t.missing.length < data.items.length).map((t) => (
              <View key={t.supermarket} style={styles.row}>
                <Text style={styles.flex}>{chainName(t.supermarket)}</Text>
                <Text style={[styles.amount, t.missing.length ? styles.muted : styles.bold]}>
                  {t.missing.length ? `le faltan ${t.missing.length}` : euros(t.total)}
                </Text>
              </View>
            ))}
            <Text variant="bodySmall" style={[styles.muted, styles.note]}>
              {`El producto más barato por kilo, litro o unidad de cada cadena (casi siempre su marca blanca), con el precio de su tienda online para la zona${date ? `, ${date}` : ''}. Los precios se actualizan una vez al día.`}
            </Text>
          </>
        )}
      </Surface>

      <View style={styles.actions}>
        <Button mode="contained" onPress={() => goLogin('register')} accessibilityLabel="Tengo una invitación">
          Tengo una invitación
        </Button>
        <Button mode="outlined" onPress={() => goLogin('login')} accessibilityLabel="Ya tengo cuenta">
          Ya tengo cuenta
        </Button>
      </View>
      <Text variant="bodySmall" style={[styles.center, styles.muted]}>
        Beta cerrada para amigos. Sin publicidad y sin vender datos.
      </Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  page: { paddingVertical: 32, gap: 16, maxWidth: 560 },
  brand: { alignItems: 'center', gap: 8 },
  logo: { width: 64, height: 64, borderRadius: 20, alignItems: 'center', justifyContent: 'center' },
  bold: { fontWeight: '700' },
  center: { textAlign: 'center' },
  lead: { opacity: 0.8 },
  card: { padding: 16, borderRadius: 16, gap: 6 },
  headline: { marginVertical: 8 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 2 },
  flex: { flex: 1, minWidth: 0 },
  amount: { minWidth: 72, textAlign: 'right', fontVariant: ['tabular-nums'] },
  muted: { opacity: 0.65 },
  subtitle: { marginBottom: 2 },
  divider: { marginVertical: 8 },
  note: { marginTop: 8 },
  spinner: { marginVertical: 16 },
  actions: { gap: 8 },
});
