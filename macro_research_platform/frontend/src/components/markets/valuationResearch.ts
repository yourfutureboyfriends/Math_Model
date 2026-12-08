import type { DcfResponse } from '@/types/markets/valuation';

const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
function historyMedian(values: unknown[] | undefined) {
  const x = (values ?? []).filter(finite).sort((a, b) => a - b);
  return x.length < 3 ? null : (x[Math.floor((x.length - 1) / 2)] + x[Math.floor(x.length / 2)]) / 2;
}

type Measure = { label: string; value: number | null; unit: string };
export function valuationResearch({ inputs: i, valuation: v }: DcfResponse) {
  const measures: Measure[] = [];
  const add = (label: string, value: number | null, unit: string) =>
    measures.push({label, value: finite(value) ? value : null, unit});
  const percent = (label: string, value: number | null) => add(label, value == null ? null : 100 * value, '%');
  if (v.model === 'fcff') {
    const a = v.assumptions;
    const margin = i.cyclical ? historyMedian(i.margin_history) : a.margin_now;
    const nopat = finite(margin) && finite(i.revenue) && finite(a.tax_now) ? i.revenue * margin * (1 - a.tax_now) : null;
    const steady = nopat != null && nopat > 0 && a.discount > 0 ? nopat / a.discount : null;
    add('No-growth operating value', steady == null ? null : steady / 1e6, (i.currency ?? 'Reporting currency') + ' m');
    percent('Share of selected enterprise value above no-growth value',
      steady != null && v.enterprise_value > 0 ? 1 - steady / v.enterprise_value : null);
    const marketEquity = i.market_cap_fin_ccy ?? (i.currency && i.currency === i.price_currency ? i.market_cap : null);
    const bridge = v.equity_value - v.enterprise_value;
    percent('Share of market equity above steady-state equity',
      steady != null && !v.equity_negative && finite(bridge) && finite(marketEquity) && marketEquity > 0
        ? 1 - (steady + bridge) / marketEquity : null);
    const roic = historyMedian(i.roic_history);
    add('Median historical ROIC (ex goodwill) less selected WACC', roic == null ? null : 100 * (roic - a.discount), 'pp');
    return {method: 'Operating earnings power', measures,
      basis: (i.cyclical ? 'Uses the median historical margin (at least three observations).' : 'Uses the selected starting operating margin.') +
        ' After-tax operating earnings are held flat and discounted at initial WACC. Assumes maintenance investment offsets depreciation. The residual includes every difference from the selected forecast.',
      source: 'Morgan Stanley Investment Management, Opportunities and Expectations; AQR, Quality Minus Junk (profitability context).'};
  }
  if (v.model === 'excess_return') {
    const a = v.assumptions, g = a.terminal_growth, k = a.cost_of_equity, roe = a.roe_terminal;
    const multiple = k > g && roe > 0 && roe >= g ? (roe - g) / (k - g) : null;
    add('Steady-state justified price / book', multiple, '×');
    const marketCap = i.market_cap_fin_ccy ?? (i.price_currency && i.currency === i.price_currency ? i.market_cap : null);
    add('Observed price / book', finite(marketCap) && marketCap > 0 && v.book_value > 0 ? marketCap / v.book_value : null, '×');
    percent('Sustainable distribution of earnings', multiple != null ? 1 - g / roe : null);
    return {method:'Bank equity and distribution capacity', measures,
      basis:'Assumes stable ROE immediately. Justified P/B equals (ROE − growth) / (cost of equity − growth). Uses common book equity. Regulatory capital requirements can further constrain distributions.',
      source:'Moriah steady-state cross-check; distribution-based bank valuation precedent: Citigroup and Goldman Sachs, Washington Mutual / Providian S-4.'};
  }
  const a = v.assumptions, g = a.terminal_growth, k = a.cost_of_equity_terminal;
  const currency = a.cashflow_currency;
  const comparable = Boolean(currency && currency === i.price_currency);
  add('Stable dividend value per share', v.dps > 0 && k > g && g > -1 ? v.dps * (1 + g) / (k - g) : null, currency);
  percent('Perpetual dividend growth implied by the quote', comparable && v.price != null && v.price > 0 && v.dps > 0
    ? (v.price * k - v.dps) / (v.price + v.dps) : null);
  percent('Selected perpetual dividend growth', g);
  return {method:'Dividend capacity and market expectations', measures,
    basis:'Starts stable growth immediately using the base dividend and mature cost of equity. Implied growth requires a quote in the dividend currency.',
    source:'Moriah constant-growth dividend cross-check; comparative dividend-discount precedent: Citigroup and Goldman Sachs, Washington Mutual / Providian S-4.'};
}
