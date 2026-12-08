/**
 * Platform-wide reading density mode (`brief` | `detailed`).
 *
 * `brief` (default): clamps verbose multi-line panel descriptions and footnotes into
 * clean 1-line scannable summaries with one-click progressive disclosure so charts,
 * numbers, and navigation take center stage without removing any underlying information.
 *
 * `detailed`: expands every methodology paragraph, caveat, and full data-source strip.
 */
import { useSyncExternalStore } from 'react';

export type ReadingMode = 'brief' | 'detailed';

const KEY = 'terminal.readingMode';
const EVENT = 'terminal-reading-mode';
let fallback: ReadingMode = 'brief';

export function getReadingMode(): ReadingMode {
  try {
    const value = localStorage.getItem(KEY);
    return value === 'detailed' ? 'detailed' : 'brief';
  } catch {
    return fallback;
  }
}

export function applyReadingMode(value: ReadingMode = getReadingMode()): void {
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.readingMode = value;
  }
}

export function setReadingMode(value: ReadingMode): void {
  fallback = value;
  try {
    localStorage.setItem(KEY, value);
  } catch {
    /* optional storage */
  }
  applyReadingMode(value);
  window.dispatchEvent(new Event(EVENT));
}

function subscribe(listener: () => void): () => void {
  const onStorage = (e: StorageEvent) => {
    if (!e.key || e.key === KEY) {
      applyReadingMode();
      listener();
    }
  };
  window.addEventListener(EVENT, listener);
  window.addEventListener('storage', onStorage);
  return () => {
    window.removeEventListener(EVENT, listener);
    window.removeEventListener('storage', onStorage);
  };
}

export function useReadingMode(): { readingMode: ReadingMode; setReadingMode: (v: ReadingMode) => void } {
  const readingMode = useSyncExternalStore(subscribe, getReadingMode, () => 'brief' as ReadingMode);
  return { readingMode, setReadingMode };
}
