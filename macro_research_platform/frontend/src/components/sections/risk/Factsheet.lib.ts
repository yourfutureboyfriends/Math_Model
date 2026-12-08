// Types and helpers for the LP Factsheet section (api/routers/factsheet.py).
export type Pair = { fund: number | null; benchmark: number | null; excess: number | null };
export type Factsheet = {
  month: string; month_end: string; month_complete: boolean; status: 'draft' | 'issued'; fund: string; currency: string; label: string;
  months_of_record: number; performance: { month: Pair; ytd: Pair; one_year: Pair; since_inception: Pair };
  benchmark: { code: string; label: string | null; error: string | null };
  commentary: { month: string; text: string; author: string; updated_at: string; approved_by: string | null; approved_at: string | null } | null;
  issued_months?: string[]; issued_by?: string; issued_at?: string;
  /** Returns after modelled fees (management monthly; performance over the high-water mark and hurdle, yearly). */
  net?: { terms: { management: number; performance: number; hurdle: number };
    performance: { month: number | null; ytd: number | null; one_year: number | null; since_inception: number | null } } | null;
};
export type Profile = Record<string, string | boolean | number>;

export const PROFILE_FIELDS: [string, string][] = [
  ['objective', 'Objective'], ['strategy', 'Strategy'], ['manager', 'Manager'], ['team', 'Team'], ['structure', 'Structure'],
  ['domicile', 'Domicile'], ['management_fee', 'Management fee (e.g. 1.5%)'], ['performance_fee', 'Performance fee (e.g. 20%)'], ['hurdle', 'Hurdle (e.g. 6%)'],
  ['liquidity', 'Liquidity'], ['lock_up', 'Lock-up'], ['minimum', 'Minimum investment'], ['administrator', 'Administrator'],
  ['auditor', 'Auditor'], ['prime_broker', 'Prime broker / custodian'], ['contact', 'Contact'],
];

/** The last `n` calendar months before `today`, newest first ("YYYY-MM"). */
export function recentMonths(today: Date, n = 12): string[] {
  const out: string[] = [];
  for (let k = 1; k <= n; k++) {
    const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() - k, 1));
    out.push(`${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`);
  }
  return out;
}

/** The factsheet page with a fixed colour theme: the app's (light / dark) on screen, light for printing. */
export function withTheme(html: string, theme: 'light' | 'dark'): string {
  return html.replace(/<html(\s[^>]*)?>/i, (tag) => tag.replace(/\s*data-theme="[^"]*"/i, '').replace(/>$/, ` data-theme="${theme}">`));
}
