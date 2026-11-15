/** Registry search helpers (pure): which filters a provider cannot apply, and the search query string. */
export const PAGE = 20;
export type Filters = { name: string; number: string; location: string; industry: string; status: 'active' | 'any'; form: 'private' | 'any';
  incorporated_from: string; incorporated_to: string; employees_min: string };
/** Which of the entered filters a provider cannot apply (it would refuse them). */
export function unsupported(f: Filters, p: { filters: string[] }): string[] {
  const used: [string, boolean][] = [['name', !!f.name.trim()], ['number', !!f.number.trim()], ['location', !!f.location.trim()],
    ['industry', !!f.industry.trim()], ['incorporated', !!(f.incorporated_from || f.incorporated_to)], ['employees', !!f.employees_min]];
  return used.filter(([k, on]) => on && !p.filters.includes(k)).map(([k]) => k);
}
export function searchQuery(f: Filters, country: string, start: number, include: string[]) {
  const q = new URLSearchParams({ country, start: String(start), size: String(PAGE), status: f.status, form: f.form, include: include.join(',') });
  for (const k of ['name', 'number', 'location', 'industry', 'incorporated_from', 'incorporated_to', 'employees_min'] as const) if (f[k].trim()) q.set(k, f[k].trim());
  return q.toString();
}
