// Unread count of your team inbox (mentions and replies in the current fund), shared by the status bar, the sidebar
// and DESK. Polls /api/v1/team/inbox once a minute while something shows it; signed out or no access → 0.
import { useEffect, useSyncExternalStore } from 'react';

let unread = 0;
let users = 0;
let timer: ReturnType<typeof setInterval> | undefined;
const listeners = new Set<() => void>();

function set(n: number) {
  if (n === unread) return;
  unread = n;
  listeners.forEach((l) => l());
}

/** Fetch the count now (after reading or posting, so every badge updates at once). */
export async function refreshTeamUnread(): Promise<void> {
  try {
    const r = await fetch('/api/v1/team/inbox');
    if (!r.ok) { set(0); return; }
    const j = (await r.json()) as { unread?: number };
    set(typeof j.unread === 'number' ? j.unread : 0);
  } catch { /* offline: keep the last count */ }
}

/** Set the count from a response already in hand (DESK loads the inbox itself). */
export function setTeamUnread(n: number): void { set(n); }

export function useTeamUnread(): number {
  useEffect(() => {
    if (users++ === 0) { void refreshTeamUnread(); timer = setInterval(() => void refreshTeamUnread(), 60_000); }
    return () => { if (--users === 0 && timer) { clearInterval(timer); timer = undefined; } };
  }, []);
  return useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => unread, () => unread);
}
