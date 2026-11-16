// Morning Brief Section + Phase 4A Format Library
// First thing a PM reads - actionable priorities, risks, conviction trades
// Fetches data from backend API - no hardcoded data

import { useEffect, useState } from 'react';
import { AlertTriangle, Calendar, Shield, Target, TrendingUp } from 'lucide-react';
import { fmtProbability } from '@/utils/format';
import { api } from '@/lib/apiClient';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import type { BriefDeliveryStatus, MorningBriefResponse } from '@/types/macro';
import { BriefChanges } from './workspace/BriefChanges';

interface Priority {
  type: string;
  severity?: string;
  priority: number;
  title: string;
  time?: string;
  date?: string;
  implication: string;
}

interface Risk {
  type: string;
  text: string;
  severity: 'WARNING' | 'INFO' | 'CRITICAL';
}

interface ConvictionTrade {
  ticker: string;
  direction: 'LONG' | 'SHORT';
  conviction: 'HIGH' | 'MEDIUM' | 'LOW';
  rr?: number;
  entry?: number;
  target?: number;
  stop?: number;
  thesis?: string;
  category?: string;
}

interface MorningBriefSectionData {
  date: string;
  regime: string;
  duration_months: number | null;
  confidence: number | null;
  priorities: Priority[];
  risks: Risk[];
  conviction_trades: ConvictionTrade[];
  position_modifier: number | null;
  model_caution: boolean;
  raw: MorningBriefResponse;
}

export function MorningBriefSection() {
  const [data, setData] = useState<MorningBriefSectionData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fetchMorningBrief = async () => {
      try {
        setLoading(true);
        // MorningBriefData is not generated from the backend schema yet; this is the shape it sends.
        const response = (await api.business.getMorningBrief()) as MorningBriefResponse;
        // Transform API response to component format
        const transformed: MorningBriefSectionData = {
          date: response.date || new Date().toISOString().split('T')[0],
          regime: response.regime ?? 'Unknown',
          duration_months: response.duration_months ?? null,
          confidence: response.confidence ?? null,
          priorities: (response.priorities ?? []).map((p, i) => ({
            type: typeof p === 'string' ? 'signal' : (p.type ?? 'signal'),
            severity: typeof p === 'string' ? undefined : p.severity,
            priority: i + 1,
            title: typeof p === 'string' ? p : p.title,
            implication: typeof p === 'string' ? '' : p.implication
          })),
          risks: (response.risks ?? []).map((r) => (typeof r === 'string'
            ? { type: 'market', text: r, severity: 'INFO' as const }
            : { type: r.type || 'market', text: r.text || '', severity: r.severity ?? 'INFO' })),
          conviction_trades: (response.conviction_trades ?? []).map((t) => ({
            ticker: t.ticker ?? t.asset ?? '',
            direction: t.direction,
            conviction: t.conviction,
            entry: t.entry,
            target: t.target,
            stop: t.stop,
            thesis: t.thesis || t.rationale
          })),
          position_modifier: response.position_modifier ?? null,
          model_caution: response.model_caution ?? false,
          raw: response,
        };
        setData(transformed);
      } catch (e) {
        console.error('[MorningBrief] Failed to fetch:', e);
        setError('Failed to load morning brief');
      } finally {
        setLoading(false);
      }
    };

    fetchMorningBrief();
  }, []);

  if (loading) {
    return (
      <div className="terminal-section">
        <div className="section-header">
          <span className="section-title">Daily brief</span>
          <span style={{ color: 'var(--text-tertiary)', fontSize: '11px' }}>
            — loading...
          </span>
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="terminal-section">
        <div className="section-header">
          <span className="section-title">Daily brief</span>
          <span style={{ color: 'var(--text-tertiary)', fontSize: '11px' }}>
            — {error || 'not available'}
          </span>
        </div>
      </div>
    );
  }

  const {
    date,
    regime,
    duration_months,
    confidence,
    priorities = [],
    risks = [],
    conviction_trades = [],
    position_modifier,
    model_caution,
  } = data;

  const getRegimeColor = (r: string) => {
    switch (r?.toLowerCase()) {
      case 'goldilocks': return 'text-green';
      case 'reflation': return 'text-amber';
      case 'stagflation': return 'text-red';
      case 'slowdown': return 'text-blue';
      default: return 'text-text-primary';
    }
  };

  const getRegimeBg = (r: string) => {
    switch (r?.toLowerCase()) {
      case 'goldilocks': return 'bg-green-dim border-green';
      case 'reflation': return 'bg-amber-dim border-amber';
      case 'stagflation': return 'bg-red-dim border-red';
      case 'slowdown': return 'bg-blue-dim border-blue';
      default: return 'bg-surface-1 border-border';
    }
  };

  const getPriorityIcon = (type: string) => {
    switch (type) {
      case 'calendar': case 'release': case 'earnings': return Calendar;
      case 'move': case 'change': return TrendingUp;
      case 'tension': return TrendingUp;
      default: return Target;
    }
  };

  return (
    <section className="terminal-section">
      {/* Bloomberg orange left border - editorial lead */}
      <div className="p-4 border-l-2 rounded-md border-amber bg-surface-2">
        {/* Header */}
        <div data-panel-header="" className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <span className="text-2xs text-amber font-bold uppercase tracking-wider">
              Daily Brief
            </span>
            <span className="text-text-tertiary text-xs">{date}</span>
            <BriefDelivery />
          </div>
          {model_caution && (
            <div className="flex items-center gap-1.5 px-2 py-1 bg-amber-dim rounded">
              <AlertTriangle className="w-3 h-3 text-amber" />
              <span className="text-2xs text-amber">Low Model Consensus</span>
            </div>
          )}
        </div>

        {/* Evidence-backed changes since the last stored snapshot (no LLM, no reconstruction) */}
        <BriefChanges />

        {/* Regime Status */}
        <div className="flex items-center gap-4 mb-4">
          <div className={`px-3 py-1.5 rounded border ${getRegimeBg(regime)}`}>
            <span className={`text-sm font-bold ${getRegimeColor(regime)}`}>
              {regime?.toUpperCase()}
            </span>
          </div>
          <div className="text-xs text-text-secondary">
            <span className="font-mono text-text-primary">{duration_months ?? '—'}</span> months ·
            <span className="font-mono text-text-primary">{fmtProbability(typeof confidence === 'number' && isFinite(confidence) ? confidence : null)}</span> confidence
          </div>
          {(typeof position_modifier === 'number' && isFinite(position_modifier) && position_modifier < 1.0) && (
            <div className="text-2xs text-amber bg-amber-dim px-2 py-1 rounded">
              Risk budget {fixedDp(position_modifier, 2)}× (composite model)
            </div>
          )}
        </div>

        {/* Today's Priorities */}
        {(priorities?.length ?? 0) > 0 && (
          <div className="mb-4">
            <div className="flex items-center gap-2 mb-2">
              <Target className="w-3.5 h-3.5 text-amber" />
              <span className="text-xs font-medium text-text-primary uppercase tracking-wider">
                Today's Priorities
              </span>
            </div>
            <div className="space-y-2">
              {(priorities ?? []).map((priority, idx) => {
                const Icon = getPriorityIcon(priority.type);
                return (
                  <div key={idx} className="flex items-start gap-3 p-2 bg-surface-1 rounded">
                    <span className={`font-mono font-bold ${priority.severity === 'HIGH' ? 'text-red' : priority.severity === 'LOW' ? 'text-text-tertiary' : 'text-amber'}`}>{idx + 1}</span>
                    <div className="flex-1">
                      <div className="flex items-center gap-2">
                        <Icon className="w-3 h-3 text-text-tertiary" />
                        <span className="text-sm font-medium text-text-primary">
                          {priority.title}
                        </span>
                        {priority.time && (
                          <span className="text-2xs text-text-tertiary font-mono">
                            {priority.time}
                          </span>
                        )}
                        {priority.date && priority.date !== date && (
                          <span className="text-2xs text-amber">
                            {priority.date}
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-text-secondary mt-0.5">
                        {priority.implication}
                      </p>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        <BriefFacts raw={data.raw} />

        {/* Key Risks */}
        {(risks?.length ?? 0) > 0 && (
          <div className="mb-4">
            <div className="flex items-center gap-2 mb-2">
              <Shield className="w-3.5 h-3.5 text-amber" />
              <span className="text-xs font-medium text-text-primary uppercase tracking-wider">
                Key Risks This Week
              </span>
            </div>
            <div className="space-y-1.5">
              {(risks ?? []).map((risk, idx) => (
                <div key={idx} className="flex items-start gap-2 text-sm">
                  <span className="text-amber mt-0.5">•</span>
                  <span className="text-text-secondary">{risk.text}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Conviction Trades */}
        {(conviction_trades?.length ?? 0) > 0 && (
          <div>
            <div className="flex items-center gap-2 mb-2">
              <TrendingUp className="w-3.5 h-3.5 text-amber" />
              <span className="text-xs font-medium text-text-primary uppercase tracking-wider">
                High-Conviction Ideas
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
              {(conviction_trades ?? []).map((trade, idx) => (
                <div
                  key={idx}
                  className={`p-2 bg-surface-1 rounded border-l-2 ${
                    trade.direction === 'LONG'
                      ? 'border-green'
                      : 'border-red'
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-mono font-bold text-text-primary">
                      {trade.direction === 'LONG' ? 'LONG' : 'SHORT'} {trade.ticker}
                    </span>
                    <span
                      className={`text-2xs px-1.5 py-0.5 rounded ${
                        trade.conviction === 'HIGH'
                          ? 'bg-green-dim text-green'
                          : trade.conviction === 'MEDIUM'
                          ? 'bg-amber-dim text-amber'
                          : 'bg-surface-3 text-text-tertiary'
                      }`}
                    >
                      {trade.conviction}
                    </span>
                  </div>
                  {trade.rr && (
                    <div className="text-xs text-text-secondary">
                      R/R {trade.rr != null ? fixedDp(trade.rr, 1) : '--'}x
                    </div>
                  )}
                  {trade.entry && trade.target && (
                    <div className="text-2xs text-text-tertiary">
                      ${trade.entry} → ${trade.target}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}


// Overnight moves, changes since the previous brief, today's releases, earnings and positioning (all from data).
function BriefFacts({ raw }: { raw: MorningBriefResponse | null }) {
  if (!raw) return null;
  const moves = raw.overnight ?? [];
  const diff = raw.sinceLastBrief;
  const rel = raw.todaysReleases ?? [];
  const earn = raw.earnings;
  const pos: NonNullable<MorningBriefResponse['positioning']> = raw.positioning ?? {};
  const tone = (v: number) => (v > 0 ? 'text-green' : v < 0 ? 'text-red' : 'text-text-secondary');
  return (
    <div className="mb-4 grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs">
      {moves.length > 0 && (
        <div className="p-2 bg-surface-1 rounded">
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Overnight &amp; latest session</div>
          <div className="grid grid-cols-2 gap-x-4">
            {moves.map((m) => (
              <div key={m.ticker} className="flex justify-between py-0.5" title={`${m.ticker}, ${m.as_of}; σ = vs its last 60 daily moves`}>
                <span className="text-text-secondary">{m.name}</span>
                <span className={`font-mono ${tone(m.change)}`}>{m.change > 0 ? '+' : ''}{fixedDp(m.change, 2)}{m.unit === 'bp' ? 'bp' : '%'}
                  {m.sigma != null && Math.abs(m.sigma) >= 1.5 && <span className="text-amber"> {m.sigma > 0 ? '+' : ''}{m.sigma}σ</span>}</span>
              </div>))}
          </div>
        </div>
      )}
      <div className="p-2 bg-surface-1 rounded space-y-2">
        <div>
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Since the last brief{diff?.since ? ` (${diff.since})` : ''}</div>
          {diff?.changes?.length ? diff.changes.map((c) => <div key={c.item} className="text-text-secondary">{c.text}</div>)
            : <div className="text-text-tertiary">{diff?.note ?? 'No material change in the model readings.'}</div>}
        </div>
        <div>
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Today's US releases</div>
          {rel.length ? rel.map((r) => (
            <div key={r.event} className="text-text-secondary"><span className="font-mono text-text-tertiary">{r.time_et}</span> {r.event}
              {r.forecast && <span className="text-bloomberg"> · cons. {r.forecast}</span>}{r.previous && <span className="text-text-tertiary"> · prev. {r.previous}</span>}</div>))
            : <div className="text-text-tertiary">None scheduled.</div>}
        </div>
        {earn?.available && (
          <div>
            <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Earnings this week</div>
            <div className="text-text-secondary">
              {earn.holdings?.length ? <span className="text-amber">Holdings: {earn.holdings.map((e) => `${e.symbol} ${String(e.datetime).slice(5, 10)}`).join(', ')}. </span> : 'No holdings report. '}
              Largest: {(earn.large_caps ?? []).slice(0, 6).map((e) => `${e.symbol} ${String(e.datetime).slice(5, 10)}`).join(', ') || '—'}
            </div>
          </div>
        )}
        <div>
          <div className="text-2xs text-text-tertiary uppercase tracking-wider mb-1">Positioning</div>
          <div className="text-text-secondary">
            {pos.aaii?.latest ? `AAII bull−bear ${pos.aaii.latest.spread > 0 ? '+' : ''}${pos.aaii.latest.spread} pts (${pos.aaii.spread_percentile}th pct). ` : ''}
            {pos.put_call?.latest ? `Equity put/call ${pos.put_call.latest.equity} (10d ${pos.put_call.equity_10d_avg}). ` : ''}
            {pos.cot_extremes?.length ? `CFTC extremes: ${pos.cot_extremes.map((c) => `${c.market} (${c.cot_index})`).join(', ')}.` : 'No CFTC extremes.'}
          </div>
        </div>
      </div>
    </div>
  );
}


/** Scheduled delivery of the brief (webhook / e-mail, configured in .env) and a "send now" button for PMs. */
function BriefDelivery() {
  const [st, setSt] = useState<BriefDeliveryStatus | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  useEffect(() => { fetch('/api/v1/brief/delivery').then((r) => (r.ok ? r.json() : null)).then(setSt).catch(() => setSt(null)); }, []);
  if (!st) return null;
  const channels = Object.entries(st.channels ?? {}).filter(([, on]) => on).map(([k]) => k);
  const sched = st.schedule ?? {};
  const send = async () => {
    setSending(true); setMsg(null);
    try {
      const r = await fetch('/api/v1/brief/send', { method: 'POST' });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
      setMsg(j.error ? j.error : `Sent: ${Object.entries(j.sent ?? {}).map(([k, ok]) => `${k} ${ok ? '✓' : '✗'}`).join(', ')}`);
    } catch (e) { setMsg(errorMessage(e)); } finally { setSending(false); }
  };
  return (
    <span className="text-2xs text-text-tertiary inline-flex items-center gap-2"
      title={channels.length ? undefined : st.how}>
      {sched.enabled ? `emailed/posted weekdays ${sched.time} ${String(sched.tz).split('/').pop()?.replace('_', ' ')}` : 'not scheduled'}
      {' · '}{channels.length ? `via ${channels.join(' + ')}` : 'no delivery channel set'}
      {st.last_sent && ` · last sent ${String(st.last_sent).replace('T', ' ').slice(0, 16)}`}
      {channels.length > 0 && (
        <button onClick={send} disabled={sending} className="px-1.5 py-0.5 border border-border hover:border-amber hover:text-amber disabled:opacity-40">
          {sending ? 'Sending…' : 'Send now'}</button>)}
      {msg && <span className="text-amber">{msg}</span>}
    </span>
  );
}
