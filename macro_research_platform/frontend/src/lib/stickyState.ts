// useState that remembers its value in this browser, so a screen reopens with the index, period or view you last chose.
// Storage can be unavailable (private window, blocked site data): it then behaves like plain useState.
import { useCallback, useState } from 'react';

const PREFIX = 'view.';

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    if (raw == null) return fallback;
    const v = JSON.parse(raw);
    if (Array.isArray(fallback)) {
      if (!Array.isArray(v)) return fallback;
      if (fallback.length && v.some(item => typeof item !== typeof fallback[0])) return fallback;
      return v as T;
    }
    if (fallback === null) return v === null || typeof v === 'string' ? v : fallback;
    return v !== null && !Array.isArray(v) && typeof v === typeof fallback ? v : fallback;
  } catch {
    return fallback;
  }
}

export function useStickyState<T>(key: string, initial: T): [T, (v: T) => void] {
  const [entry, setEntry] = useState(() => ({ key, value: read(key, initial) }));
  let value = entry.value;
  if (entry.key !== key) {
    value = read(key, initial);
    setEntry({ key, value });
  }
  const set = useCallback((v: T) => {
    setEntry({ key, value: v });
    try { localStorage.setItem(PREFIX + key, JSON.stringify(v)); } catch { /* not persisted; still works this session */ }
  }, [key]);
  return [value, set];
}
