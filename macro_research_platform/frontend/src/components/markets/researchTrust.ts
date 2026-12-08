export type InspectedField = { path: string; value: number; definition: string; units: string; currency: string; };
export type DatasetInspection = {
  currency: string; units: string; publishedAt: string; transformation: string;
  accountingBasis: string; valueType: string; fields: InspectedField[]; flags: string[];
};
const label = (value: unknown) => typeof value === 'string' && value.trim() ? value : 'Not supplied';
export function inspectDataset(input: Record<string, unknown>): DatasetInspection {
  const currency = label(input.currency), units = label(input.units);
  const definitions = input.field_definitions && typeof input.field_definitions === 'object'
    ? input.field_definitions as Record<string, unknown> : {};
  const fields: InspectedField[] = []; let visited = 0;
  function walk(value: unknown, path: string, depth: number) {
    if (++visited > 1500 || fields.length >= 100 || depth > 4) return;
    if (typeof value === 'number' && Number.isFinite(value)) {
      fields.push({ path, value, definition: label(definitions[path]), currency, units }); return;
    }
    if (!value || typeof value !== 'object') return;
    for (const [key, child] of Object.entries(value).slice(0, 100)) walk(child, path ? path + '.' + key : key, depth + 1);
  }
  walk(input, '', 0);
  const flags = [];
  if (!input.source && !input.sources) flags.push('Source not supplied');
  if (!input.as_of && !input.price_date && !input.observed_at && !input.date) flags.push('Observation date not supplied');
  if (input.stale) flags.push('Provider marked stale');
  return { currency, units, publishedAt: label(input.published_at ?? input.filed),
    transformation: label(input.transformation), accountingBasis: label(input.accounting_basis),
    valueType: label(input.value_type), fields, flags };
}
