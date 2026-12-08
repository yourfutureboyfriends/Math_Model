import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  CdswView, DlvView, FiattrView, FxwbView, GwirpView,
  MacroRiskOpsView, RepoStressView, SwpmView, VolSurfaceView,
} from './MacroDeskViews';

vi.mock('@/lib/http', () => ({
  apiCall: vi.fn(async (url: string) => {
    if (url.includes('/desk/dlv')) {
      return {
        available: true, contract: 'ZN', delivery_date: '2027-03-31', days_to_delivery: 113,
        futures_price: 110.5, repo_rate_pct: 4.5, futures_dv01_per_100: 0.072,
        ctd: { rank: 1, is_ctd: true, cusip: '912828A', coupon_pct: 4.25, maturity_date: '2034-05-15',
          clean_price: 98.2, conversion_factor: 0.87, gross_basis_32nds: 5.1, carry: 0.1,
          net_basis_32nds: 1.9, implied_repo_pct: 4.82, repo_spread_bps: 32.0, hedge_ratio_contracts_per_100k: 0.87 },
        basket: [{ rank: 1, is_ctd: true, cusip: '912828A', coupon_pct: 4.25, maturity_date: '2034-05-15',
          clean_price: 98.2, conversion_factor: 0.87, gross_basis_32nds: 5.1, carry: 0.1,
          net_basis_32nds: 1.9, implied_repo_pct: 4.82, repo_spread_bps: 32.0, hedge_ratio_contracts_per_100k: 0.87 }],
      };
    }
    if (url.includes('/desk/swpm')) {
      return {
        currency: 'USD', notional: 10000000, pay_receive: 'receive_fixed', fixed_rate_pct: 4.45,
        par_swap_rate_pct: 4.45, spread_to_par_bps: 0, fixed_leg_pv: 3500000, floating_leg_pv: 3500000,
        npv: 0, dv01: -7900, pv01_abs: 7900, convexity_1bp2: 12.5,
        key_rate_dv01: { '2Y': -100, '5Y': -800, '10Y': -7000, '30Y': 0 },
        shock_grid_pnl: { '-100bp': 820000, '+100bp': -760000 },
      };
    }
    if (url.includes('/desk/cdsw')) {
      return {
        direction: 'buy_protection', notional: 10000000, quoted_spread_bps: 150, coupon_bps: 100,
        hazard_rate_pct: 2.5, risky_pv01: 4.4, upfront_pct: 2.2, upfront_cash: 220000,
        cs01: 4400, jump_to_default_pnl: 5780000, cds_cash_basis_bps: null,
        default_curve: [{ tenor: '5Y', survival_prob: 0.8825, cum_default_prob: 0.1175 }],
      };
    }
    if (url.includes('/desk/global-wirp')) {
      return {
        available: true, central_bank: 'ECB', current_rate_pct: 2.5, terminal_rate_pct: 1.9, total_priced_bps: -60,
        meetings: [{ meeting_date: '2027-01-28', implied_rate_pct: 2.35, move_bps: -15, cumulative_bps: -15,
          prob_hike_pct: 0, prob_cut_pct: 60, prob_hold_pct: 40 }],
      };
    }
    if (url.includes('/desk/fx-hedged-wb')) {
      return {
        base_currency: 'USD',
        sovereigns: [{ country: 'Japan', currency: 'JPY', unhedged_10y_pct: 1.15, fx_hedge_pickup_bps: 400,
          hedged_10y_pct: 5.15, spread_vs_domestic_bps: 85, hedge_basis: 'cip_short_rate_diff' }],
      };
    }
    if (url.includes('/desk/funding-stress')) {
      return {
        available: true, source: 'OFR_Short_Term_Funding_Monitor_v1', as_of: '2026-12-07',
        stress_regime: 'WATCH', stress_flags: ['SOFR-EFFR wide (+18.0bp)'],
        spreads_bps: { sofr_minus_effr: 18.0, sofr_minus_tgcr: 5.0, gcf_minus_triparty: 11.0 },
        series: { sofr: { mnemonic: 'FNYR-SOFR-A', as_of: '2026-12-07', value: 4.51, change: 0.04 } },
      };
    }
    if (url.includes('/desk/vol-surface')) {
      return {
        available: true, source: 'CBOE_Official_Vol_CSVs',
        term_structure: { vix9d: 14.2, vix_1m: 15.8, vix_3m: 17.5, vix_6m: 18.9, vix_to_vix3m_ratio: 0.903, vix3m_minus_vix: 1.7, regime: 'CONTANGO_CARRY' },
        tail_and_vol_of_vol: { skew: 147.2, vvix: 92.4, tail_regime: 'STEEP_CRASH_SKEW' },
        quotes: { VIX: { as_of: '2026-12-07', close: 15.8, change_1d: -0.4, pctile_1y: 38, min_1y: 11.5, max_1y: 32.0 } },
      };
    }
    if (url.includes('/risk/macro-sensitivities')) {
      return { total_dv01: -12500, total_cs01: 3100 };
    }
    if (url.includes('/data/institutional-feeds')) {
      return { configured_count: 5, domains: { macro_vintages: { configured: true, provider: 'ALFRED' } } };
    }
    if (url.includes('/accounting/cash')) {
      return { cash_balances: { USD: 2500000, EUR: 400000 } };
    }
    return {
      nav: 10000000, total_pnl: 198000, total_return_bps: 198, reconciles_exactly: true,
      components_pnl: { fi_carry: 18500, fx_hedge: 21000 },
      components_bps: { fi_carry: 18.5, fx_hedge: 21.0 },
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

describe('MacroDeskViews (DLV, SWPM, CDSW, GWIRP, FXWB, FIATTR, REPO, VOLS, MRSK)', () => {
  it('renders all nine Bloomberg macro desk, repo stress, vol surface, and risk ops views', async () => {
    const cases: Array<[JSX.Element, string]> = [
      [<DlvView key="dlv" />, '912828A'],
      [<SwpmView key="swpm" />, 'Key-Rate DV01 Profile'],
      [<CdswView key="cdsw" />, 'Implied Hazard Rate'],
      [<GwirpView key="gwirp" />, '2027-01-28'],
      [<FxwbView key="fxwb" />, '5.15%'],
      [<FiattrView key="fiattr" />, 'EXACT'],
      [<RepoStressView key="repo" />, 'FNYR-SOFR-A'],
      [<VolSurfaceView key="vols" />, 'CONTANGO CARRY'],
      [<MacroRiskOpsView key="mrsk" />, 'macro_vintages'],
    ];

    for (const [el, expected] of cases) {
      await act(async () => {
        root.render(el);
      });
      await flush();
      expect(host.textContent).toContain(expected);
    }
  });
});
