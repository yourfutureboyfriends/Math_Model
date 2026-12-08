import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QuantMlUpgrades } from '@/components/ml/QuantMlUpgrades';
import { MacroInstitutionalPulseSection } from '@/components/sections/macro/MacroInstitutionalPulseSection';

vi.mock('@/lib/http', () => ({
  apiCall: vi.fn(async (url: string) => {
    if (url.includes('/ml/institutional/capabilities')) {
      return {
        neural_architecture: {
          pytorch_available: true,
          macro_tft_versions: [1, 2, 3],
          v3_blocks: ['ReversibleInstanceNorm (RevIN + level context)', 'ExponentialMIDASEncoder'],
          losses: ['DifferentiablePortfolioLoss', 'PinballQuantileLoss'],
        },
        tabular_challengers: {
          quantile_lightgbm: { available: true, kind: 'distributional_gbdt' },
          elasticnet_beta: { available: true, kind: 'sparse_linear_calibrated' },
        },
        uncertainty_and_validation: {
          conformal: ['AdaptiveConformalInference (ACI + vol-scaled)', 'EnbPI'],
          calibration: ['BetaCalibrator'],
          validation: ['CombinatorialPurgedCV (CPCV)', 'DeflatedSharpeRatio (DSR)', 'PBO'],
          promotion_gate: 'TwoStagePromotionGate',
          econometric_upgrades: ['MacroRegimeHMM expanding walk-forward'],
        },
        promotion_bridge: { eligible: true, model_id: 'macro-tft-v3', signals: { SPY: -0.35, TLT: 0.42 } },
        institutional_feature_domains: {
          domain_count: 5,
          feature_count: 24,
          domains: { funding_repo: ['ofr_sofr_effr_bps'], vol_surface: ['cboe_vix_vix3m_ratio'] },
          recorded_snapshot_days: 12,
          latest_snapshot_date: '2026-12-08',
        },
      };
    }
    if (url.includes('/ml/institutional/evaluate-gate')) {
      return {
        stage_a: { passed: true, holds: [], relative_brier_gain: 0.03, dsr: { valid: true, dsr: 0.96, sr_threshold_annual: 0.65 } },
        stage_b: { passed: true, holds: [], live_months: 8, ece: 0.035, empirical_coverage: 0.88 },
      };
    }
    return {
      as_of: '2026-12-08',
      base_currency: 'USD',
      funding_stress: {
        available: true,
        stress_regime: 'WATCH',
        spreads_bps: { sofr_minus_effr: 17.5, gcf_minus_triparty: 12.0, sofr_minus_tgcr: 4.5 },
      },
      vol_surface: {
        available: true,
        term_structure: { vix_1m: 16.5, vix_3m: 18.0, vix_to_vix3m_ratio: 0.917, regime: 'CONTANGO_CARRY' },
        tail_and_vol_of_vol: { skew: 146.5, vvix: 94.0, tail_regime: 'STEEP_CRASH_SKEW' },
      },
      global_sovereigns: {
        available: true,
        sources_ok: ['US_Treasury', 'Japan_MOF_JGB'],
        ranked: [{ country: 'Japan', currency: 'JPY', unhedged_10y_pct: 1.15, fx_hedge_pickup_bps: 400, hedged_10y_pct: 5.15, spread_vs_domestic_bps: 85 }],
      },
      institutional_feeds: { configured_count: 5, domains: { macro_vintages: { configured: true } } },
      promoted_ml: { eligible: true, model_id: 'macro-tft-v3', signals: { SPY: -0.35, TLT: 0.42 } },
    };
  }),
}));

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

async function flush(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe('QuantMlUpgrades & MacroInstitutionalPulseSection', () => {
  it('renders the Quant NN & Risk UQ workbench tab with 2-stage gate results', async () => {
    await act(async () => {
      root.render(<QuantMlUpgrades />);
    });
    await flush();
    expect(host.textContent).toContain('v3 Ready');
    expect(host.textContent).toContain('Stage A · Paper Allocation');
    expect(host.textContent).toContain('PASSED');
    expect(host.textContent).toContain('ofr_sofr_effr_bps');
  });

  it('renders the Institutional Macro Pulse command strip with live OFR/CBOE/FXWB/ML cards', async () => {
    await act(async () => {
      root.render(<MacroInstitutionalPulseSection />);
    });
    await flush();
    expect(host.textContent).toContain('Institutional Macro Pulse');
    expect(host.textContent).toContain('WATCH');
    expect(host.textContent).toContain('CONTANGO CARRY');
    expect(host.textContent).toContain('Japan 5.15%');
    expect(host.textContent).toContain('PROMOTED');
    expect(host.textContent).toContain('SWPM');
  });
});
