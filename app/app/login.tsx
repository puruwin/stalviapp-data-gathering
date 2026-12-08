/**
 * Pantalla de login / registro. Alterna entre ambos modos. Si ya hay sesión,
 * redirige a la zona autenticada.
 */
import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';

import { ApiError } from '../src/api/client';
import { useAuth } from '../src/auth/AuthContext';
import { Button, Field, Icon, T, colors, radius } from '../src/ui';

export default function LoginScreen() {
  const { user, login, register, sessionNotice } = useAuth();
  const router = useRouter();

  const params = useLocalSearchParams<{ modo?: string; invitacion?: string }>();
  const [mode, setMode] = useState<'login' | 'register'>(
    params.modo === 'register' || params.invitacion ? 'register' : 'login');
  const [invite, setInvite] = useState(params.invitacion ?? '');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) return <Redirect href="/(app)" />;

  const onSubmit = async () => {
    setError(null);
    setSubmitting(true);
    try {
      if (mode === 'login') {
        await login(email.trim(), password);
      } else {
        await register(email.trim(), password, invite.trim(), displayName.trim() || undefined);
      }
      router.replace('/(app)');
    } catch (e) {
      if (e instanceof ApiError) setError(e.status >= 500
        ? 'El servidor no está disponible. Inténtalo de nuevo.' : e.message);
      else setError('No se pudo conectar con el servidor');
    } finally {
      setSubmitting(false);
    }
  };

  const canSubmit = email.length > 3 && !submitting
    && (mode === 'login' ? password.length > 0 : password.length >= 8 && invite.trim().length > 0);

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled">
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={styles.form}>
        <Pressable accessibilityRole="link" onPress={() => router.replace('/')} style={styles.brand}>
          <View style={styles.logo}><Icon name="shopping-bag" size={18} color="#fff" /></View>
          <T variant="heading">Stalvi</T>
        </Pressable>
        <T variant="title" accessibilityRole="header">
          {mode === 'login' ? 'Hola de nuevo' : 'Crea tu cuenta'}
        </T>

        <View style={styles.tabs} accessibilityRole="tablist">
          {(['login', 'register'] as const).map((m) => (
            <Pressable key={m} accessibilityRole="button" accessibilityState={{ selected: mode === m }}
              onPress={() => { setMode(m); setError(null); }}
              style={[styles.tab, mode === m && styles.tabOn]}>
              <T variant="small" style={styles.bold} color={mode === m ? colors.ink : colors.muted}>
                {m === 'login' ? 'Entrar' : 'Crear cuenta'}
              </T>
            </Pressable>
          ))}
        </View>

        {mode === 'register' && (
          <Field label="Código de invitación" value={invite} onChangeText={setInvite} autoCapitalize="none"
            hint="Te lo ha pasado quien te invitó." />
        )}
        {mode === 'register' && (
          <Field label="Nombre (opcional)" value={displayName} onChangeText={setDisplayName} />
        )}
        <Field label="Email" value={email} onChangeText={setEmail} autoCapitalize="none"
          keyboardType="email-address" autoComplete="email" />
        <Field label="Contraseña" value={password} onChangeText={setPassword} secureTextEntry
          autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
          hint={mode === 'register' ? 'Mínimo 8 caracteres.' : undefined}
          onSubmitEditing={() => canSubmit && onSubmit()} />

        {sessionNotice && <T accessibilityRole="alert">{sessionNotice}</T>}
        {error && <T variant="small" color={colors.red} accessibilityRole="alert">{error}</T>}

        <Button onPress={onSubmit} loading={submitting} disabled={!canSubmit} full style={styles.submit}>
          {mode === 'login' ? 'Entrar' : 'Crear cuenta'}
        </Button>
      </KeyboardAvoidingView>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { backgroundColor: colors.bg },
  page: { flexGrow: 1, justifyContent: 'center', paddingHorizontal: 20, paddingVertical: 32 },
  form: { width: '100%', maxWidth: 420, alignSelf: 'center', gap: 16 },
  bold: { fontWeight: '700' },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 8, alignSelf: 'flex-start' },
  logo: { width: 32, height: 32, borderRadius: 10, backgroundColor: colors.green, alignItems: 'center', justifyContent: 'center' },
  tabs: { flexDirection: 'row', backgroundColor: colors.surfaceAlt, borderRadius: radius.pill, padding: 4 },
  tab: { flex: 1, minHeight: 42, borderRadius: radius.pill, alignItems: 'center', justifyContent: 'center' },
  tabOn: { backgroundColor: colors.surface },
  submit: { marginTop: 4 },
});
