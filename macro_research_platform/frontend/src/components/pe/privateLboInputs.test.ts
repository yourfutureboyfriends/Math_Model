import { describe, expect, it } from 'vitest';
import { type PendingPrivate, privateLboInputs } from './peShared.lib';

const base: PendingPrivate = { name: 'SOLAR', currency: 'EUR', identity: { jurisdiction: 'FR', registry: 'fr_sirene', number: '519666820' } };
const fr = [{ metric: 'revenue', value: 8858, currency: 'EUR', units: 'currency units', period: 'FY 2017', scope: 'not stated (company accounts)', kind: 'filed_financial_statements', source: "Recherche d'entreprises", extraction: 'provider-structured field' },
  { metric: 'net_income', value: 1682, currency: 'EUR', units: 'currency units', period: 'FY 2017', source: "Recherche d'entreprises" },
  { metric: 'revenue', value: 7000, currency: 'EUR', units: 'currency units', period: 'FY 2016', source: "Recherche d'entreprises" }];

describe('privateLboInputs', () => {
  it('uses the latest compatible filed figure with its period, currency, kind and source', () => {
    const r = privateLboInputs({ ...base, financial_evidence: fr });
    expect(r.revenue).toBe(8858);
    expect(r.sources.revenue).toContain('FY 2017 EUR, filed financial statements'); expect(r.sources.revenue).toContain('not LTM');
    expect(r.ebitda).toBeNull(); expect(r.sources.ebitda).toContain('reports no EBITDA');
  });
  it('keeps an incompatible currency blank and says why — no conversion', () => {
    const r = privateLboInputs({ ...base, currency: 'USD', financial_evidence: fr });
    expect(r.revenue).toBeNull(); expect(r.sources.revenue).toContain('EUR (FY 2017) and this model is USD; no conversion is applied');
  });
  it('keeps non-currency units blank', () => {
    const r = privateLboInputs({ ...base, financial_evidence: [{ ...fr[0], units: 'thousands' }] });
    expect(r.revenue).toBeNull(); expect(r.sources.revenue).toContain('in thousands');
  });
  it('prefers analyst-entered shortlist figures and carries their stated basis', () => {
    const r = privateLboInputs({ ...base, revenue: 12_000, ebitda: 2_100, value_sources: { revenue: { basis: 'filed', source: 'FY2025 accounts', as_of: '2025-12-31' } }, financial_evidence: fr });
    expect(r.revenue).toBe(12_000); expect(r.sources.revenue).toContain('basis: filed; FY2025 accounts; as of 2025-12-31');
    expect(r.ebitda).toBe(2_100); expect(r.sources.ebitda).toContain('basis not stated');
  });
  it('with no evidence everything stays blank and required; nothing from a template or market', () => {
    const r = privateLboInputs(base);
    expect(r).toEqual({ revenue: null, ebitda: null, sources: { revenue: 'not entered — required', ebitda: 'not entered — required' } });
  });
});
