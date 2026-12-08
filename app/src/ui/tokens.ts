/**
 * Tokens de diseño de Stalvi. Estilo propio, plano y cálido (no Material):
 * fondo crema, tinta casi negra, un verde de "ahorro" y bordes finos en vez de
 * sombras. Los tamaños de texto son generosos para leerse bien en el móvil.
 */
export const colors = {
  bg: '#f6f3ec',
  surface: '#ffffff',
  surfaceAlt: '#efebe1',
  ink: '#1d211e',
  muted: '#62675f',
  faint: '#9a9e95',
  line: '#e4dfd3',
  lineStrong: '#cfc8b8',
  green: '#17683a',
  greenInk: '#0f4426',
  greenSoft: '#e3efe5',
  amber: '#a35a00',
  amberSoft: '#fbefd9',
  red: '#b42318',
  overlay: 'rgba(20, 22, 20, 0.45)',
};

export const radius = { sm: 8, md: 12, lg: 18, pill: 999 };

export const space = (n: number) => n * 4;

/** Escala tipográfica (px). */
export const type = {
  display: { fontSize: 34, lineHeight: 40, fontWeight: '800' as const, letterSpacing: -0.6 },
  title: { fontSize: 24, lineHeight: 30, fontWeight: '800' as const, letterSpacing: -0.3 },
  heading: { fontSize: 19, lineHeight: 25, fontWeight: '700' as const },
  body: { fontSize: 17, lineHeight: 24, fontWeight: '400' as const },
  bodyStrong: { fontSize: 17, lineHeight: 24, fontWeight: '700' as const },
  small: { fontSize: 15, lineHeight: 20, fontWeight: '400' as const },
  tiny: { fontSize: 13, lineHeight: 17, fontWeight: '500' as const },
};

/** Ancho máximo del contenido en pantallas anchas. */
export const MAX_WIDTH = 640;
