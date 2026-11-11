// One JSON fetch helper for panels: sends JSON, returns JSON, and throws an Error whose message is the server's
// explanation (FastAPI `detail` as text, {message, reasons|problems}, or a validation list) — else "HTTP <status>".
export function errorMessage(j: unknown, status: number): string {
  const d = (j as { detail?: unknown } | null | undefined)?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d)) return d.map((x: { msg?: string } | null) => x?.msg ?? String(x)).join('; ');
  const o = d as { message?: string; reasons?: unknown; problems?: unknown } | null | undefined;
  if (o?.message) {
    const extra = o.reasons ?? o.problems;
    return Array.isArray(extra) && extra.length ? `${o.message}: ${extra.join('; ')}` : o.message;
  }
  return `HTTP ${status}`;
}

export async function apiCall(url: string, method = 'GET', body?: unknown): Promise<any> {
  const r = await fetch(url, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(errorMessage(j, r.status));
  return j;
}
