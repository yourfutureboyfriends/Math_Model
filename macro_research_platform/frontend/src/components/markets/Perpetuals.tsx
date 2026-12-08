/**
 * Perpetuals — Enhanced Crypto Perp Monitor with Blotter Integration
 * Shows Deribit perp data: Mark, Index, Basis (USD+%), 8h & Annualized funding, Open Interest.
 * Signals: CASH_AND_CARRY (high funding → Short Perp + Long Spot), REVERSE_CARRY, NEUTRAL.
 * "Create Trade Idea" button stages a hedge directly into the blotter.
 */
import { useState } from 'react';
import { fixedDp, utcTimestamp } from '@/lib/format';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';
import { actorHeaders } from '@/lib/actor';
import { cn } from '@/lib/utils';

interface PerpQuote {
  instrument: string;
  asset?: string;
  mark?: number;
  index?: number;
  basis_usd?: number;
  basis_pct?: number;
  funding?: number;
  annualized_funding_pct?: number;
  signal?: 'CASH_AND_CARRY' | 'REVERSE_CARRY' | 'NEUTRAL';
  interest?: number;
  time?: number;
}

const SIGNAL_STYLE: Record<string, string> = {
  CASH_AND_CARRY: 'text-green border border-green/30 bg-green/10',
  REVERSE_CARRY: 'text-red border border-red/30 bg-red/10',
  NEUTRAL: 'text-text-secondary border border-border',
};

const SIGNAL_DESC: Record<string, string> = {
  CASH_AND_CARRY: 'Funding > 10% APR — consider Short Perp + Long Spot basis trade',
  REVERSE_CARRY: 'Funding < −5% APR — consider Long Perp + Short Spot',
  NEUTRAL: 'Funding in normal range — no structural carry opportunity',
};

function fmt(v: number | undefined, dp = 2): string {
  return v != null ? v.toLocaleString(undefined, { maximumFractionDigits: dp }) : '—';
}

function fmtFunding(v: number | undefined): string {
  if (v == null) return '—';
  const pct = fixedDp(v * 100, 4);
  return `${v >= 0 ? '+' : ''}${pct}%`;
}

export default function Perpetuals() {
  const { data, error } = useJSON<{ rows: PerpQuote[] }>('/api/v1/mkt/flow/perps', 60_000);
  const [staging, setStaging] = useState<string | null>(null);
  const [stageMsg, setStageMsg] = useState<Record<string, string>>({});

  const stageCarryTrade = async (row: PerpQuote) => {
    if (!row.asset || !row.signal) return;
    setStaging(row.instrument);

    const action = row.signal === 'CASH_AND_CARRY' ? 'SHORT' : 'LONG';
    const thesis = row.signal === 'CASH_AND_CARRY'
      ? `Cash-and-Carry: ${row.asset} funding at ${fmt(row.annualized_funding_pct, 2)}% APR. ` +
        `Short Perp (collect funding) + Long Spot (delta-neutral). Basis: ${fmt(row.basis_usd, 0)} USD.`
      : `Reverse Carry: ${row.asset} funding at ${fmt(row.annualized_funding_pct, 2)}% APR (negative). ` +
        `Long Perp + Short Spot to capture reverse basis.`;

    try {
      const r = await fetch('/api/v1/portfolio/trade-ideas', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...actorHeaders() },
        body: JSON.stringify({
          symbol: row.instrument,
          direction: action === 'SHORT' ? 'SHORT' : 'LONG',
          conviction: 'MEDIUM',
          thesis,
          book: 'Crypto',
          rationale: `Annualized funding: ${fmt(row.annualized_funding_pct, 2)}% | Signal: ${row.signal}`,
        }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setStageMsg(m => ({ ...m, [row.instrument]: `Failed (${r.status})` }));
      } else {
        setStageMsg(m => ({ ...m, [row.instrument]: data.duplicate ? 'Already in queue' : 'Staged ✓' }));
      }
    } catch {
      setStageMsg(m => ({ ...m, [row.instrument]: 'Failed' }));
    } finally {
      setStaging(null);
    }
  };

  if (!data) return error ? <ErrorBox msg={error} /> : <Loading />;

  return (
    <Panel title="Deribit perpetual futures — funding & basis monitor">
      <div className="text-[10px] text-text-secondary mb-2">
        Live mark/index from Deribit. Basis = Mark − Index. Annualized funding = 8h rate × 3 × 365. Updated every 60s.
      </div>
      <div className="mkt-table-scroll">
        <table className="w-full text-xs font-mono">
          <thead>
            <tr className="text-text-tertiary text-right border-b border-border-subtle">
              {['Instrument', 'Mark (USD)', 'Index', 'Basis (USD)', 'Basis (%)', 'Funding 8h', 'Funding APR', 'Open interest', 'Signal', 'Time (UTC)', ''].map(h => (
                <th key={h} className="p-2 font-normal text-left first:text-left">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.rows.map(row => (
              <tr key={row.instrument} className="border-t border-border-subtle hover:bg-surface-2/50">
                <td className="p-2 font-semibold text-text-primary">{row.instrument}</td>
                <td className="p-2 text-right">{fmt(row.mark, 0)}</td>
                <td className="p-2 text-right text-text-secondary">{fmt(row.index, 0)}</td>
                <td className={cn('p-2 text-right', (row.basis_usd ?? 0) >= 0 ? 'text-green' : 'text-red')}>
                  {row.basis_usd != null ? `${row.basis_usd >= 0 ? '+' : ''}${fmt(row.basis_usd, 0)}` : '—'}
                </td>
                <td className={cn('p-2 text-right', (row.basis_pct ?? 0) >= 0 ? 'text-green' : 'text-red')}>
                  {row.basis_pct != null ? `${row.basis_pct >= 0 ? '+' : ''}${fixedDp(row.basis_pct, 4)}%` : '—'}
                </td>
                <td className={cn('p-2 text-right', (row.funding ?? 0) >= 0 ? 'text-bloomberg' : 'text-red')}>
                  {fmtFunding(row.funding)}
                </td>
                <td className={cn('p-2 text-right font-semibold', (row.annualized_funding_pct ?? 0) >= 10 ? 'text-green' : (row.annualized_funding_pct ?? 0) <= -5 ? 'text-red' : 'text-text-primary')}>
                  {row.annualized_funding_pct != null ? `${row.annualized_funding_pct >= 0 ? '+' : ''}${fixedDp(row.annualized_funding_pct, 2)}%` : '—'}
                </td>
                <td className="p-2 text-right text-text-secondary">{row.interest?.toLocaleString() ?? '—'}</td>
                <td className="p-2">
                  {row.signal ? (
                    <span className={cn('text-[10px] px-1.5 py-0.5 rounded whitespace-nowrap', SIGNAL_STYLE[row.signal])}
                      title={SIGNAL_DESC[row.signal]}>
                      {row.signal}
                    </span>
                  ) : '—'}
                </td>
                <td className="p-2 text-right text-text-tertiary">{utcTimestamp(row.time)}</td>
                <td className="p-2">
                  {row.signal && row.signal !== 'NEUTRAL' && (
                    <button
                      disabled={staging === row.instrument}
                      onClick={() => stageCarryTrade(row)}
                      className="text-[10px] text-bloomberg hover:underline disabled:opacity-40 whitespace-nowrap"
                    >
                      {stageMsg[row.instrument] ?? (staging === row.instrument ? '…' : '→ Trade idea')}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.rows.some(r => r.signal && r.signal !== 'NEUTRAL') && (
        <div className="mt-3 space-y-1">
          {data.rows.filter(r => r.signal && r.signal !== 'NEUTRAL').map(r => (
            <div key={r.instrument} className={cn('text-[10px] rounded px-2 py-1', SIGNAL_STYLE[r.signal!])}>
              <span className="font-semibold">{r.signal} — {r.instrument}:</span> {SIGNAL_DESC[r.signal!]}
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}
