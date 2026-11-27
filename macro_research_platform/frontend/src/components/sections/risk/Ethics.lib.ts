// Types and text helpers for the Code of Ethics and Expert Calls sections (api/routers/compliance_ethics.py).
export type Kind = 'initial_holdings' | 'annual_holdings' | 'quarterly_transactions' | 'annual_attestation';
export type Obligation = { kind: Kind; period: string; due: string; label: string; state: 'due' | 'overdue' | 'filed' | 'reviewed';
  report_id: number | null; flags: string[] };
export type Report = { id: number; username: string; kind: Kind; period: string; filed_at: string; label: string; flags: string[];
  body: Record<string, unknown>; reviewed_by: string | null; reviewed_at: string | null; review_note: string | null };
export type Tx = { date: string; side: string; symbol: string; quantity: number; price?: number | null; preclearance_id?: number | null };
export type Call = { id: number; analyst: string; held_on: string; network: string | null; expert_role: string; expert_employer: string | null;
  employer_status: string; symbols: string[]; topic: string; mnpi: 'yes' | 'no' | 'unsure'; notes: string; flags?: string[];
  restricted: string[]; reviewed_by: string | null; review_note: string | null };

/** "MSFT 100 Broker-1" lines → holdings. */
export function parseHoldings(text: string): { symbol: string; quantity: number; account: string }[] {
  return text.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const [symbol, qty, ...acct] = l.split(/\s+/);
    return { symbol: symbol.toUpperCase(), quantity: Number(qty) || 0, account: acct.join(' ') };
  });
}

/** "2026-08-04 BUY MSFT 5 400 #12" lines → transactions (the "#id" links a pre-clearance). */
export function parseTransactions(text: string): Tx[] {
  const out: Tx[] = [];
  for (const l of text.split('\n').map((x) => x.trim()).filter(Boolean)) {
    const m = /^(\d{4}-\d{2}-\d{2})\s+(BUY|SELL)\s+(\S+)\s+([\d.]+)(?:\s+([\d.]+))?(?:\s+#(\d+))?/i.exec(l);
    if (!m) throw new Error(`Couldn't read "${l}" — write date, BUY or SELL, symbol, quantity, then price and #pre-clearance if any.`);
    out.push({ date: m[1], side: m[2].toUpperCase(), symbol: m[3].toUpperCase(), quantity: Number(m[4]),
      price: m[5] ? Number(m[5]) : null, preclearance_id: m[6] ? Number(m[6]) : null });
  }
  return out;
}

export function txLine(t: Tx): string {
  return [t.date, t.side, t.symbol, t.quantity, t.price ?? '', t.preclearance_id ? `#${t.preclearance_id}` : ''].join(' ').replace(/\s+/g, ' ').trim();
}
