// Helpers for team discussion (TeamViews.tsx): mentions, target links and the shapes the /api/v1/team routes return.

export interface TeamNoteRow {
  id: number; target: string; parent_id: number | null; author: string; text: string; created_at: string; edited_at: string | null;
  deleted: boolean; deleted_by?: string | null; resolved_at: string | null; resolved_by: string | null; mine: boolean; edits?: number;
}
export interface TeamThread extends TeamNoteRow { replies: TeamNoteRow[] }
export interface InboxItem { id: number; kind: 'mention' | 'reply'; created_at: string; read_at: string | null; note_id: number; target: string;
  parent_id: number | null; author: string; text: string }

const MENTION = /(^|[^\w@])@([A-Za-z][A-Za-z0-9_.-]{1,31})/g;

/** Split text into plain runs and @mentions (only names in `members` count as mentions). */
export function splitMentions(text: string, members: string[]): { text: string; mention: boolean }[] {
  const out: { text: string; mention: boolean }[] = [];
  const known = new Set(members);
  let last = 0;
  for (const m of text.matchAll(MENTION)) {
    const at = (m.index ?? 0) + m[1].length;
    if (!known.has(m[2])) continue;
    if (at > last) out.push({ text: text.slice(last, at), mention: false });
    out.push({ text: `@${m[2]}`, mention: true });
    last = at + m[2].length + 1;
  }
  if (last < text.length) out.push({ text: text.slice(last), mention: false });
  return out;
}

/** The partial name being typed after an "@" at the cursor, or null. */
export function mentionQuery(text: string, cursor: number): string | null {
  const m = /(^|\s)@([A-Za-z0-9_.-]{0,31})$/.exec(text.slice(0, cursor));
  return m ? m[2] : null;
}

/** Replace the "@partial" before the cursor with "@name ". */
export function insertMention(text: string, cursor: number, name: string): { text: string; cursor: number } {
  const before = text.slice(0, cursor).replace(/@([A-Za-z0-9_.-]{0,31})$/, `@${name} `);
  return { text: before + text.slice(cursor), cursor: before.length };
}

/** Where a discussion target lives in the app: an instrument, a Markets screen, or (for other targets) nowhere. */
export function targetHash(target: string): string | null {
  if (/^mkt:[A-Za-z0-9]+$/.test(target)) return `#mkt/${target.slice(4).toLowerCase()}`;
  if (/^basket:\d+$/.test(target)) return '#mkt/bskt';
  if (/^[A-Z0-9.^=-]{1,15}$/.test(target) && target !== 'desk') return `#mkt/des/${encodeURIComponent(target)}`;
  return null;
}

export function targetLabel(target: string): string {
  if (target === 'desk') return 'Desk';
  if (target.startsWith('mkt:')) return `${target.slice(4)} screen`;
  if (/^basket:\d+$/.test(target)) return `Basket #${target.slice(7)}`;
  return target;
}
