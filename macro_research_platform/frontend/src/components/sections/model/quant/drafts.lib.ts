/**
 * Quant Lab drafts and workspace state, scoped to the signed-in account (and fund, where the app scopes by fund).
 *
 * Before per-account drafts, one browser key ('quantlab.code') held the editor for whoever was signed in, so its
 * owner cannot be established. It is never assigned automatically: every account sees an explicit "import a draft
 * from before per-account drafts" offer (name and size only — not the code) and can import it or say it is not
 * theirs (remembered per account). The legacy copy is kept until the browser's storage is cleared; importing copies
 * it. A backup left by the earlier automatic migration ('quantlab.code.legacy-backup') is offered the same way.
 * Storage can be unavailable (private windows): every access is wrapped and the lab works without it.
 */
export const LEGACY_KEY = 'quantlab.code';
export const LEGACY_BACKUP = 'quantlab.code.legacy-backup';

export interface Draft { code: string; name: string; id: number | null; savedCode?: string | null; updatedAt?: string }
export interface UiState { tab?: string; openRun?: number | null; compare?: number[]; compareMode?: 'common' | 'native'; activeJob?: string | null }

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function storage(): Store | null {
  try { return typeof localStorage === 'undefined' ? null : localStorage; } catch { return null; }
}

export const scopeKey = (user: string | null | undefined, fund?: string | null) =>
  `${encodeURIComponent(user || 'anonymous')}${fund ? `@${encodeURIComponent(fund)}` : ''}`;
export const draftKey = (scope: string) => `quantlab.draft.${scope}`;
export const uiKey = (scope: string) => `quantlab.ui.${scope}`;

function read<T>(s: Store | null, k: string): T | null {
  if (!s) return null;
  try { return JSON.parse(s.getItem(k) || 'null') as T | null; } catch { return null; }
}

/** The account's own draft (never another account's, never the legacy shared one). */
export function loadDraft(scope: string, s: Store | null = storage()): { draft: Draft | null } {
  const own = read<Draft>(s, draftKey(scope));
  return { draft: own?.code ? own : null };
}

const dismissKey = (scope: string) => `quantlab.legacy-dismissed.${scope}`;

/** A pre-per-account draft whose owner is unknown, offered for explicit import (summary only), or null. */
export function legacyOffer(scope: string, s: Store | null = storage()): { key: string; name: string; chars: number } | null {
  if (!s) return null;
  try { if (s.getItem(dismissKey(scope))) return null; } catch { return null; }
  for (const key of [LEGACY_KEY, LEGACY_BACKUP]) {
    const d = read<Draft>(s, key);
    if (d?.code) return { key, name: d.name || 'Untitled', chars: d.code.length };
  }
  return null;
}

/** Import the legacy draft into this account (the legacy copy is kept). Returns the imported draft. */
export function importLegacy(scope: string, key: string, s: Store | null = storage()): Draft | null {
  const d = read<Draft>(s, key);
  if (!s || !d?.code) return null;
  const draft: Draft = { code: d.code, name: d.name ?? '', id: null, savedCode: null };
  if (!saveDraft(scope, draft, s)) return null;
  try { s.setItem(dismissKey(scope), 'imported'); } catch { /* storage unavailable */ }
  return draft;
}

/** "Not mine": stop offering the legacy draft to this account (it stays in the browser for its owner). */
export function dismissLegacy(scope: string, s: Store | null = storage()): void {
  try { s?.setItem(dismissKey(scope), 'dismissed'); } catch { /* storage unavailable */ }
}

/** Save the account's draft; false when storage is unavailable or full (the UI says the draft is not kept). */
export function saveDraft(scope: string, d: Draft, s: Store | null = storage()): boolean {
  if (!s) return false;
  try { s.setItem(draftKey(scope), JSON.stringify({ ...d, updatedAt: new Date().toISOString() })); return true; } catch { return false; }
}

export function loadUi(scope: string, s: Store | null = storage()): UiState {
  return read<UiState>(s, uiKey(scope)) ?? {};
}

export function saveUi(scope: string, patch: UiState, s: Store | null = storage()): void {
  if (!s) return;
  try { s.setItem(uiKey(scope), JSON.stringify({ ...loadUi(scope, s), ...patch })); } catch { /* storage unavailable */ }
}

/** Unsaved = the editor differs from the last version saved to the server (or nothing was ever saved). */
export const isUnsaved = (d: Pick<Draft, 'code' | 'savedCode'>) => d.savedCode == null ? d.code.trim().length > 0 : d.code !== d.savedCode;
