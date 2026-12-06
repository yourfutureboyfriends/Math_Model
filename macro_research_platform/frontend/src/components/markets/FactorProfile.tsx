// Factor profile: five style scores (0–100 within the sector) — value, quality, growth, momentum, low volatility —
// with what the platform's own signal lab found for each. Describes a stock; not a return forecast.
import { cn } from '@/lib/utils';
import { fixedDp } from '@/lib/format';
import { Panel } from './shared';
import { useJSON } from './shared.lib';
import {
  FACTOR_SHORT, type FactorProfileResponse, type FactorVerdict, type MetricUnit,
  fmtMetric, testsSummary, verdictText,
} from './FundamentalScreener.lib';

const barTone = (v: number) => (v >= 67 ? 'bg-green/70' : v <= 33 ? 'bg-red/60' : 'bg-text-tertiary/60');
const verdictTone: Record<FactorVerdict, string> = {
  'supported': 'border-green/50 text-green', 'weak': 'border-amber/50 text-amber',
  'no evidence': 'border-border text-text-tertiary', 'not tested': 'border-border text-text-tertiary',
};

/** Five tiny bars (V Q G M L). `scores` maps factor key → 0–100 or null. */
export function FactorBars({ scores, className }: { scores: Record<string, number | null | undefined> | null | undefined; className?: string }) {
  if (!scores || FACTOR_SHORT.every(([k]) => scores[k] == null)) return <span className="text-text-tertiary text-[10px]">—</span>;
  return (
    <span className={cn('inline-flex items-end gap-[3px]', className)} aria-label="Factor profile">
      {FACTOR_SHORT.map(([k, s, label]) => {
        const v = scores[k];
        return (
          <span key={k} className="inline-flex flex-col items-center" title={`${label}: ${v == null ? 'not enough data' : `${fixedDp(v, 0)} of 100 in its sector`}`}>
            <span className="w-2 h-4 bg-surface-3 flex items-end"><span className={cn('w-2', v == null ? '' : barTone(v))} style={{ height: `${v == null ? 0 : Math.max(6, v)}%` }} /></span>
            <span className="text-[8px] leading-none text-text-tertiary mt-px">{s}</span>
          </span>
        );
      })}
    </span>
  );
}

const UNIT_OF: Record<string, MetricUnit> = {
  earnings_yield: 'pct', fcf_yield: 'pct', ev_ebit: 'x', pb: 'x', roic: 'pct', roe: 'pct', gp_to_assets: 'pct', fcf_margin: 'pct',
  piotroski: 'score', accruals: 'pct', net_debt_to_ebitda: 'x', revenue_growth: 'pct', revenue_cagr_3y: 'pct', eps_growth: 'pct',
  op_margin_change: 'pct', ret_12_1: 'pct', off_52w_high: 'pct', ret_6m: 'pct', volatility: 'pct',
};

/** The full profile for one stock (stock pages). Renders nothing for stocks the screener doesn't cover. */
export function FactorProfileCard({ symbol }: { symbol: string }) {
  const { data, error } = useJSON<FactorProfileResponse>(`/api/v1/mkt/fscreen/profile/${encodeURIComponent(symbol)}`);
  if (error || !data || !data.available) return null;      // not a covered US SEC filer, or the table isn't built: stay quiet
  return (
    <Panel title={`Factor profile — ${data.sector}, ${data.peers.toLocaleString()} companies`}>
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-3">
        {data.factors.map((f) => (
          <div key={f.key} className="min-w-0">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-xs text-text-primary">{f.label}</span>
              <span className="font-mono text-sm text-text-primary">{f.score == null ? '—' : fixedDp(f.score, 0)}</span>
            </div>
            <div className="h-1.5 bg-surface-3 mt-1"><div className={cn('h-1.5', f.score == null ? '' : barTone(f.score))} style={{ width: `${f.score ?? 0}%` }} /></div>
            <ul className="mt-2 space-y-0.5 text-[10px]">
              {f.components.map((c) => (
                <li key={c.metric} className="flex justify-between gap-2 text-text-tertiary">
                  <span className="truncate" title={`${c.direction === 'lower' ? 'Lower' : 'Higher'} counts as more ${f.label.toLowerCase()}`}>{c.direction === 'lower' ? '↓ ' : ''}{c.label}</span>
                  <span className="font-mono whitespace-nowrap text-text-secondary">{fmtMetric(c.value, UNIT_OF[c.metric] ?? 'num')}{c.sector_pct != null && <span className="text-text-tertiary"> · {fixedDp(c.sector_pct, 0)}</span>}</span>
                </li>))}
            </ul>
            <span className={cn('inline-block mt-2 px-1.5 py-0.5 border text-[10px]', verdictTone[f.evidence.verdict])} title={testsSummary(f.evidence.tests)}>{verdictText(f.evidence.verdict)}</span>
          </div>))}
      </div>
      <p className="text-[10px] text-text-tertiary mt-3">
        Scores describe the stock&rsquo;s style against its sector (0 = least, 100 = most); they are not a return forecast. Small figures after each value are
        sector percentiles; ↓ marks components where lower counts as more. The evidence tag is what the platform&rsquo;s stock signal lab (ALPHA) found when it tested
        the matching signal on past S&amp;P index members (hover for t-statistics). Figures as of {data.period_end}{data.currency && data.currency !== 'USD' ? `, reported in ${data.currency}` : ''}.
      </p>
    </Panel>
  );
}
