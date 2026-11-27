/**
 * Lessons from earlier signed-off post-mortems on the same name (any share class), shown while writing or reviewing a
 * pitch on it. Nothing shows when there are none. Backend: /api/v1/post-mortems/lessons (api/post_mortems.lessons_for).
 */
import { useEffect, useState } from 'react';
import { apiCall } from '@/lib/http';
import { signedPct } from '@/lib/format';

type Past = { pitch_id: number; symbol: string; verdict_label: string; errors: string[]; lessons: string[]; author: string;
  signed_off: string; signed_excess: number | null };

export function PastLessons({ symbol }: { symbol: string }) {
  const [rows, setRows] = useState<Past[]>([]);
  const s = symbol.trim().toUpperCase();
  useEffect(() => {
    setRows([]);
    if (!/^[A-Z0-9][A-Z0-9.\-=^]{0,19}$/.test(s)) return;
    let alive = true;
    const t = setTimeout(() => {                          // wait for the typing to stop
      apiCall<{ post_mortems: Past[] }>(`/api/v1/post-mortems/lessons?symbol=${encodeURIComponent(s)}`)
        .then((r) => { if (alive) setRows(r.post_mortems); }).catch(() => undefined);
    }, 400);
    return () => { alive = false; clearTimeout(t); };
  }, [s]);
  if (!rows.length) return null;
  return (
    <div className="border border-amber/50 bg-amber/5 p-2 text-2xs space-y-1" role="note" aria-label={`Lessons from earlier pitches on ${s}`}>
      <div className="uppercase tracking-wider text-amber">Lessons from earlier pitches on {s}</div>
      {rows.map((r) => <div key={r.pitch_id}>
        <div className="text-text-secondary">#{r.pitch_id} {r.symbol} · {r.verdict_label}{r.signed_excess != null ? ` · ${signedPct(r.signed_excess)} against the benchmark` : ''}
          {r.errors.length ? ` · errors: ${r.errors.join(', ')}` : ''} · {r.author}, {r.signed_off}</div>
        <ul className="list-disc ml-4">{r.lessons.map((l) => <li key={l}>{l}</li>)}</ul>
      </div>)}
    </div>
  );
}
