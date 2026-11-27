/**
 * Enter AAII sentiment weeks by hand. aaii.com blocks automated downloads (since Nov 2026) and its history is a paid
 * member benefit; each week's bullish / neutral / bearish shares are on its public survey page, so a person copies them
 * here. Paste rows from AAII's table ("11/26/2026 38.2% 30.1% 31.7%") — one or many weeks.
 * Backend: /api/v1/sentiment/aaii/weeks (api/aaii_store.py).
 */
import { useState } from 'react';
import { apiCall } from '@/lib/http';
import { errorMessage } from '@/lib/errors';

export function AaiiEntry({ blocked }: { blocked: boolean }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await apiCall<{ saved: number; weeks: number }>('/api/v1/sentiment/aaii/weeks', 'POST', { paste: text });
      setMsg(`Saved ${r.saved} week(s); ${r.weeks} held. The panel shows them on its next refresh.`); setText('');
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  return (
    <div className="mt-2 text-2xs">
      {blocked && <p className="text-amber">aaii.com blocks automated downloads — these figures come from weeks entered by hand.</p>}
      <button type="button" className="text-bloomberg underline" onClick={() => setOpen((v) => !v)}>{open ? 'Close' : 'Enter AAII weeks by hand'}</button>
      {open && <div className="mt-1 space-y-1">
        <p className="text-text-tertiary">Copy rows from the results table on <a className="text-bloomberg" href="https://www.aaii.com/sentimentsurvey" target="_blank" rel="noreferrer">aaii.com/sentimentsurvey</a> (published Thursdays): date, then bullish, neutral, bearish in %.</p>
        <textarea aria-label="AAII weeks" className="w-full bg-surface-1 border border-border px-2 py-1 font-mono" rows={4}
          placeholder={'11/26/2026 38.2% 30.1% 31.7%'} value={text} onChange={(e) => setText(e.target.value)} />
        <button type="button" className="px-2 py-1 border border-bloomberg/60 text-bloomberg disabled:opacity-40" disabled={busy || !text.trim()} onClick={() => void save()}>Save weeks</button>
        {msg && <p className="text-green">{msg}</p>}
        {err && <p className="text-red">{err}</p>}
      </div>}
    </div>
  );
}
