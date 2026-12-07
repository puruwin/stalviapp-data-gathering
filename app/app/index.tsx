/** Ruta de entrada: con sesión, a la app; sin sesión, la portada pública (F9).
 * Un enlace de invitación (/?invitacion=CODIGO) pasa el código al registro. */
import { Redirect, useLocalSearchParams } from 'expo-router';

import { useAuth } from '../src/auth/AuthContext';
import { Landing } from '../src/landing/Landing';

export default function Index() {
  const { user, sessionNotice } = useAuth();
  const { invitacion } = useLocalSearchParams<{ invitacion?: string }>();
  if (user) return <Redirect href="/(app)" />;
  // Sesión caducada: al login, que explica por qué hay que volver a entrar.
  if (sessionNotice) return <Redirect href="/login" />;
  return <Landing invite={invitacion} />;
}
