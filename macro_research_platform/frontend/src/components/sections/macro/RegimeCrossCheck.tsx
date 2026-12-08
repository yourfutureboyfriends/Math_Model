/**
 * The Signal Regime beside the macro model's call for the US (GET /api/v1/model/world), so two regimes on one page
 * are never left to contradict each other silently: the signal regime scores current indicator and market signals,
 * the macro model fits growth and inflation factors to monthly releases, and when they disagree the page says so.
 */
import { useEffect, useState } from 'react';
import { fmtProbability } from '@/utils/format';
import type { WorldModelRow } from '@/types/model';

const key = (s?: string | null) => (s ?? '').trim().toLowerCase().split(/[\s_-]+/)[0];

export function RegimeCrossCheck({ signalRegime }: { signalRegime?: string | null }) {
  const [row, setRow] = useState<WorldModelRow | null>(null);
  useEffect(() => {
    let alive = true;
    fetch('/api/v1/model/world').then((r) => (r.ok ? r.json() : null))
      .then((j: { economies?: WorldModelRow[] } | null) => {
        const us = j?.economies?.find((e) => e.economy?.id === 'us' && e.available);
        if (alive) setRow(us ?? null);
      })
      .catch(() => undefined);                                       // optional: the panel stands without it
    return () => { alive = false; };
  }, []);
  if (!row || !signalRegime) return null;
  const agree = key(row.regime) === key(signalRegime);
  const p = row.probabilities ?? {};
  const second = Object.entries(p).filter(([k]) => k !== row.regime).sort((a, b) => b[1] - a[1])[0];
  const mine = Object.entries(p).find(([k]) => key(k) === key(signalRegime));
  return (
    <div className={`mt-2 px-2 py-1.5 text-2xs border ${agree ? 'border-border-subtle text-text-tertiary' : 'border-amber/40 text-text-secondary'}`}
      data-testid="regime-cross-check">
      <span className="font-semibold">Macro model (US, monthly data to {row.factor_as_of}): </span>
      {agree ? (
        <>agrees: {row.regime} {fmtProbability(p[row.regime])}.</>
      ) : (
        <>
          says <b>{row.regime}</b> {fmtProbability(p[row.regime])}
          {mine ? <> ({mine[0]} {fmtProbability(mine[1])})</> : second ? <> (next: {second[0]} {fmtProbability(second[1])})</> : null}.
          {' '}The two read different evidence: this panel scores current indicator and market signals; the macro model fits
          growth and inflation factors to monthly releases. A disagreement often marks a transition.
        </>
      )}
    </div>
  );
}
