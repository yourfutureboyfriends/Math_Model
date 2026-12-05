/** The research notebook's starting example (QuantConnect QuantBook style). */
export const EXAMPLE = [
  'qb = QuantBook()\nspy = qb.add_equity("SPY").symbol\ntlt = qb.add_equity("TLT").symbol\nprint("SPY last close:", qb.securities["SPY"].price)',
  'h = qb.history([spy, tlt], 252)          # one year of daily bars: rows (symbol, time)\nclose = h["close"].unstack(level=0)\nclose.pct_change().add(1).prod().sub(1)',
  'r = close.pct_change().dropna()\nqb.chart("SPY–TLT 63-day correlation", r["SPY"].rolling(63).corr(r["TLT"]))\nr.describe()',
];

/** Jupyter (.ipynb, nbformat 4) interchange, so QuantConnect research notebooks can be brought in and taken out. */
export const IPYNB_MAX_BYTES = 5_000_000;

type IpynbCell = { cell_type?: string; source?: string | string[] };

const lines = (src: string): string[] => {
  const parts = src.split('\n');
  return parts.map((l, i) => (i < parts.length - 1 ? `${l}\n` : l)).filter((l, i) => l !== '' || i < parts.length - 1);
};

/** A notebook file for Jupyter / QuantConnect: one code cell per cell, outputs left empty (they are re-run here). */
export function toIpynb(cells: string[], name: string): string {
  return JSON.stringify({
    nbformat: 4, nbformat_minor: 5,
    metadata: { kernelspec: { display_name: 'Python 3', language: 'python', name: 'python3' }, language_info: { name: 'python' }, title: name || 'Untitled notebook' },
    cells: cells.map((c, i) => ({ cell_type: 'code', id: `cell-${i + 1}`, metadata: {}, execution_count: null, outputs: [], source: lines(c) })),
  }, null, 1);
}

/**
 * Cells from a .ipynb file. Code cells come in as they are, except IPython magics and shell lines (`%matplotlib inline`,
 * `!pip …`), which are not Python and are commented out; Markdown cells come in as comment cells, so the notes stay
 * next to the code and run as nothing. Throws on a file that is not a notebook.
 */
export function fromIpynb(text: string): { cells: string[]; name: string | null; commented: number } {
  let nb: { cells?: IpynbCell[]; metadata?: { title?: unknown } };
  try { nb = JSON.parse(text) as typeof nb; } catch { throw new Error('That file is not a Jupyter notebook (it is not JSON).'); }
  if (!nb || !Array.isArray(nb.cells)) throw new Error('That file is not a Jupyter notebook (it has no cells).');
  let commented = 0;
  const cells: string[] = [];
  for (const c of nb.cells) {
    const src = Array.isArray(c.source) ? c.source.join('') : String(c.source ?? '');
    if (!src.trim()) continue;
    if (c.cell_type === 'code') {
      cells.push(src.split('\n').map((l) => {
        if (/^\s*[%!]/.test(l)) { commented += 1; return l.replace(/^(\s*)/, '$1# '); }
        return l;
      }).join('\n'));
    } else if (c.cell_type === 'markdown') {
      cells.push(src.split('\n').map((l) => (l ? `# ${l}` : '#')).join('\n'));
    }
  }
  if (!cells.length) throw new Error('That notebook has no code or Markdown cells.');
  const name = typeof nb.metadata?.title === 'string' ? nb.metadata.title : null;
  return { cells, name, commented };
}
