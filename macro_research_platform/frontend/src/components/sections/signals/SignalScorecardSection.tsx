/**
 * SignalScorecardSection — Phase 4 signal backtesting track records.
 *
 * Shows a walk-forward backtest scorecard per price-reconstructable signal (momentum,
 * trend, VIX vol-regime) on the S&P 500: hit rate, forward return by state, the Sharpe/
 * max-drawdown of following the signal, and a confusion matrix. Reads
 * /api/v1/signals/backtest. Builds trust in signals by showing their real history.
 */
import { useCallback, useEffect, useState } from 'react';
import { BarList } from '@/components/ui/BarList';
import { Award, RefreshCw } from 'lucide-react';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';

interface StateStat { avg_forward_return: number; count: number; }
interface Scorecard {
  id: string; label: string; hit_rate: number; observations: number; horizon_days: number;
  strategy_sharpe: number; strategy_max_drawdown: number; strategy_total_return: number;
  forward_return_by_state: Record<string, StateStat>;
  confusion_matrix: Record<string, { Up: number; Down: number }>;
  governance_status?: 'PASS' | 'WEAK' | 'FAIL'; governance_reason?: string; buy_hold_sharpe?: number;
}
// which composite-score input each scorecard is the evidence for (api/handlers/dashboard_handler.py)
const ENSEMBLE_INPUT: Record<string, string> = { input_growth: 'growth signal', input_risk: 'risk-appetite signal', input_liquidity: 'liquidity signal', input_recession: 'recession input' };
interface Resp { available: boolean; reason?: string; period_days?: number; history_start?: string; methodology?: string; signals: Scorecard[]; }

const pct = (v: number, dp = 1) => `${v >= 0 ? '+' : ''}${fixedDp((v * 100), dp)}%`;
const hitTone = (h: number) => (h >= 0.6 ? 'text-green' : h >= 0.5 ? 'text-amber' : 'text-red');

export function SignalScorecardSection() {
  const [data, setData] = useState<Resp | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await fetch('/api/v1/signals/backtest');
      setData(r.ok ? await r.json() : { available: false, reason: `HTTP ${r.status}`, signals: [] });
    } catch (e) {
      setData({ available: false, reason: errorMessage(e) || 'failed', signals: [] });
    } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  return (
    <div id="signal-scorecard" className="terminal-section">
      <div className="section-header mb-3">
        <div className="section-header-left">
          <span className="section-tag"><Award className="w-3 h-3" /></span>
          <h2 className="section-title">Signal Performance</h2>
          {data?.available && <span className="section-meta">{data.history_start ? `since ${data.history_start}` : `${data.period_days}d`} · S&P 500</span>}
        </div>
        <button onClick={load} title="Refresh" aria-label="Refresh" className="p-1 text-text-tertiary hover:text-bloomberg">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {loading && !data && <div className="p-6 text-center text-sm text-text-secondary">Backtesting signals…</div>}
      {data && !data.available && (
        <div className="p-6 bg-surface-1 border border-border text-center text-sm text-text-secondary">{data.reason}</div>
      )}

      {data?.available && (
        <div className="space-y-3">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
            {data.signals.map((s) => (
              <div key={s.id} className="p-3 bg-surface-1 border border-border">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-sm font-medium text-text-primary">{s.label}</span>
                  <span className="text-2xs text-text-tertiary">{s.horizon_days}d fwd · {s.observations} obs</span>
                </div>
                {s.governance_status && (
                  <div className="text-2xs mb-1" title={`${s.governance_reason ?? ''}${s.buy_hold_sharpe != null ? ` · buy-and-hold Sharpe ${s.buy_hold_sharpe}` : ''}`}>
                    <span className={s.governance_status === 'FAIL' ? 'text-red' : s.governance_status === 'PASS' ? 'text-green' : 'text-amber'}>
                      {s.governance_status}{ENSEMBLE_INPUT[s.id] ? ` — ${ENSEMBLE_INPUT[s.id]} ${s.governance_status === 'FAIL' ? 'retired from' : s.governance_status === 'WEAK' ? 'at half weight in' : 'at full weight in'} the composite` : ''}
                    </span>
                  </div>
                )}
                <div className="flex items-baseline gap-2 mb-2">
                  <span className={`text-2xl font-mono font-bold ${hitTone(s.hit_rate)}`}>{fixedDp((s.hit_rate * 100), 0)}%</span>
                  <span className="text-2xs text-text-tertiary uppercase tracking-wider">hit rate</span>
                </div>
                <div className="grid grid-cols-3 gap-1 mb-2 text-center">
                  {[
                    ['Sharpe', fixedDp(s.strategy_sharpe, 2), s.strategy_sharpe >= 0.5 ? 'text-green' : 'text-text-primary'],
                    ['Max DD', pct(s.strategy_max_drawdown, 0), 'text-red'],
                    ['Total', pct(s.strategy_total_return, 0), s.strategy_total_return >= 0 ? 'text-green' : 'text-red'],
                  ].map(([l, v, tone]) => (
                    <div key={l as string} className="bg-surface-2 py-1">
                      <div className="text-2xs text-text-tertiary">{l}</div>
                      <div className={`text-xs font-mono font-bold ${tone}`}>{v}</div>
                    </div>
                  ))}
                </div>
                {/* Forward return by state — a working signal separates bullish from bearish */}
                <BarList diverging labelWidth="7.5rem" fmt={(v) => pct(v)}
                  data={(['BULLISH', 'NEUTRAL', 'BEARISH'] as const).filter((st) => s.forward_return_by_state[st]).map((st) => ({
                    label: st.charAt(0) + st.slice(1).toLowerCase(), value: s.forward_return_by_state[st]!.avg_forward_return,
                    sub: `n=${s.forward_return_by_state[st]!.count}`,
                    note: `${s.horizon_days}-day forward return after ${st.toLowerCase()} readings`,
                  }))} />
              </div>
            ))}
          </div>
          {data.methodology && (
            <div className="text-2xs text-text-tertiary p-2 border border-border-subtle bg-surface-1">
              <span className="uppercase tracking-wider text-text-secondary">Methodology: </span>{data.methodology}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
