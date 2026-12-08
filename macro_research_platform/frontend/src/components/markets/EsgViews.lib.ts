// Shapes of /api/v1/mkt/esg and /api/v1/esg/portfolio (api/marketdata/esg.py) and helpers for EsgViews.tsx.

export interface GovRow { key: string; label: string; decile: number }
export interface Facility { facility: string; state: string; share: number; sector: string; t_co2e: number }
export interface Emissions { covered: boolean; reason?: string; latest_year?: number; direct_t?: number; supplied_t?: number; parents?: string[];
  facilities?: Facility[]; facility_count?: number; history?: { year: number; direct_t: number; supplied_t: number }[]; intensity_t_per_musd?: number }
export interface DiscRow { form: string; filed: string; url?: string; words?: number; climate?: number; workforce?: number; cybersecurity?: number; error?: string }
export interface EsgResponse {
  symbol: string; name: string; sector?: string; industry?: string; employees?: number; revenue?: number; market_cap?: number;
  governance: { available: boolean; rows: GovRow[]; as_of: string | null; reading: string };
  involvement: { flag: string; label: string; reason: string }[];
  emissions: Emissions | null;
  disclosure: { available: boolean; reason?: string; filings?: DiscRow[]; reading?: string } | null;
  controversies: { pillar: 'E' | 'S' | 'G'; title: string; source?: string; url?: string; time?: string }[] | null;
  errors: Record<string, string>; source: string; epa_parent_override?: string | null; stale?: boolean;
}
export interface PortfolioResponse {
  positions: number; gross?: number; note?: string; reading?: string;
  rows: { symbol: string; name?: string; weight: number; market_value: number; governance_overall: number | null; flags: string[]; financed_t: number | null; error?: string }[];
  governance_overall_weighted?: number | null; governance_coverage?: number; flagged?: { label: string; weight: number }[];
  financed_direct_t?: number; emissions_coverage?: number;
}

/** Tonnes as a short figure: 37,880,000 → "37.9 Mt", 260,000 → "260 kt", 950 → "950 t". */
export function tonnes(t: number | null | undefined): string {
  if (t == null) return '—';
  const a = Math.abs(t);
  if (a >= 1e6) return `${Math.round(t / 1e5) / 10} Mt`;
  if (a >= 1e3) return `${Math.round(t / 1e3)} kt`;
  return `${Math.round(t)} t`;
}

/** Colour class for an ISS decile (1 low risk … 10 high risk). */
export function decileTone(d: number | null | undefined): string {
  if (d == null) return 'text-text-tertiary';
  return d >= 8 ? 'text-down' : d <= 3 ? 'text-up' : 'text-amber';
}

/** Change from the first to the last year of a history, as a fraction (null when it can't be computed). */
export function trend(h: { direct_t: number }[] | undefined): number | null {
  if (!h || h.length < 2 || !h[0].direct_t) return null;
  return h[h.length - 1].direct_t / h[0].direct_t - 1;
}
