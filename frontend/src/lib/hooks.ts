import { useCallback, useEffect, useRef, useState } from 'react';

export function useDebouncedValue<T>(value: T, delayMs = 180): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

function readStored<T>(key: string, initial: T | (() => T)): T {
  const fallback = typeof initial === 'function' ? (initial as () => T)() : initial;
  if (typeof window === 'undefined') return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export type SetStoredValue<T> = (value: T | ((prev: T) => T)) => void;

/** JSON localStorage state, synchronised across tabs. */
export function useLocalStorageState<T>(key: string, initial: T | (() => T)): [T, SetStoredValue<T>] {
  const [value, setValue] = useState<T>(() => readStored(key, initial));

  useEffect(() => {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch {
      // storage can be full or disabled; state remains in memory
    }
  }, [key, value]);

  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== key || event.newValue === null) return;
      try {
        setValue(JSON.parse(event.newValue) as T);
      } catch {
        // ignore malformed cross-tab writes
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [key]);

  return [value, setValue];
}

/** True after `timeoutMs` without pointer/keyboard activity. Used by wall mode. */
export function useIdleFlag(timeoutMs: number): boolean {
  const [idle, setIdle] = useState(false);
  const timerRef = useRef<number | null>(null);

  const reset = useCallback(() => {
    setIdle(false);
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setIdle(true), timeoutMs);
  }, [timeoutMs]);

  useEffect(() => {
    reset();
    const events: Array<keyof WindowEventMap> = [
      'mousemove',
      'mousedown',
      'keydown',
      'wheel',
      'touchstart',
    ];
    for (const event of events) {
      window.addEventListener(event, reset, { passive: true });
    }
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      for (const event of events) {
        window.removeEventListener(event, reset);
      }
    };
  }, [reset]);

  return idle;
}


/** Reactive media query; used to keep the off-canvas rail out of the a11y tree. */
export function useMediaQuery(query: string): boolean {
  const getMatch = () => typeof window !== 'undefined' && window.matchMedia(query).matches;
  const [matches, setMatches] = useState<boolean>(getMatch);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const media = window.matchMedia(query);
    const onChange = () => setMatches(media.matches);
    onChange();
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, [query]);

  return matches;
}
