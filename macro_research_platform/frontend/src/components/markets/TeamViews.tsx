// Team discussion inside the current fund: threads on any instrument, screen or panel (TeamThreads), and the DESK
// screen with your inbox (mentions, replies to you) and the fund's recent discussion. API: /api/v1/team (api/team.py).
import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, CornerDownRight, Pencil, RotateCcw, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { errorMessage } from '@/lib/errors';
import { call } from '@/components/markets/MyTools.lib';
import { setTeamUnread } from '@/lib/teamUnread';
import { ErrorBox, Loading, Panel } from './shared';
import { type InboxItem, type TeamNoteRow, type TeamThread, insertMention, mentionQuery, splitMentions, targetHash, targetLabel } from './TeamViews.lib';

const inp = 'bg-surface-2 border border-border px-2 py-1 text-xs text-text-primary outline-none focus:border-bloomberg';
const stamp = (t?: string | null) => (t ? new Date(t).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');

let membersCache: Promise<string[]> | null = null;
function useMembers(): string[] {
  const [m, setM] = useState<string[]>([]);
  useEffect(() => {
    membersCache ??= call('/api/v1/team/members').then((j) => j.members as string[]).catch(() => { membersCache = null; return []; });
    membersCache.then(setM);
  }, []);
  return m;
}

function Body({ text, members }: { text: string; members: string[] }) {
  return <div className="text-text-primary whitespace-pre-wrap break-words">{splitMentions(text, members).map((p, i) => p.mention
    ? <span key={i} className="text-bloomberg font-semibold">{p.text}</span> : <span key={i}>{p.text}</span>)}</div>;
}

/** A text box with @mention suggestions from the fund's members. */
function Composer({ onSend, members, placeholder, initial = '', submitLabel = 'Post', onCancel, autoFocus }: {
  onSend: (text: string) => Promise<void>; members: string[]; placeholder: string; initial?: string; submitLabel?: string; onCancel?: () => void; autoFocus?: boolean;
}) {
  const [text, setText] = useState(initial);
  const [cursor, setCursor] = useState(initial.length);
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const q = mentionQuery(text, cursor);
  const sugg = q == null ? [] : members.filter((m) => m.toLowerCase().startsWith(q.toLowerCase())).slice(0, 6);
  const pick = (name: string) => {
    const r = insertMention(text, cursor, name);
    setText(r.text); setCursor(r.cursor);
    requestAnimationFrame(() => { ref.current?.focus(); ref.current?.setSelectionRange(r.cursor, r.cursor); });
  };
  const send = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true);
    try { await onSend(text.trim()); setText(''); setCursor(0); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={send} className="space-y-1">
      <div className="flex gap-2 items-start">
        <textarea ref={ref} aria-label={placeholder} value={text} rows={2} maxLength={2000} placeholder={placeholder} autoFocus={autoFocus}
          onChange={(e) => { setText(e.target.value); setCursor(e.target.selectionStart ?? e.target.value.length); }}
          onKeyUp={(e) => setCursor((e.target as HTMLTextAreaElement).selectionStart ?? 0)} onClick={(e) => setCursor((e.target as HTMLTextAreaElement).selectionStart ?? 0)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void send(); } }}
          className={cn(inp, 'flex-1 resize-y min-h-[2.5rem]')} />
        <div className="flex flex-col gap-1">
          <button disabled={busy || !text.trim()} className="px-3 py-1 text-xs bg-bloomberg text-text-inverse disabled:opacity-40">{submitLabel}</button>
          {onCancel && <button type="button" onClick={onCancel} className="px-3 py-1 text-xs border border-border text-text-secondary">Cancel</button>}
        </div>
      </div>
      {sugg.length > 0 && <div className="flex flex-wrap gap-1" role="listbox" aria-label="Mention a colleague">{sugg.map((m) => (
        <button key={m} type="button" role="option" aria-selected={false} onMouseDown={(e) => { e.preventDefault(); pick(m); }}
          className="px-1.5 py-0.5 text-2xs border border-bloomberg/50 text-bloomberg">@{m}</button>))}</div>}
      <div className="text-[10px] text-text-tertiary">Visible only to members of this fund · type @ to mention a colleague · ⌘/Ctrl+Enter to send</div>
    </form>
  );
}

function NoteLine({ n, members, onChange, onReply, isRoot }: { n: TeamNoteRow; members: string[]; onChange: () => void; onReply?: () => void; isRoot: boolean }) {
  const [editing, setEditing] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); onChange(); } catch (e) { setErr(errorMessage(e)); } };
  if (n.deleted) return <div className="text-2xs text-text-tertiary italic">Note deleted{n.deleted_by ? ` by ${n.deleted_by}` : ''}.</div>;
  return (
    <div className="text-xs">
      <div className="flex flex-wrap items-center gap-x-2 text-2xs text-text-tertiary">
        <span className="text-text-secondary font-semibold">{n.author}</span><span>{stamp(n.created_at)}</span>
        {n.edited_at && <span title={`edited ${stamp(n.edited_at)}${n.edits ? ` · ${n.edits} earlier version${n.edits === 1 ? '' : 's'} kept` : ''}`}>(edited)</span>}
        {isRoot && n.resolved_at && <span className="inline-flex items-center gap-0.5 text-green"><CheckCircle2 className="w-3 h-3" />resolved by {n.resolved_by}</span>}
        <span className="ml-auto flex items-center gap-2">
          {onReply && <button type="button" onClick={onReply} className="hover:text-bloomberg">Reply</button>}
          {isRoot && <button type="button" onClick={() => act(() => call(`/api/v1/team/notes/${n.id}/resolve`, 'POST', { resolved: !n.resolved_at }))}
            className="hover:text-bloomberg inline-flex items-center gap-0.5" aria-label={n.resolved_at ? 'Reopen thread' : 'Resolve thread'}>
            {n.resolved_at ? <><RotateCcw className="w-3 h-3" />Reopen</> : <><CheckCircle2 className="w-3 h-3" />Resolve</>}</button>}
          {n.mine && <button type="button" onClick={() => setEditing(true)} className="hover:text-bloomberg" aria-label="Edit note"><Pencil className="w-3 h-3" /></button>}
          {n.mine && <button type="button" onClick={() => { if (window.confirm('Delete this note? Its text is removed; the record that it existed stays.')) void act(() => call(`/api/v1/team/notes/${n.id}`, 'DELETE')); }}
            className="hover:text-red" aria-label="Delete note"><Trash2 className="w-3 h-3" /></button>}
        </span>
      </div>
      {editing ? <Composer members={members} initial={n.text} placeholder="Edit your note" submitLabel="Save" autoFocus onCancel={() => setEditing(false)}
        onSend={async (t) => { await call(`/api/v1/team/notes/${n.id}`, 'PUT', { text: t }); setEditing(false); onChange(); }} />
        : <Body text={n.text} members={members} />}
      <ErrorBox msg={err} />
    </div>
  );
}

/** Threads on one target (an instrument, a screen, a panel) inside the current fund. */
export function TeamThreads({ target, title = 'Team discussion', onChange }: { target: string; title?: string; onChange?: () => void }) {
  const members = useMembers();
  const [threads, setThreads] = useState<TeamThread[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [replyTo, setReplyTo] = useState<number | null>(null);
  const [showResolved, setShowResolved] = useState(false);
  const load = useCallback(() => call(`/api/v1/team/notes?target=${encodeURIComponent(target)}`).then((j) => { setThreads(j.threads); setErr(null); onChange?.(); })
    .catch((e) => setErr(errorMessage(e))), [target, onChange]);
  useEffect(() => { void load(); }, [load]);
  const post = async (text: string, parent_id?: number) => {
    try { await call('/api/v1/team/notes', 'POST', { target, text, parent_id }); setReplyTo(null); await load(); } catch (e) { setErr(errorMessage(e)); throw e; }
  };
  const open = (threads ?? []).filter((t) => !t.resolved_at), resolved = (threads ?? []).filter((t) => t.resolved_at);
  const shown = showResolved ? threads ?? [] : open;
  return (
    <Panel title={`${title} · ${targetLabel(target)}`} right={resolved.length > 0 && (
      <button type="button" onClick={() => setShowResolved(!showResolved)} className="text-[10px] text-text-tertiary hover:text-text-primary">
        {showResolved ? 'Hide' : 'Show'} {resolved.length} resolved</button>)}>
      <Composer members={members} placeholder="Start a thread for the team…" onSend={(t) => post(t)} />
      <ErrorBox msg={err} />
      {!threads ? <Loading label="Loading discussion…" /> : shown.length === 0
        ? <div className="text-2xs text-text-tertiary mt-2">{threads.length ? 'All threads here are resolved.' : 'No discussion yet.'}</div> : (
        <ul className="mt-2 space-y-3">{shown.map((t) => (
          <li key={t.id} className={cn('border-l-2 pl-2', t.resolved_at ? 'border-green/40 opacity-75' : 'border-bloomberg/40')}>
            <NoteLine n={t} members={members} onChange={load} isRoot onReply={() => setReplyTo(replyTo === t.id ? null : t.id)} />
            {t.replies.length > 0 && <ul className="mt-1.5 space-y-1.5 pl-3">{t.replies.map((r) => (
              <li key={r.id} className="flex gap-1"><CornerDownRight className="w-3 h-3 mt-0.5 shrink-0 text-text-tertiary" />
                <div className="flex-1"><NoteLine n={r} members={members} onChange={load} isRoot={false} /></div></li>))}</ul>}
            {replyTo === t.id && <div className="mt-1.5 pl-3"><Composer members={members} placeholder={`Reply to ${t.author}…`} submitLabel="Reply" autoFocus
              onCancel={() => setReplyTo(null)} onSend={(text) => post(text, t.id)} /></div>}
          </li>))}</ul>)}
    </Panel>
  );
}

/** DESK — your inbox (mentions, replies to you) and the fund's recent discussion. */
export function DeskView() {
  const members = useMembers();
  const [inbox, setInbox] = useState<{ items: InboxItem[]; unread: number } | null>(null);
  const [feed, setFeed] = useState<TeamNoteRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const [i, f] = await Promise.all([call('/api/v1/team/inbox'), call('/api/v1/team/feed?limit=60')]);
      setInbox(i); setFeed(f.notes); setErr(null); setTeamUnread(i.unread ?? 0);
    } catch (e) { setErr(errorMessage(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const read = async (ids?: number[]) => { try { await call('/api/v1/team/inbox/read', 'POST', { ids: ids ?? [] }); await load(); } catch (e) { setErr(errorMessage(e)); } };
  const Target = ({ t }: { t: string }) => { const h = targetHash(t);
    return h ? <a href={h} className="text-bloomberg hover:underline">{targetLabel(t)}</a> : <span className="text-text-secondary">{targetLabel(t)}</span>; };
  return (
    <div className="space-y-3">
      <ErrorBox msg={err} />
      <div className="grid lg:grid-cols-2 gap-3">
        <Panel title={`Inbox${inbox ? ` · ${inbox.unread} unread` : ''}`} right={inbox && inbox.unread > 0 &&
          <button type="button" onClick={() => read()} className="text-[10px] text-text-tertiary hover:text-text-primary">Mark all read</button>}>
          {!inbox ? <Loading label="Loading your inbox…" /> : inbox.items.length === 0
            ? <div className="text-2xs text-text-tertiary">Nothing for you yet. Colleagues reach you here with @{'{your username}'} or by replying to your notes.</div> : (
            <ul className="space-y-2">{inbox.items.map((i) => (
              <li key={i.id} className={cn('text-xs border-l-2 pl-2', i.read_at ? 'border-border opacity-70' : 'border-bloomberg')}>
                <div className="flex flex-wrap items-center gap-x-2 text-2xs text-text-tertiary">
                  <span className="text-text-secondary font-semibold">{i.author}</span>
                  <span>{i.kind === 'mention' ? 'mentioned you on' : 'replied to you on'}</span><Target t={i.target} /><span>{stamp(i.created_at)}</span>
                  {!i.read_at && <button type="button" onClick={() => read([i.id])} className="ml-auto hover:text-text-primary">Mark read</button>}
                </div>
                <Body text={i.text} members={members} />
              </li>))}</ul>)}
        </Panel>
        <Panel title="Recent discussion in this fund">
          {!feed ? <Loading label="Loading…" /> : feed.length === 0 ? <div className="text-2xs text-text-tertiary">No discussion yet.</div> : (
            <ul className="space-y-2">{feed.map((n) => (
              <li key={n.id} className="text-xs">
                <div className="flex flex-wrap items-center gap-x-2 text-2xs text-text-tertiary">
                  <span className="text-text-secondary font-semibold">{n.author}</span><span>{n.parent_id ? 'replied on' : 'on'}</span><Target t={n.target} />
                  <span>{stamp(n.created_at)}</span>{n.resolved_at && <span className="text-green">resolved</span>}
                </div>
                <Body text={n.text} members={members} />
              </li>))}</ul>)}
        </Panel>
      </div>
      <TeamThreads target="desk" title="Desk discussion" onChange={load} />
    </div>
  );
}
