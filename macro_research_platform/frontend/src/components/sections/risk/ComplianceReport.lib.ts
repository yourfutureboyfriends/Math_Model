/** Headlines for the annual compliance report screen (one line per register section). */
export type Sections = Record<string, Record<string, unknown> & { label: string; unavailable?: string }>;

const num = (v: unknown) => (typeof v === 'number' ? v.toLocaleString('en-US', { maximumFractionDigits: 2 }) : '—');
const len = (v: unknown) => (Array.isArray(v) ? v.length : 0);

/** One headline per section, from the compiled figures. */
export function headlines(s: Sections): [string, string][] {
  const g = (k: string) => s[k] ?? ({} as Sections[string]);
  const out: [string, string][] = [];
  const add = (k: string, text: string) => out.push([g(k).label ?? k, g(k).unavailable ? `couldn't be read (${g(k).unavailable})` : text]);
  if (s.breaches) add('breaches', `${num(g('breaches').count)} breach(es), ${num(g('breaches').reportable)} reportable, ${num(g('breaches').open)} open`);
  if (s.complaints) add('complaints', `${num(g('complaints').count)} complaint(s), redress ${num(g('complaints').redress)}, ${num(g('complaints').open)} open`);
  if (s.trade_errors) add('trade_errors', `${num(g('trade_errors').count)} error(s), losses ${num(g('trade_errors').losses)}, ${num(g('trade_errors').open)} open`);
  if (s.conflicts) add('conflicts', `${num(g('conflicts').raised)} conflict(s) raised, ${num(g('conflicts').reviews_overdue_now)} review(s) overdue`);
  if (s.personal_trading) add('personal_trading', `${num(g('personal_trading').requests)} pre-clearance request(s), ${num(g('personal_trading').reported_late)} reported late`);
  if (s.ethics) add('ethics', `${num(g('ethics').filed)} report(s) filed, ${num(g('ethics').overdue_now)} overdue now`);
  if (s.expert_calls) add('expert_calls', `${num(g('expert_calls').calls)} call(s)`);
  if (s.best_execution) add('best_execution', `${len(g('best_execution').reviews)} quarterly review(s)`);
  if (s.liquidity_stress) add('liquidity_stress', `${len(g('liquidity_stress').runs)} run(s) recorded`);
  if (s.regulatory_returns) add('regulatory_returns', `${len(g('regulatory_returns').returns)} return(s) prepared`);
  if (s.pricing) add('pricing', `${num(g('pricing').exceptions)} exception(s)`);
  if (s.open_now) add('open_now', `${len(g('open_now').items)} item(s) overdue or due`);
  return out;
}

