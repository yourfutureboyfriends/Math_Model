// Quant NN, Risk-Coupled Losses, Conformal UQ & 2-Stage DSR/PBO Gate Workbench Tab (with ECharts Graphics)
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { apiCall } from '@/lib/http';
import { fixedDp } from '@/lib/format';
import { errorMessage } from '@/lib/errors';
import { Panel, Stat } from '@/components/ml/ui/Controls';
import { EChart } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { Surface3D } from '@/components/charts/Visuals3D';

/** Standard normal CDF via Abramowitz–Stegun rational approximation for analytical DSR surface. */
function normCdf(z: number): number {
  const t = 1 / (1 + 0.2316419 * Math.abs(z));
  const d = 0.3989422804 * Math.exp((-z * z) / 2);
  const p = d * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return z >= 0 ? 1 - p : p;
}

const DSR_TRIAL_GRID = [1, 3, 8, 20, 50, 120] as const;
const DSR_SHARPE_GRID = [0.4, 0.8, 1.1, 1.4, 1.8, 2.2] as const;

interface CapabilitiesResp {
  neural_architecture: {
    pytorch_available: boolean;
    macro_tft_versions: number[];
    v3_blocks: string[];
    losses: string[];
  };
  tabular_challengers: Record<string, { available: boolean; kind: string }>;
  uncertainty_and_validation: {
    conformal: string[];
    calibration: string[];
    validation: string[];
    promotion_gate: string;
    econometric_upgrades: string[];
  };
  promotion_bridge: {
    eligible: boolean;
    model_id?: string | null;
    as_of?: string | null;
    reason?: string;
    signals?: Record<string, number>;
  };
  institutional_feature_domains: {
    domain_count: number;
    feature_count: number;
    domains: Record<string, string[]>;
    recorded_snapshot_days: number;
    latest_snapshot_date: string | null;
  };
}

interface GateEvalResp {
  stage_a: {
    passed: boolean;
    holds: string[];
    relative_brier_gain: number;
    dsr: { valid: boolean; sharpe_annual?: number; dsr?: number; sr_threshold_annual?: number };
  };
  stage_b: {
    passed: boolean;
    holds: string[];
    live_months: number;
    ece: number;
    empirical_coverage: number;
  };
}

interface DieboldLiLiveResp {
  available: boolean;
  source?: string;
  as_of?: string;
  lambda_decay?: number;
  rmse_bps?: number;
  current_factors?: { level_pct: number; slope_pct: number; curvature_pct: number };
  maturities_yr?: number[];
  fitted_latest_pct?: number[];
  forecasts_pct?: Record<string, number[]>;
  carry_rolldown?: Array<{ tenor_yr: number; fitted_yield_pct: number; carry_bps: number; rolldown_12m_bps: number; total_carry_roll_bps: number }>;
  error?: string;
}

interface ModelCatalogResp {
  suite: string;
  models: Array<{ id: string; name: string; citation: string; endpoint: string; domain: string }>;
}

const inp = 'rounded-md bg-surface-2 border border-border px-2 py-1 text-xs font-mono text-text-primary w-24';

export function QuantMlUpgrades() {
  const [caps, setCaps] = useState<CapabilitiesResp | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [snapMsg, setSnapMsg] = useState<string | null>(null);
  const [busySnap, setBusySnap] = useState(false);
  const theme = useChartTheme();

  // Interactive 2-stage gate lab inputs
  const [sharpe, setSharpe] = useState('1.40');
  const [trials, setTrials] = useState('8');
  const [brierGain, setBrierGain] = useState('0.030');
  const [liveMonths, setLiveMonths] = useState('8');
  const [ece, setEce] = useState('0.035');
  const [coverage, setCoverage] = useState('0.88');
  const [driftAlarm, setDriftAlarm] = useState(false);
  const [gateRes, setGateRes] = useState<GateEvalResp | null>(null);
  const [dlLive, setDlLive] = useState<DieboldLiLiveResp | null>(null);
  const [dlBusy, setDlBusy] = useState(false);
  const [catalog, setCatalog] = useState<ModelCatalogResp | null>(null);
  const [aciRes, setAciRes] = useState<{
    next_interval: { lower: number; upper: number; alpha_t: number; sizing_multiplier: number; empirical_coverage: number | null };
    observations: number;
  } | null>(null);

  const runAciDemo = useCallback(async () => {
    setErr(null);
    try {
      const yTrue = Array.from({ length: 48 }, (_, i) => (i < 24 ? 0.6 : 1.8) * Math.sin(i * 0.7));
      const yHat = yTrue.map(() => 0.0);
      const sigmas = yTrue.map((_, i) => (i < 24 ? 1.0 : 2.5));
      setAciRes(
        await apiCall('/api/v1/ml/institutional/aci-calibrate', 'POST', {
          alpha: 0.10,
          gamma: 0.04,
          window: 30,
          y_true: yTrue,
          y_hat: yHat,
          sigmas,
          next_y_hat: 0.0,
          next_sigma: 2.5,
        }),
      );
    } catch (e) {
      setErr(errorMessage(e));
    }
  }, []);

  const loadCaps = useCallback(async () => {
    setErr(null);
    try {
      setCaps(await apiCall<CapabilitiesResp>('/api/v1/ml/institutional/capabilities'));
    } catch (e) {
      setErr(errorMessage(e));
    }
  }, []);

  const evalGate = useCallback(async () => {
    setErr(null);
    try {
      const res = await apiCall<GateEvalResp>('/api/v1/ml/institutional/evaluate-gate', 'POST', {
        annual_sharpe: Number(sharpe) || 1.2,
        n_trials: Math.max(1, Number(trials) || 5),
        relative_brier_gain: Number(brierGain) || 0.02,
        live_months: Number(liveMonths) || 6,
        ece: Number(ece) || 0.04,
        empirical_coverage: Number(coverage) || 0.88,
        drift_alarm_active: driftAlarm,
        pit_verified: true,
      });
      setGateRes(res);
    } catch (e) {
      setErr(errorMessage(e));
    }
  }, [sharpe, trials, brierGain, liveMonths, ece, coverage, driftAlarm]);

  const captureSnapshot = useCallback(async () => {
    setBusySnap(true);
    setSnapMsg(null);
    try {
      const res = await apiCall<{ available: boolean; feature_count?: number; domains_ok?: string[]; as_of?: string }>(
        '/api/v1/ml/institutional/snapshot-features',
        'POST',
      );
      setSnapMsg(
        res.available
          ? `Recorded ${res.feature_count ?? 0} PIT features (${(res.domains_ok ?? []).join(', ')}) for ${res.as_of ?? 'today'}.`
          : 'Upstream feeds unreachable (offline mode) — no snapshot written.',
      );
      void loadCaps();
    } catch (e) {
      setSnapMsg(`Snapshot failed: ${errorMessage(e)}`);
    } finally {
      setBusySnap(false);
    }
  }, [loadCaps]);

  const loadDieboldLi = useCallback(async () => {
    setDlBusy(true);
    try {
      const [dl, cat] = await Promise.all([
        apiCall<DieboldLiLiveResp>('/api/v1/models/diebold-li/live').catch(() => null),
        apiCall<ModelCatalogResp>('/api/v1/models/catalog').catch(() => null),
      ]);
      if (dl && typeof dl.available === 'boolean') setDlLive(dl);
      if (cat && Array.isArray(cat.models)) setCatalog(cat);
    } finally {
      setDlBusy(false);
    }
  }, []);

  useEffect(() => {
    void loadCaps();
    void evalGate();
    void loadDieboldLi();
  }, [loadCaps, evalGate, loadDieboldLi]);

  // ECharts 1: 2-Stage Gate Scorecard Visual (normalized % of threshold)
  const gateOption = useMemo<EChartsCoreOption | null>(() => {
    if (!gateRes) return null;
    const dsrPct = Math.min(100, Math.max(0, (gateRes.stage_a.dsr.dsr ?? 0) * 100));
    const brierPct = Math.min(100, Math.max(0, (gateRes.stage_a.relative_brier_gain / 0.03) * 100));
    const monthsPct = Math.min(100, Math.max(0, (gateRes.stage_b.live_months / 6) * 100));
    const calPct = Math.min(100, Math.max(0, (1 - gateRes.stage_b.ece) * 100));
    const covPct = Math.min(100, Math.max(0, gateRes.stage_b.empirical_coverage * 100));
    const metrics = [
      { label: 'DSR Prob', val: Number(fixedDp(dsrPct, 1)), ok: dsrPct >= 95 },
      { label: 'Brier Skill', val: Number(fixedDp(brierPct, 1)), ok: gateRes.stage_a.relative_brier_gain >= 0.01 },
      { label: 'Live Tenure', val: Number(fixedDp(monthsPct, 1)), ok: gateRes.stage_b.live_months >= 6 },
      { label: 'Calibration (1−ECE)', val: Number(fixedDp(calPct, 1)), ok: gateRes.stage_b.ece <= 0.05 },
      { label: 'ACI Coverage', val: Number(fixedDp(covPct, 1)), ok: gateRes.stage_b.empirical_coverage >= 0.85 },
    ];
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 44, top: 10, bottom: 16, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { ...ax, type: 'value', min: 0, max: 100, axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      yAxis: {
        ...ax,
        type: 'category',
        inverse: true,
        data: metrics.map((m) => m.label),
        axisLine: { show: false },
        splitLine: { show: false },
      },
      series: [
        {
          name: 'Gate Readiness',
          type: 'bar',
          barMaxWidth: 14,
          data: metrics.map((m) => ({
            value: m.val,
            itemStyle: {
              borderRadius: [0, 4, 4, 0],
              color: m.ok ? alpha(theme.green, 0.82) : alpha(theme.amber, 0.82),
            },
          })),
          label: { show: true, position: 'right', formatter: '{c}%', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        },
      ],
    };
  }, [gateRes, theme]);

  // ECharts 2: Institutional PIT Feature Domains Bar Chart
  const domainsOption = useMemo<EChartsCoreOption | null>(() => {
    const doms = caps?.institutional_feature_domains.domains;
    if (!doms) return null;
    const entries = Object.entries(doms).sort((a, b) => b[1].length - a[1].length);
    if (!entries.length) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 36, top: 8, bottom: 18, containLabel: true },
      toolbox: { show: false },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { ...ax, type: 'value', minInterval: 1 },
      yAxis: {
        ...ax,
        type: 'category',
        inverse: true,
        data: entries.map(([k]) => k.replace(/_/g, ' ')),
        axisLine: { show: false },
        splitLine: { show: false },
      },
      series: [
        {
          name: 'Series Count',
          type: 'bar',
          barMaxWidth: 14,
          data: entries.map(([, feats], i) => ({
            value: feats.length,
            itemStyle: { borderRadius: [0, 4, 4, 0], color: theme.series[i % theme.series.length] },
          })),
          label: { show: true, position: 'right', fontSize: 10, fontFamily: theme.mono, color: theme.textStrong },
        },
      ],
    };
  }, [caps?.institutional_feature_domains.domains, theme]);

  // 3D Deflated Sharpe Ratio Overfitting Landscape (Bailey & Lopez de Prado 2014)
  const dsrSurface = useMemo(() => {
    const tObs = Math.max(24, (Number(liveMonths) || 8) * 21);
    const euler = 0.5772156649;
    const zMatrix = DSR_TRIAL_GRID.map((n) => {
      // Expected max null Sharpe across N independent trials (extreme value scaling)
      const srStar = n <= 1 ? 0 : Math.sqrt(2 * Math.log(n)) - (Math.log(Math.log(n) + 1) + euler) / (2 * Math.sqrt(2 * Math.log(n)));
      const srStarAnnual = Math.max(0, srStar) * Math.sqrt(252 / tObs);
      return DSR_SHARPE_GRID.map((sr) => {
        const z = ((sr - srStarAnnual) * Math.sqrt(tObs - 1)) / Math.sqrt(Math.max(0.25, 1 + 0.5 * sr * sr));
        return normCdf(z) * 100;
      });
    });
    return {
      xLabels: DSR_SHARPE_GRID.map((s) => `SR ${fixedDp(s, 1)}`),
      yLabels: DSR_TRIAL_GRID.map((n) => `${n} trials`),
      zMatrix,
    };
  }, [liveMonths]);

  return (
    <div className="space-y-3">
      {err && (
        <div className="ml-panel"><div className="ml-panel-body text-xs text-amber">{err}</div></div>
      )}

      {/* Live Diebold-Li 3D Yield Curve Forecast & Institutional Quant Model Catalog */}
      <Panel
        title="Institutional Econometric, Volatility & Term-Structure Model Suite"
        sub="HAR-RV · GJR-GARCH(1,1)-t · Diebold-Li (2006) · DCC-GARCH · Rockafellar-Uryasev Mean-CVaR · Minnesota BVAR · EM-Kalman DFM · ABG Growth-at-Risk · Meta-Labeling · DLinear/PatchTST"
        actions={
          <button type="button" className="ml-btn" disabled={dlBusy} onClick={() => void loadDieboldLi()}>
            {dlBusy ? 'Fitting Live Curve…' : 'Refresh Live Diebold-Li Fit'}
          </button>
        }
      >
        <div className="space-y-3">
          {dlLive?.available && dlLive.maturities_yr && dlLive.fitted_latest_pct && dlLive.forecasts_pct && (
            <div className="space-y-2.5">
              {dlLive.current_factors && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs font-mono">
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">NS Level (L_t)</div>
                    <div className="text-sm font-semibold text-text-primary">{fixedDp(dlLive.current_factors.level_pct, 2)}%</div>
                  </div>
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">NS Slope (S_t)</div>
                    <div className="text-sm font-semibold text-bloomberg">{fixedDp(dlLive.current_factors.slope_pct, 2)}%</div>
                  </div>
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">NS Curvature (C_t)</div>
                    <div className="text-sm font-semibold text-text-primary">{fixedDp(dlLive.current_factors.curvature_pct, 2)}%</div>
                  </div>
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">Fit RMSE · λ</div>
                    <div className="text-sm font-semibold text-green">{fixedDp(dlLive.rmse_bps ?? 0, 1)} bp · {fixedDp(dlLive.lambda_decay ?? 0.73, 2)}</div>
                  </div>
                </div>
              )}
              <Surface3D
                title="Live 3D Diebold-Li US Treasury Yield Curve Forecast Surface"
                subtitle={`Official US Treasury Par Curve (${dlLive.as_of ?? 'latest'}) · Spot → 12M VAR(1) projection`}
                xLabels={dlLive.maturities_yr.map((m) => (m < 1 ? `${Math.round(m * 12)}M` : `${fixedDp(m, 0)}Y`))}
                yLabels={['Spot', ...Object.keys(dlLive.forecasts_pct)]}
                zMatrix={[dlLive.fitted_latest_pct, ...Object.values(dlLive.forecasts_pct)]}
                xTitle="Maturity"
                yTitle="Horizon"
                zUnit="%"
                zDecimals={2}
                palette="cyber"
                height={250}
              />
            </div>
          )}

          {catalog && catalog.models.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 text-xs">
              {catalog.models.map((m) => (
                <div key={m.id} className="rounded-lg border border-border-subtle bg-surface-1 p-2.5 space-y-0.5">
                  <div className="font-semibold text-text-primary">{m.name}</div>
                  <div className="text-[10px] text-text-tertiary">{m.citation}</div>
                  <div className="text-[10px] font-mono text-bloomberg truncate">{m.endpoint}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </Panel>

      {caps && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <Stat
              label="PyTorch MacroTFT"
              value={caps.neural_architecture.pytorch_available ? `v${Math.max(...caps.neural_architecture.macro_tft_versions)} Ready` : 'Unavailable'}
              delta={`${caps.neural_architecture.v3_blocks.length} v3 blocks · ${caps.neural_architecture.losses.length} losses`}
            />
            <Stat
              label="Tabular Challengers"
              value={`${Object.values(caps.tabular_challengers).filter((c) => c.available).length} / ${Object.keys(caps.tabular_challengers).length}`}
              delta="Quantile LGBM · ElasticNet · Plugins"
            />
            <Stat
              label="Institutional ML Features"
              value={`${caps.institutional_feature_domains.feature_count} series`}
              delta={`${caps.institutional_feature_domains.domain_count} domains · ${caps.institutional_feature_domains.recorded_snapshot_days} PIT days`}
            />
            <Stat
              label="Promotion Bridge"
              value={caps.promotion_bridge.eligible ? 'ELIGIBLE' : 'FAIL-CLOSED'}
              delta={caps.promotion_bridge.eligible ? (caps.promotion_bridge.model_id ?? 'promoted') : (caps.promotion_bridge.reason ?? 'awaiting gate')}
            />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <Panel title="Neural Architecture v3 & Portfolio-Coupled Objectives" sub="RevIN, MIDAS mixed-frequency, iTransformer cross-domain attention, quantile & Sharpe/Rank-IC heads">
              <div className="space-y-3 text-xs">
                <div>
                  <div className="text-2xs uppercase tracking-wide text-text-tertiary mb-1.5">Active v3 Neural Blocks</div>
                  <div className="flex flex-wrap gap-1.5">
                    {caps.neural_architecture.v3_blocks.map((b) => (
                      <span key={b} className="rounded-md border border-border-subtle bg-surface-2 px-2 py-0.5 font-mono text-[11px] text-text-primary">
                        {b}
                      </span>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="text-2xs uppercase tracking-wide text-text-tertiary mb-1.5">Objectives &amp; Regularizers</div>
                  <div className="flex flex-wrap gap-1.5">
                    {caps.neural_architecture.losses.map((l) => (
                      <span key={l} className="rounded-md border border-bloomberg/30 bg-bloomberg/10 px-2 py-0.5 font-mono text-[11px] text-bloomberg">
                        {l}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </Panel>

            <Panel title="Small-N Challengers, Conformal UQ & Econometrics" sub="Distributional GBDT, non-stationary ACI/EnbPI, CPCV/DSR/PBO, walk-forward HMM & HAC Probit">
              <table className="w-full text-[11px] font-mono mb-3">
                <thead>
                  <tr className="border-b border-border text-text-tertiary text-left">
                    <th className="py-1">Challenger</th>
                    <th className="py-1">Family</th>
                    <th className="py-1 text-right">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(caps.tabular_challengers).map(([k, v]) => (
                    <tr key={k} className="border-b border-border-subtle">
                      <td className="py-1.5 font-medium">{k}</td>
                      <td className="py-1.5 text-text-tertiary">{v.kind.replace(/_/g, ' ')}</td>
                      <td className="py-1.5 text-right">
                        <span className={`rounded px-1.5 py-0.5 text-[10px] ${v.available ? 'bg-green/10 text-green' : 'bg-surface-2 text-text-tertiary'}`}>
                          {v.available ? 'INSTALLED' : 'OPTIONAL'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="space-y-1 text-[11px] font-mono text-text-secondary">
                <div><span className="text-text-tertiary">Conformal UQ:</span> {caps.uncertainty_and_validation.conformal.join(' · ')}</div>
                <div><span className="text-text-tertiary">Calibration:</span> {caps.uncertainty_and_validation.calibration.join(' · ')}</div>
                <div><span className="text-text-tertiary">Validation:</span> {caps.uncertainty_and_validation.validation.join(' · ')}</div>
                <div><span className="text-text-tertiary">Econometrics:</span> {caps.uncertainty_and_validation.econometric_upgrades.join(' · ')}</div>
              </div>
            </Panel>
          </div>
        </>
      )}

      <Panel
        title="2-Stage Institutional Promotion Gate Simulator (DSR / PBO / ACI)"
        sub="Test Stage A (PIT research -> paper allocation) and Stage B (live calibration + ACI coverage + CUSUM -> core scaling)"
      >
        <form
          className="flex flex-wrap gap-2 items-end mb-3 text-2xs"
          onSubmit={(e) => { e.preventDefault(); void evalGate(); }}
        >
          <label className="flex flex-col gap-0.5 text-text-tertiary">Annual Sharpe<input className={inp} value={sharpe} onChange={(e) => setSharpe(e.target.value)} /></label>
          <label className="flex flex-col gap-0.5 text-text-tertiary">Trials Tested<input className={inp} value={trials} onChange={(e) => setTrials(e.target.value)} /></label>
          <label className="flex flex-col gap-0.5 text-text-tertiary">Rel Brier Gain<input className={inp} value={brierGain} onChange={(e) => setBrierGain(e.target.value)} /></label>
          <label className="flex flex-col gap-0.5 text-text-tertiary">Live Months<input className={inp} value={liveMonths} onChange={(e) => setLiveMonths(e.target.value)} /></label>
          <label className="flex flex-col gap-0.5 text-text-tertiary">Live ECE<input className={inp} value={ece} onChange={(e) => setEce(e.target.value)} /></label>
          <label className="flex flex-col gap-0.5 text-text-tertiary">ACI Coverage<input className={inp} value={coverage} onChange={(e) => setCoverage(e.target.value)} /></label>
          <label className="flex items-center gap-1.5 text-text-secondary pb-1.5">
            <input type="checkbox" checked={driftAlarm} onChange={(e) => setDriftAlarm(e.target.checked)} />
            CUSUM Drift Alarm
          </label>
          <button type="submit" className="ml-btn" data-variant="primary">Evaluate 2-Stage Gate</button>
          <button type="button" className="ml-btn" onClick={() => void runAciDemo()}>Run Vol-Scaled ACI Check</button>
        </form>

        {aciRes && (
          <div className="mb-3 rounded-lg border border-bloomberg/30 bg-bloomberg/5 p-2.5 text-xs font-mono text-text-secondary flex flex-wrap items-center justify-between gap-2">
            <span>
              ACI ({aciRes.observations} obs, regime vol 1.0→2.5): interval{' '}
              <b className="text-text-primary">[{fixedDp(aciRes.next_interval.lower, 2)}, {fixedDp(aciRes.next_interval.upper, 2)}]</b> ·
              α_t <b>{fixedDp(aciRes.next_interval.alpha_t, 4)}</b> ·
              Coverage <b>{aciRes.next_interval.empirical_coverage != null ? `${fixedDp(aciRes.next_interval.empirical_coverage * 100, 1)}%` : '—'}</b>
            </span>
            <span className="rounded-md border border-bloomberg/40 bg-surface-1 px-2 py-0.5 text-bloomberg font-semibold">
              Sizing Mult {fixedDp(aciRes.next_interval.sizing_multiplier, 3)}×
            </span>
          </div>
        )}

        {gateRes && (
          <div className="space-y-3">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
              {gateOption && (
                <div className="lg:col-span-5 rounded-lg border border-border-subtle bg-surface-1 p-2">
                  <EChart height={168} ariaLabel="Two-stage promotion gate metric readiness chart" option={gateOption} />
                </div>
              )}
              <div className="lg:col-span-7 grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs font-mono">
                <div className={`rounded-lg border p-3 space-y-1.5 ${gateRes.stage_a.passed ? 'border-green/40 bg-green/5' : 'border-red/35 bg-red/5'}`}>
                  <div className="flex items-center justify-between">
                    <span className="text-text-tertiary">Stage A · Paper Allocation</span>
                    <span className={gateRes.stage_a.passed ? 'text-green font-semibold' : 'text-red font-semibold'}>
                      {gateRes.stage_a.passed ? 'PASSED' : 'HELD'}
                    </span>
                  </div>
                  <div>
                    DSR Probability: <b>{gateRes.stage_a.dsr.dsr != null ? fixedDp(gateRes.stage_a.dsr.dsr, 4) : '—'}</b> (threshold SR{' '}
                    {gateRes.stage_a.dsr.sr_threshold_annual != null ? fixedDp(gateRes.stage_a.dsr.sr_threshold_annual, 2) : '—'})
                  </div>
                  <div>Relative Brier Gain: <b>{fixedDp(gateRes.stage_a.relative_brier_gain * 100, 2)}%</b></div>
                  {gateRes.stage_a.holds.length > 0 && <div className="text-amber">Holds: {gateRes.stage_a.holds.join('; ')}</div>}
                </div>
                <div className={`rounded-lg border p-3 space-y-1.5 ${gateRes.stage_b.passed ? 'border-green/40 bg-green/5' : 'border-red/35 bg-red/5'}`}>
                  <div className="flex items-center justify-between">
                    <span className="text-text-tertiary">Stage B · Core Capital Scaling</span>
                    <span className={gateRes.stage_b.passed ? 'text-green font-semibold' : 'text-red font-semibold'}>
                      {gateRes.stage_b.passed ? 'PASSED' : 'HELD'}
                    </span>
                  </div>
                  <div>
                    Live Months: <b>{gateRes.stage_b.live_months}</b> · ECE: <b>{fixedDp(gateRes.stage_b.ece, 4)}</b> · ACI Coverage:{' '}
                    <b>{fixedDp(gateRes.stage_b.empirical_coverage * 100, 1)}%</b>
                  </div>
                  {gateRes.stage_b.holds.length > 0 && <div className="text-amber">Holds: {gateRes.stage_b.holds.join('; ')}</div>}
                </div>
              </div>
            </div>
            <Surface3D
              title="3D Deflated Sharpe Ratio (DSR) Overfitting Cliff"
              subtitle="Annual Sharpe × Multiple-Testing Trials → Out-of-Sample Skill Probability (%)"
              xLabels={dsrSurface.xLabels}
              yLabels={dsrSurface.yLabels}
              zMatrix={dsrSurface.zMatrix}
              xTitle="Annual SR"
              yTitle="Trials (N)"
              zUnit="%"
              zDecimals={1}
              palette="emerald"
              height={240}
            />
          </div>
        )}
      </Panel>

      {/* Live Diebold-Li 3D Yield Curve Forecast & Institutional Quant Model Catalog */}
      <Panel
        title="Institutional Econometric, Volatility & Term-Structure Model Suite"
        sub="HAR-RV · GJR-GARCH(1,1)-t · Diebold-Li (2006) · DCC-GARCH · Rockafellar-Uryasev Mean-CVaR · Minnesota BVAR · EM-Kalman DFM · ABG Growth-at-Risk · Meta-Labeling · DLinear/PatchTST"
        actions={
          <button type="button" className="ml-btn" disabled={dlBusy} onClick={() => void loadDieboldLi()}>
            {dlBusy ? 'Fitting Live Curve…' : 'Refresh Live Diebold-Li Fit'}
          </button>
        }
      >
        <div className="space-y-3">
          {dlLive?.available && dlLive.maturities_yr && dlLive.fitted_latest_pct && dlLive.forecasts_pct && (
            <div className="space-y-2.5">
              {dlLive.current_factors && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs font-mono">
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">NS Level (L_t)</div>
                    <div className="text-sm font-semibold text-text-primary">{fixedDp(dlLive.current_factors.level_pct, 2)}%</div>
                  </div>
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">NS Slope (S_t)</div>
                    <div className="text-sm font-semibold text-bloomberg">{fixedDp(dlLive.current_factors.slope_pct, 2)}%</div>
                  </div>
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">NS Curvature (C_t)</div>
                    <div className="text-sm font-semibold text-text-primary">{fixedDp(dlLive.current_factors.curvature_pct, 2)}%</div>
                  </div>
                  <div className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                    <div className="text-[10px] uppercase text-text-tertiary">Fit RMSE · λ</div>
                    <div className="text-sm font-semibold text-green">{fixedDp(dlLive.rmse_bps ?? 0, 1)} bp · {fixedDp(dlLive.lambda_decay ?? 0.73, 2)}</div>
                  </div>
                </div>
              )}
              <Surface3D
                title="Live 3D Diebold-Li US Treasury Yield Curve Forecast Surface"
                subtitle={`Official US Treasury Par Curve (${dlLive.as_of ?? 'latest'}) · Spot → 12M VAR(1) projection`}
                xLabels={dlLive.maturities_yr.map((m) => (m < 1 ? `${Math.round(m * 12)}M` : `${fixedDp(m, 0)}Y`))}
                yLabels={['Spot', ...Object.keys(dlLive.forecasts_pct)]}
                zMatrix={[dlLive.fitted_latest_pct, ...Object.values(dlLive.forecasts_pct)]}
                xTitle="Maturity"
                yTitle="Horizon"
                zUnit="%"
                zDecimals={2}
                palette="cyber"
                height={250}
              />
            </div>
          )}

          {catalog && catalog.models.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 text-xs">
              {catalog.models.map((m) => (
                <div key={m.id} className="rounded-lg border border-border-subtle bg-surface-1 p-2.5 space-y-0.5">
                  <div className="font-semibold text-text-primary">{m.name}</div>
                  <div className="text-[10px] text-text-tertiary">{m.citation}</div>
                  <div className="text-[10px] font-mono text-bloomberg truncate">{m.endpoint}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </Panel>

      {caps && (
        <Panel
          title="Institutional Macro ML Feature Domains (PIT Bridge)"
          sub="5 official public-data domains wired into terminal_inputs.py on a strict causal next-month publication schedule"
          actions={
            <button type="button" className="ml-btn" disabled={busySnap} onClick={() => void captureSnapshot()}>
              {busySnap ? 'Capturing…' : 'Capture PIT Feature Snapshot'}
            </button>
          }
        >
          {snapMsg && <div role="status" className="text-xs font-mono text-text-secondary mb-2">{snapMsg}</div>}
          {domainsOption && (
            <div className="mb-3 rounded-lg border border-border-subtle bg-surface-1 p-2">
              <EChart height={150} ariaLabel="Institutional ML feature counts by domain" option={domainsOption} />
            </div>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 text-xs font-mono">
            {Object.entries(caps.institutional_feature_domains.domains).map(([dom, feats]) => (
              <div key={dom} className="rounded-lg border border-border-subtle bg-surface-1 p-2.5">
                <div className="text-text-primary font-semibold mb-1">{dom.replace(/_/g, ' ')} ({feats.length})</div>
                <div className="text-[11px] text-text-tertiary break-words">{feats.join(', ')}</div>
              </div>
            ))}
          </div>
        </Panel>
      )}
    </div>
  );
}
