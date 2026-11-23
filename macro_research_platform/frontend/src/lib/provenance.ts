// Provenance record carried by API payloads that hold a figure (api/data_layer.py): where the number came from and when.
export interface Provenance { source: string; ref: string; fetched_at: string; as_of: string; vintage: string; age_days: number }

const ts = (s?: string | null) => (s ? s.slice(0, 19).replace('T', ' ') : '—');

/** "source (ref) · as of · fetched · vintage" for a hover title; explicit when the payload has none. */
export const provenanceTitle = (p: Provenance | null | undefined): string =>
  p ? `${p.source} (${p.ref}) · as of ${p.as_of} · fetched ${ts(p.fetched_at)} UTC · vintage ${p.vintage}` : 'no provenance recorded';
