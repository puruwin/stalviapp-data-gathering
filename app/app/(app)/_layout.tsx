/**
 * Layout de la zona autenticada. Si no hay sesión, redirige a /login.
 * Inicio (la lista), buscador y backoffice.
 */
import { Redirect, Stack } from 'expo-router';

import { useAuth } from '../../src/auth/AuthContext';
import { RegionProvider } from '../../src/region/RegionContext';
import { StoresProvider } from '../../src/region/StoresContext';
import { colors } from '../../src/ui';

export default function AppLayout() {
  const { user } = useAuth();

  if (!user) return <Redirect href="/login" />;

  return (
    <RegionProvider key={user.id} userId={user.id}><StoresProvider key={user.id} userId={user.id}><Stack
      screenOptions={{
        headerStyle: { backgroundColor: colors.bg },
        headerTintColor: colors.ink,
        headerTitleStyle: { fontWeight: '700' },
        headerShadowVisible: false,
        contentStyle: { backgroundColor: colors.bg },
      }}
    >
      <Stack.Screen name="index" options={{ headerShown: false, title: 'Stalvi' }} />
      <Stack.Screen name="search" options={{ title: 'Añadir productos' }} />
      <Stack.Screen name="backoffice" options={{ headerShown: false, title: 'Catálogo de productos' }} />
    </Stack></StoresProvider></RegionProvider>
  );
}
