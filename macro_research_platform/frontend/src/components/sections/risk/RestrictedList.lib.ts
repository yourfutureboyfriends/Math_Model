// Types and helpers for the Restricted List section (api/routers/compliance_lists.py).
export type PublicEntry = { symbol: string; aliases: string[]; since: string; expires_on: string | null };
export type Entry = { id: number; list: 'restricted' | 'watch'; symbol: string; aliases: string[]; reason: string; added_by: string; added_at: string;
  expires_on: string | null; removed_at: string | null; active: boolean; held?: number };
export type MemberView = { version: number; compliance: false; restricted: PublicEntry[] };
export type ComplianceView = { version: number; compliance: true; entries: Entry[]; open_watch_reviews: number };
export type ListsResponse = MemberView | ComplianceView;
export type WatchItem = { id: number; at: string; symbol: string; order_id: number | null; stage: string; quantity: number | null; user: string | null;
  list_version: number; listed: string; reason: string; note?: string | null };
export type ListEvent = { version: number; at: string; by: string; action: 'added' | 'removed'; list: string; symbol: string; note?: string };

export const isCompliance = (r: ListsResponse): r is ComplianceView => r.compliance;

/** "goog, brk.a ; GOOGL" → ['GOOG', 'BRK.A', 'GOOGL'] (deduplicated, upper case). */
export function splitSymbols(s: string): string[] {
  const out: string[] = [];
  for (const x of s.split(/[,;\s]+/)) {
    const t = x.trim().toUpperCase();
    if (t && !out.includes(t)) out.push(t);
  }
  return out;
}
