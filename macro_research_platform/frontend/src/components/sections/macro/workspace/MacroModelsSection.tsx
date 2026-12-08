// Models & uncertainty: one card per headline output (version, target, horizon, inputs, missing-input behaviour,
// limitations, validation) and the prospective nowcast evidence table against BEA GDP (chosen target vintage).
import { useMemo } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { fixedDp } from '@/lib/format';
import { openPanel } from '@/lib/commands';
import { setHubMode } from '@/lib/hubMode';
import { useStickyState } from '@/lib/stickyState';
import { Drawer, PanelHeader, States } from './shared';
import { WS_API, fmtNum, fmtTime, useWorkspaceJSON } from './shared.lib';

type MlCapsSummary = {
  neural_architecture?: { macro_tft_versions?: number[]; v3_blocks?: string[] };
  uncertainty_and_validation?: { conformal?: string[]; validation?: string[]; econometric_upgrades?: string[] };
  promotion_bridge?: { eligible?: boolean; reason?: string };
};

type Card = { name: string; output: string; output_type: string; target: string; horizon: string; inputs: string[];
              missing_input_behaviour: string; limitations: string; validation: string; panel: string };
type Models = { models: Record<string, Card>; model_version: string; material_thresholds: Record<string, number>; units: Record<string, string> };
type Rec = { value: number; recorded_at: string; snapshot: number } | null;
type Evidence = { target: string; target_vintage: string; history_starts: string | null; note: string; realized_error: string | null;
                  rows: { quarter: string; model: string; first: Rec; last: Rec; records: number; status: string;
                          realized: { value: number; vintage_date: string } | null; error_pp: number | null }[] };

export function ModelCardView({ id, card, version }: { id: string; card: Card; version?: string }) {
  return (
    <article className="rounded-xl border border-border bg-surface-1 p-3 text-xs shadow-sm transition-colors hover:border-bloomberg/40" aria-label={`${card.name} model card`}>
      <div className="mb-2 flex items-center justify-between gap-2 border-b border-border-subtle pb-1.5">
        <h3 className="font-semibold text-text-primary">{card.name}</h3>
        <span className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] text-text-tertiary">{card.output_type}</span>
      </div>
      <dl className="grid grid-cols-[7.5rem_1fr] gap-x-2 gap-y-1 text-text-secondary">
        <dt className="text-text-tertiary">Output</dt><dd>{card.output} — <i>{card.output_type}</i></dd>
        <dt className="text-text-tertiary">Target · horizon</dt><dd>{card.target} · {card.horizon}</dd>
        <dt className="text-text-tertiary">Inputs</dt><dd>{card.inputs.join('; ')}</dd>
        <dt className="text-text-tertiary">Missing inputs</dt><dd>{card.missing_input_behaviour}</dd>
        <dt className="text-text-tertiary">Limitations</dt><dd>{card.limitations}</dd>
        <dt className="text-text-tertiary">Validation</dt><dd>{card.validation}</dd>
        {version && <><dt className="text-text-tertiary">Code/config</dt><dd className="font-mono">{version}</dd></>}
      </dl>
      <button type="button" className="mt-2 inline-flex items-center rounded border border-border-subtle bg-surface-2 px-2 py-0.5 text-2xs font-mono text-bloomberg hover:border-bloomberg" onClick={() => openPanel(card.panel)}>Open {id} panel ↗</button>
    </article>
  );
}

export function MacroModelsSection() {
  const models = useWorkspaceJSON<Models>(`${WS_API}/models`);
  const [vintage, setVintage] = useStickyState('macro.models.vintage', 'first');
  const evidence = useWorkspaceJSON<Evidence>(`${WS_API}/evidence/nowcast?target_vintage=${vintage}`);
  const mlCaps = useWorkspaceJSON<MlCapsSummary>('/api/v1/ml/institutional/capabilities');
  const theme = useChartTheme();

  const evidenceOption = useMemo<EChartsCoreOption | null>(() => {
    const rows = evidence.data?.rows ?? [];
    if (!rows.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 42, right: 16, top: 28, bottom: 26 },
      toolbox: { show: false },
      legend: { show: true, top: 0, left: 0 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { ...ax, type: 'category', data: rows.map((r) => `${r.quarter} (${r.model})`), splitLine: { show: false } },
      yAxis: { ...ax, type: 'value', axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      series: [
        {
          name: 'Last Nowcast',
          type: 'bar',
          barMaxWidth: 18,
          itemStyle: { color: alpha(theme.series[0], 0.8), borderRadius: [3, 3, 0, 0] },
          data: rows.map((r) => (r.last?.value != null ? Number(fixedDp(r.last.value, 2)) : null)),
        },
        {
          name: 'Realised GDP',
          type: 'bar',
          barMaxWidth: 18,
          itemStyle: { color: theme.accent, borderRadius: [3, 3, 0, 0] },
          data: rows.map((r) => (r.realized?.value != null ? Number(fixedDp(r.realized.value, 2)) : null)),
        },
      ],
    };
  }, [evidence.data?.rows, theme]);
  return (
    <div>
      <PanelHeader title="Models & Uncertainty" sub="what each output is, and what evidence exists" />
      <States load={models} empty={null}>
        {(m) => (
          <div className="grid md:grid-cols-2 gap-2">
            {Object.entries(m.models).map(([k, c]) => <ModelCardView key={k} id={k} card={c} version={m.model_version} />)}
          </div>
        )}
      </States>
      <Drawer summary="Score vs probability, disagreement vs uncertainty">
        <p>A <b>score</b> (regime confidence, composite signal) is not a calibrated probability. Only the recession output is a recalibrated probability.</p>
        <p>A <b>model range</b> (GDPNow vs NY Fed) is disagreement between two models, not a confidence or prediction interval.</p>
        <p><b>Historical fit</b> (walk-forward on revised data) is not <b>prospective performance</b>; the prospective record below starts with this server&apos;s first snapshot.</p>
      </Drawer>
      {mlCaps.data && (
        <div className="mt-2 rounded border border-border bg-surface-1 p-2.5 text-xs space-y-1">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-text-primary">Institutional ML &amp; Econometric Governance</span>
            <button type="button" className="text-2xs underline text-bloomberg" onClick={() => setHubMode('ml')}>Open ML Workbench ↗</button>
          </div>
          <div className="text-2xs font-mono text-text-secondary">
            Econometrics: {(mlCaps.data.uncertainty_and_validation?.econometric_upgrades ?? []).join(' · ') || 'Walk-forward HMM · HAC Probit'}
          </div>
          <div className="text-2xs font-mono text-text-secondary">
            Conformal &amp; Validation: {(mlCaps.data.uncertainty_and_validation?.conformal ?? []).join(', ')} | {(mlCaps.data.uncertainty_and_validation?.validation ?? []).join(', ')}
          </div>
          <div className="text-2xs font-mono text-text-tertiary">
            Promotion Bridge: {mlCaps.data.promotion_bridge?.eligible ? 'ELIGIBLE' : `FAIL-CLOSED (${mlCaps.data.promotion_bridge?.reason ?? 'awaiting 2-stage gate'})`}
          </div>
        </div>
      )}
      <div className="mt-3">
        <div className="flex items-center gap-2 mb-1">
          <h3 className="text-xs font-semibold">Nowcast evidence (prospective)</h3>
          <label className="text-2xs text-text-tertiary">target vintage <select value={vintage} onChange={(e) => setVintage(e.target.value)} className="bg-surface-2 border border-border">
            <option value="first">BEA first (advance) release</option><option value="latest">latest revised</option></select></label>
        </div>
        <States load={evidence} empty="No nowcast has been recorded by this server yet." isEmpty={(e) => e.rows.length === 0}>
          {(e) => (
            <div className="space-y-2.5 rounded-xl border border-border bg-surface-1 p-3">
              {e.realized_error && <p role="status" className="text-2xs text-amber">▲ Realised GDP unavailable ({e.realized_error}); every quarter shows as pending.</p>}
              {evidenceOption && <EChart height={185} ariaLabel="Prospective nowcast versus realised GDP" option={evidenceOption} />}
              <table className="w-full text-xs">
                <thead><tr className="text-2xs text-text-tertiary text-left"><th>Quarter</th><th>Model</th><th className="text-right">First recorded</th><th className="text-right">Last before target</th><th className="text-right">Realised</th><th className="text-right">Error (pp)</th><th>Status</th></tr></thead>
                <tbody>{e.rows.map((r) => (
                  <tr key={`${r.quarter}-${r.model}`} className="border-t border-border-subtle">
                    <td>{r.quarter}</td><td>{r.model}</td>
                    <td className="text-right font-mono" title={r.first ? fmtTime(r.first.recorded_at) : ''}>{fmtNum(r.first?.value)}</td>
                    <td className="text-right font-mono" title={r.last ? fmtTime(r.last.recorded_at) : ''}>{fmtNum(r.last?.value)}</td>
                    <td className="text-right font-mono">{r.realized ? `${fmtNum(r.realized.value)} (${r.realized.vintage_date})` : '—'}</td>
                    <td className="text-right font-mono">{fmtNum(r.error_pp)}</td>
                    <td>{r.status === 'matured' ? '● matured' : '○ pending'}</td>
                  </tr>))}</tbody>
              </table>
              <p className="text-2xs text-text-tertiary mt-1">Target: {e.target}. History starts {fmtTime(e.history_starts)}. {e.note}</p>
            </div>
          )}
        </States>
      </div>
    </div>
  );
}
