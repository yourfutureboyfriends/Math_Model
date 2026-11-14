import { afterEach, expect, it } from 'vitest';
import { exportMainTable, tableCSV } from './tableData';

afterEach(() => { document.body.innerHTML = ''; });

// Labelled fixture: a two-row watchlist and a larger inspector table, as the W page renders them.
const page = `<div id="mkt-fn-body">
  <table><thead><tr><th>Field</th><th>Value</th></tr></thead><tbody>${Array.from({ length: 50 }, (_, i) => `<tr><td>f${i}</td><td>${i}</td></tr>`).join('')}</tbody></table>
  <table data-export-primary data-export-notes="Watchlist: Core; 2 symbols|Last price: quote currency">
    <thead><tr><th>Symbol</th><th data-export-label="Last price (quote currency)">Last</th><th class="hidden" data-export-label="Price date">Date</th>
      <th data-export-label="Day change (%)">Day</th><th data-export-skip>Trend</th><th data-export-skip></th></tr></thead>
    <tbody>
      <tr><td>SPY</td><td data-export-value="612.25">612.25</td><td data-export-value="2026-11-13"></td><td data-export-value="-0.4012">-0.40%</td><td><svg></svg></td><td><button>x</button></td></tr>
      <tr><td>NEW1</td><td data-export-value="">…</td><td data-export-value=""></td><td data-export-value="">—</td><td></td><td></td></tr>
    </tbody></table></div>`;

it('exports the declared watchlist table, not the larger inspector table', () => {
  document.body.innerHTML = page;
  const t = exportMainTable()!;
  expect(t.headers).toEqual(['Symbol', 'Last price (quote currency)', 'Price date', 'Day change (%)']);
  expect(t.rows).toEqual([['SPY', '612.25', '2026-11-13', '-0.4012'], ['NEW1', '', '', '']]);   // missing quote: empty, never "…" or 0
  expect(t.notes).toEqual(['Watchlist: Core; 2 symbols', 'Last price: quote currency']);
  const csv = tableCSV(t.headers, [...t.rows, ...t.notes.map((n) => [`# ${n}`])]);
  expect(csv.split(/\r?\n/)[0]).toContain('Last price (quote currency)');
  expect(csv).toContain('# Watchlist: Core; 2 symbols');
});

it('falls back to the largest table when a view declares none', () => {
  document.body.innerHTML = page.replace('data-export-primary', '');
  expect(exportMainTable()!.headers).toEqual(['Field', 'Value']);
});

it('reports nothing to export when no table is loaded', () => {
  document.body.innerHTML = '<div id="mkt-fn-body"><p>Loading…</p></div>';
  expect(exportMainTable()).toBeNull();
});
