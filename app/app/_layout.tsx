/**
 * Layout raíz: monta los providers globales (Paper, React Query, Auth) y el
 * Stack de navegación. Mientras se rehidrata la sesión muestra un spinner.
 */
import MaterialCommunityIcons from '@expo/vector-icons/MaterialCommunityIcons';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { ActivityIndicator, PaperProvider } from 'react-native-paper';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { Platform, View } from 'react-native';

// La plantilla web de Expo declara lang="en": Chrome ofrecería traducir la app
// "del inglés" a usuarios españoles. Se corrige al arrancar.
if (Platform.OS === 'web' && typeof document !== 'undefined') document.documentElement.lang = 'es';

import { AuthProvider, useAuth } from '../src/auth/AuthContext';
import { theme } from '../src/theme';
import { ApiError } from '../src/api/client';

const queryClient = new QueryClient({
  defaultOptions: { queries: {
    retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 1,
    refetchOnWindowFocus: false,
  } },
});

function RootNavigator() {
  const { loading } = useAuth();

  if (loading) {
    return (
      <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center' }}>
        <ActivityIndicator size="large" />
      </View>
    );
  }

  return (
    <Stack
      screenOptions={{
        headerShown: false,
        contentStyle: { backgroundColor: '#f6f3ec' },
      }}
    >
      <Stack.Screen name="index" />
      <Stack.Screen name="login" />
      <Stack.Screen name="(app)" />
    </Stack>
  );
}

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <PaperProvider
        theme={theme}
        settings={{
          icon: (props) => <MaterialCommunityIcons {...props} />,
        }}
      >
        <QueryClientProvider client={queryClient}>
          <AuthProvider>
            <StatusBar style="auto" />
            <RootNavigator />
          </AuthProvider>
        </QueryClientProvider>
      </PaperProvider>
    </SafeAreaProvider>
  );
}
