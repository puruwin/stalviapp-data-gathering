/**
 * "Mis súpers": las cadenas a las que va el usuario, guardadas por cuenta en el
 * dispositivo. La lista solo propone cambios dentro de ellas y compara el total
 * de la compra en cada una, porque ir a otro pueblo a por un producto no ahorra.
 * Mientras no elija, se comparan todas y la lista le pide que elija.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';

import { ALL_CHAINS } from '../compare/format';

type Stores = {
  /** Cadenas elegidas; vacío = aún no ha elegido (se comparan todas). */
  stores: string[];
  chosen: boolean;
  ready: boolean;
  setStores: (stores: string[]) => void;
};
const StoresContext = createContext<Stores | null>(null);

export function StoresProvider({ userId, children }: { userId: string; children: ReactNode }) {
  const key = `stalvi.stores.${userId}`;
  const [stores, update] = useState<string[]>([]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let cancelled = false;
    AsyncStorage.getItem(key).then((raw) => {
      if (cancelled) return;
      try {
        const parsed = raw ? JSON.parse(raw) : [];
        update(Array.isArray(parsed) ? parsed.filter((s) => ALL_CHAINS.includes(s)) : []);
      } catch { update([]); }
      setReady(true);
    }).catch(() => { if (!cancelled) setReady(true); });
    return () => { cancelled = true; };
  }, [key]);
  const setStores = (next: string[]) => {
    const clean = ALL_CHAINS.filter((c) => next.includes(c));
    update(clean);
    AsyncStorage.setItem(key, JSON.stringify(clean)).catch(() => {});
  };
  return (
    <StoresContext.Provider value={{ stores, chosen: stores.length > 0, ready, setStores }}>
      {children}
    </StoresContext.Provider>
  );
}

export function useStores() {
  const value = useContext(StoresContext);
  if (!value) throw new Error('Falta StoresProvider');
  return value;
}
