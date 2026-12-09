/**
 * Componentes de interfaz propios (sin Material): texto, botones, casilla,
 * campo de texto, píldoras, tarjeta, hoja inferior y aviso. Todos usan los
 * tokens de ./tokens y tienen áreas táctiles de al menos 44 px.
 */
import Feather from '@expo/vector-icons/Feather';
import { useEffect, type ComponentProps, type ReactNode } from 'react';
import {
  ActivityIndicator,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
  type StyleProp,
  type TextProps,
  type TextStyle,
  type ViewStyle,
} from 'react-native';

import { colors, radius, type } from './tokens';

export { colors, radius, type } from './tokens';

export type IconName = ComponentProps<typeof Feather>['name'];

export function Icon({ name, size = 20, color = colors.ink }: { name: IconName; size?: number; color?: string }) {
  return <Feather name={name} size={size} color={color} />;
}

type Variant = keyof typeof type;
export function T({ variant = 'body', color, style, ...props }: TextProps & {
  variant?: Variant; color?: string; style?: StyleProp<TextStyle>;
}) {
  return <Text {...props} style={[type[variant], { color: color ?? colors.ink }, style]} />;
}

type ButtonKind = 'primary' | 'secondary' | 'ghost' | 'soft';
const BUTTON: Record<ButtonKind, { bg: string; fg: string; border: string }> = {
  primary: { bg: colors.green, fg: '#fff', border: colors.green },
  secondary: { bg: colors.surface, fg: colors.ink, border: colors.lineStrong },
  ghost: { bg: 'transparent', fg: colors.green, border: 'transparent' },
  soft: { bg: colors.greenSoft, fg: colors.greenInk, border: colors.greenSoft },
};

export function Button({ children, onPress, kind = 'primary', icon, disabled, loading, small, full,
  accessibilityLabel, style }: {
  children: ReactNode;
  onPress?: () => void;
  kind?: ButtonKind;
  icon?: IconName;
  disabled?: boolean;
  loading?: boolean;
  small?: boolean;
  full?: boolean;
  accessibilityLabel?: string;
  style?: StyleProp<ViewStyle>;
}) {
  const c = BUTTON[kind];
  const off = disabled || loading;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? (typeof children === 'string' ? children : undefined)}
      accessibilityState={{ disabled: !!off, busy: !!loading }}
      disabled={off}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        small && styles.buttonSmall,
        full && styles.full,
        { backgroundColor: c.bg, borderColor: c.border },
        off && styles.disabled,
        pressed && styles.pressed,
        style,
      ]}
    >
      {loading ? <ActivityIndicator size="small" color={c.fg} />
        : icon ? <Icon name={icon} size={small ? 16 : 18} color={c.fg} /> : null}
      <Text style={[small ? type.small : type.bodyStrong, { color: c.fg, fontWeight: '700' }]}>{children}</Text>
    </Pressable>
  );
}

export function IconButton({ icon, onPress, accessibilityLabel, disabled, outlined, size = 20, color }: {
  icon: IconName;
  onPress?: () => void;
  accessibilityLabel: string;
  disabled?: boolean;
  outlined?: boolean;
  size?: number;
  color?: string;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={{ disabled: !!disabled }}
      disabled={disabled}
      onPress={onPress}
      hitSlop={4}
      style={({ pressed }) => [styles.iconButton, outlined && styles.iconOutlined,
        disabled && styles.disabled, pressed && styles.pressedBg]}
    >
      <Icon name={icon} size={size} color={color ?? colors.ink} />
    </Pressable>
  );
}

export function Checkbox({ checked, onPress, accessibilityLabel, disabled }: {
  checked: boolean; onPress: () => void; accessibilityLabel: string; disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={{ checked, disabled: !!disabled }}
      aria-checked={checked}
      disabled={disabled}
      onPress={onPress}
      style={styles.checkHit}
    >
      <View style={[styles.check, checked && styles.checkOn]}>
        {checked && <Icon name="check" size={16} color="#fff" />}
      </View>
    </Pressable>
  );
}

export function Field({ label, hint, ...props }: ComponentProps<typeof TextInput> & { label: string; hint?: string }) {
  return (
    <View style={styles.field}>
      <T variant="small" style={styles.fieldLabel}>{label}</T>
      <TextInput
        accessibilityLabel={label}
        placeholderTextColor={colors.faint}
        {...props}
        style={[styles.input, type.body, props.style]}
      />
      {hint && <T variant="tiny" color={colors.muted}>{hint}</T>}
    </View>
  );
}

/** Píldora seleccionable (filtros, formatos, súpers). */
export function Pill({ children, selected, onPress, icon, accessibilityLabel, color }: {
  children: ReactNode; selected?: boolean; onPress?: () => void; icon?: IconName;
  accessibilityLabel?: string; color?: string;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={{ selected: !!selected }}
      onPress={onPress}
      style={({ pressed }) => [styles.pill, selected && styles.pillOn, pressed && styles.pressed]}
    >
      {color && <View style={[styles.dot, { backgroundColor: color }]} />}
      {icon && <Icon name={icon} size={15} color={selected ? colors.greenInk : colors.muted} />}
      <Text style={[type.small, { color: selected ? colors.greenInk : colors.ink, fontWeight: selected ? '700' : '500' }]}>
        {children}
      </Text>
      {selected && !icon && <Icon name="check" size={15} color={colors.greenInk} />}
    </Pressable>
  );
}

export function Card({ children, style, tone = 'plain' }: {
  children: ReactNode; style?: StyleProp<ViewStyle>; tone?: 'plain' | 'green' | 'amber';
}) {
  const bg = tone === 'green' ? colors.greenSoft : tone === 'amber' ? colors.amberSoft : colors.surface;
  return <View style={[styles.card, { backgroundColor: bg, borderColor: tone === 'plain' ? colors.line : bg }, style]}>
    {children}</View>;
}

/**
 * Hoja: sube desde abajo en el móvil y es un cuadro centrado en pantallas anchas.
 *
 * El Modal va sin animación propia: el de react-native-web solo suelta el foco al
 * terminar la animación de cierre (`animationend`), y en WebKit (Safari) esa espera
 * deja la hoja cerrada atrapando el foco: lo que se escribe justo después en la
 * siguiente hoja o pantalla se pierde. La entrada se anima aquí y el cierre es inmediato.
 */
export function Sheet({ visible, onClose, title, children }: {
  visible: boolean; onClose: () => void; title?: string; children: ReactNode;
}) {
  const { width } = useWindowDimensions();
  const wide = width >= 640;
  return (
    <Modal visible={visible} transparent animationType="none" onRequestClose={onClose}>
      <View style={[styles.overlay, wide && styles.overlayCenter, enter.fade]}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} accessibilityLabel="Cerrar" />
        <View style={[styles.sheet, wide ? styles.sheetWide : enter.slide]} accessibilityViewIsModal>
          {!wide && <View style={styles.grabber} />}
          {title && <T variant="heading" accessibilityRole="header" style={styles.sheetTitle}>{title}</T>}
          {children}
        </View>
      </View>
    </Modal>
  );
}

// Animaciones CSS de entrada (solo web; react-native-web admite `animationKeyframes`).
const enter = StyleSheet.create((Platform.OS === 'web' ? {
  fade: { animationDuration: '200ms', animationTimingFunction: 'ease-out',
    animationKeyframes: [{ from: { opacity: 0 }, to: { opacity: 1 } }] },
  slide: { animationDuration: '250ms', animationTimingFunction: 'cubic-bezier(0.215, 0.61, 0.355, 1)',
    animationKeyframes: [{ from: { transform: 'translateY(100%)' }, to: { transform: 'translateY(0%)' } }] },
} : { fade: {}, slide: {} }) as unknown as Record<'fade' | 'slide', ViewStyle>);

/** Opción de una hoja de acciones. */
export function SheetItem({ icon, label, onPress, danger, disabled, accessibilityLabel, selected }: {
  icon: IconName; label: string; onPress: () => void; danger?: boolean; disabled?: boolean;
  accessibilityLabel?: string; selected?: boolean;
}) {
  const color = danger ? colors.red : colors.ink;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: !!disabled, selected: !!selected }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [styles.sheetItem, disabled && styles.disabled, pressed && styles.pressedBg]}
    >
      <Icon name={icon} size={20} color={color} />
      <T style={styles.flex} color={color}>{label}</T>
      {selected && <Icon name="check" size={20} color={colors.green} />}
    </Pressable>
  );
}

/** Aviso breve abajo, sobre la barra del total. */
export function Toast({ message, onDismiss, action, bottom = 16 }: {
  message: string | null; onDismiss: () => void; bottom?: number;
  action?: { label: string; onPress: () => void };
}) {
  useEffect(() => {
    if (!message) return;
    const t = setTimeout(onDismiss, 3500);
    return () => clearTimeout(t);
  }, [message, onDismiss]);
  if (!message) return null;
  return (
    <View style={[styles.toastWrap, { bottom }]} pointerEvents="box-none">
      <View style={styles.toast} accessibilityLiveRegion="polite" accessibilityRole="alert">
        <T variant="small" color="#fff" style={styles.flex}>{message}</T>
        {action && (
          <Pressable accessibilityRole="button" accessibilityLabel={action.label}
            onPress={() => { onDismiss(); action.onPress(); }} hitSlop={8}>
            <T variant="small" color="#a7e3b9" style={styles.bold}>{action.label}</T>
          </Pressable>
        )}
      </View>
    </View>
  );
}

export function Spinner({ style }: { style?: StyleProp<ViewStyle> }) {
  return <ActivityIndicator color={colors.green} size="large" style={style} />;
}

const styles = StyleSheet.create({
  flex: { flex: 1, minWidth: 0 },
  bold: { fontWeight: '700' },
  full: { alignSelf: 'stretch' },
  button: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    minHeight: 50, paddingHorizontal: 22, borderRadius: radius.pill, borderWidth: 1.5,
  },
  buttonSmall: { minHeight: 38, paddingHorizontal: 14 },
  disabled: { opacity: 0.45 },
  pressed: { opacity: 0.85, transform: [{ scale: 0.98 }] },
  pressedBg: { backgroundColor: colors.surfaceAlt },
  iconButton: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  iconOutlined: { width: 36, height: 36, borderRadius: 18, borderWidth: 1.5, borderColor: colors.lineStrong,
    backgroundColor: colors.surface },
  checkHit: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  check: { width: 24, height: 24, borderRadius: 7, borderWidth: 2, borderColor: colors.lineStrong,
    alignItems: 'center', justifyContent: 'center', backgroundColor: colors.surface },
  checkOn: { backgroundColor: colors.green, borderColor: colors.green },
  field: { gap: 6 },
  fieldLabel: { fontWeight: '600' },
  input: {
    minHeight: 50, borderWidth: 1.5, borderColor: colors.lineStrong, borderRadius: radius.md,
    paddingHorizontal: 14, backgroundColor: colors.surface, color: colors.ink,
  },
  pill: {
    flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 38, paddingHorizontal: 14,
    borderRadius: radius.pill, borderWidth: 1.5, borderColor: colors.line, backgroundColor: colors.surface,
  },
  pillOn: { backgroundColor: colors.greenSoft, borderColor: colors.green },
  dot: { width: 10, height: 10, borderRadius: 5 },
  card: { borderRadius: radius.lg, borderWidth: 1, padding: 16 },
  overlay: { flex: 1, backgroundColor: colors.overlay, justifyContent: 'flex-end' },
  overlayCenter: { justifyContent: 'center', alignItems: 'center', padding: 24 },
  sheet: {
    backgroundColor: colors.surface, borderTopLeftRadius: 22, borderTopRightRadius: 22,
    paddingHorizontal: 16, paddingTop: 8, paddingBottom: 28, gap: 4, maxHeight: '85%',
  },
  sheetWide: { borderRadius: 22, width: '100%', maxWidth: 460, paddingTop: 20, paddingBottom: 20 },
  grabber: { alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: colors.line, marginBottom: 10 },
  sheetTitle: { paddingHorizontal: 4, paddingBottom: 8 },
  sheetItem: { flexDirection: 'row', alignItems: 'center', gap: 14, minHeight: 52, paddingHorizontal: 8, borderRadius: radius.md },
  toastWrap: { position: 'absolute', left: 0, right: 0, alignItems: 'center', paddingHorizontal: 16 },
  toast: {
    flexDirection: 'row', alignItems: 'center', gap: 16, width: '100%', maxWidth: 520,
    backgroundColor: colors.ink, borderRadius: radius.md, paddingVertical: 12, paddingHorizontal: 16,
  },
});
