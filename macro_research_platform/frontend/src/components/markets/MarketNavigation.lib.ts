import { FUNCTIONS, type MktFunction } from './functions';

export const MARKET_AREAS = [
  { id: 'overview', label: 'Overview', description: 'Global markets, regions and the trading day.', home: 'WEI' },
  { id: 'equities', label: 'Equities & funds', description: 'Discover companies, funds and market opportunities.', home: 'MOST' },
  { id: 'digital', label: 'Digital Assets', description: 'Spot markets, blockchain liquidity and perpetual futures.', home: 'CRYPTO' },
  { id: 'options', label: 'Options', description: 'Listed options, volatility and strategy payoffs.', home: 'OPTIONS' },
  { id: 'rates', label: 'Rates & FX', description: 'Interest rates, currencies and credit markets.', home: 'GC' },
  { id: 'economy', label: 'Economy & policy', description: 'Economic releases, forecasts and policy decisions.', home: 'ECO' },
  { id: 'risk', label: 'Risk & strategy', description: 'Volatility, positioning and portfolio behaviour.', home: 'RISK' },
  { id: 'research', label: 'Research tools', description: 'Compare instruments, test evidence and inspect data.', home: 'COMP' },
  { id: 'alternative', label: 'Alternative data', description: 'Physical activity, capital flows and supply indicators.', home: 'FLOW' },
  { id: 'workspace', label: 'My workspace', description: 'Watchlists, research records and saved work.', home: 'RDESK' },
] as const;
export type MarketAreaId = typeof MARKET_AREAS[number]['id'];

const OVERRIDES: Partial<Record<MarketAreaId, readonly string[]>> = {
  overview: ['WEI', 'ASSETS', 'RMON', 'CTRY', 'MAP', 'CDR', 'N', 'CMDTY'],
  equities: ['MOST', 'IMAP', 'EQS', 'WSCR', 'FSCR', 'EVNT', 'THEME', 'SHRT', 'CONS', 'CRWD', 'MEMB', 'FSRC', 'ETFA', 'IMOV', 'MRR', 'EARN', 'EVTS', 'IPO', 'ACTN', 'DVDC', 'BORROW', 'EXTH', '13F', 'MRGR', 'WPE'],
  digital: ['CRYPTO', 'CHAINS', 'PERPS', 'CRYPTOMACRO'],
  options: ['OPTIONS', 'UOA', 'IMPM', 'OMON', 'OSA', 'OVDV', 'OVME', 'PROB'],
  risk: ['RISK', 'VOL', 'BRDT', 'CORR', 'RRG', 'COT', 'EDGE', 'PORT', 'TRA', 'SPRD', 'AWP', 'HGRL'],
  rates: ['FXH', 'GC', 'WB', 'BTMM', 'WCRS', 'CRED'],
  economy: ['ECO', 'ECST', 'ECFC', 'CBRT', 'NOW'],
  alternative: ['FLOW', 'SHIP', 'FLY', 'EIA', 'WETR', 'QUAK'],
  research: ['SGEO', 'EXEC', 'STRESS', 'COMP', 'CHART', 'DATA', 'ALPHA', 'PROOF', 'LEAG'],
  workspace: ['RDESK', 'W', 'ALRT', 'JRNL', 'AI', 'LP'],
};

export function marketAreaFor(fn: MktFunction): MarketAreaId {
  for (const area of MARKET_AREAS) if (OVERRIDES[area.id]?.includes(fn.code)) return area.id;
  if (fn.group === 'Rates & FX') return 'rates';
  if (fn.group === 'Economy & policy') return 'economy';
  if (fn.group === 'Alternative data') return 'alternative';
  if (fn.group === 'My tools') return 'workspace';
  if (fn.group === 'Research') return 'research';
  return 'equities';
}

export function marketAreaFunctions(area: MarketAreaId): MktFunction[] {
  const order = OVERRIDES[area] ?? [];
  return FUNCTIONS.filter(fn => !fn.security && marketAreaFor(fn) === area)
    .sort((a, b) => {
      const ai = order.indexOf(a.code), bi = order.indexOf(b.code);
      return (ai < 0 ? 999 : ai) - (bi < 0 ? 999 : bi);
    });
}
