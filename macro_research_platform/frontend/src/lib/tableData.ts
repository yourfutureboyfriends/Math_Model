export type TableSnapshot = {title:string; headers:string[]; rows:string[][]; truncated:boolean};
export function filteredRows(table:TableSnapshot, query:string) {
  const terms=query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  return table.rows.filter(row=>terms.every(term=>row.join(' ').toLocaleLowerCase().includes(term)));
}
/** Protect text beginning with spreadsheet formula operators when opened in Excel. */
export function tableCSV(headers:string[],rows:string[][]) {
  const escape=(value:string)=>{
    // Formula injection: text starting (after optional whitespace) with = + - @, or with a tab / carriage return,
    // gets a leading apostrophe. Plain signed numbers ("-3", "+1.03%", "1,234.5") are left as numbers.
    const numeric=/^\s*[+-]?\d[\d,]*(?:\.\d+)?(?:e[+-]?\d+)?%?\s*$/i.test(value);
    const safe=!numeric && (/^[\s]*[=+@-]/.test(value) || /^[\t\r]/.test(value)) ? `'${value}` : value;
    return '"'+safe.replace(/"/g,'""')+'"';
  };
  return [headers,...rows].map(row=>row.map(escape).join(',')).join('\r\n');
}
/** One table as headers and visible rows of cell text (what a reader sees, not the underlying numbers). */
export function tableSnapshot(table:HTMLTableElement,i=0):TableSnapshot{
  const sourceRows=Array.from(table.rows).filter(row=>!row.hidden && getComputedStyle(row).display!=='none');
  // What a reader sees, as text: columns and decorations marked data-export-skip are left out, and a header's
  // data-export-label names its column, so this CSV and the "Export" soft key agree on columns.
  const header=sourceRows.find(row=>row.closest('thead')??Array.from(row.cells).some(cell=>cell.tagName==='TH'));
  const skip=new Set(header?Array.from(header.cells).flatMap((c,i)=>c.hasAttribute('data-export-skip')?[i]:[]):[]);
  const cellText=(cell:HTMLTableCellElement)=>{
    if(!cell.querySelector('[data-export-skip]'))return (cell.innerText||cell.textContent||'');
    const copy=cell.cloneNode(true) as HTMLElement;copy.querySelectorAll('[data-export-skip]').forEach(n=>n.remove());
    return copy.textContent||'';
  };
  const cells=(row:HTMLTableRowElement)=>Array.from(row.cells).filter((_,i)=>!skip.has(i)).map(cell=>cellText(cell).trim().replace(/\s+/g,' '));
  const rows=sourceRows.filter(row=>row!==header&&!row.closest('thead')).map(cells);
  const width=Math.max(0,...rows.map(row=>row.length));
  const headers=header?Array.from(header.cells).filter((_,i)=>!skip.has(i)).map(c=>c.getAttribute('data-export-label')??(c.textContent||'').trim().replace(/\s+/g,' ')):Array.from({length:width},(_,k)=>`Column ${k+1}`);
  const section=table.closest('section, .terminal-section, [data-panel-title]');
  const heading=section?.querySelector('h1,h2,h3,h4')?.textContent?.trim();
  return {title:table.caption?.textContent?.trim()||`${heading?heading+' · ':''}Table ${i+1}: ${headers.slice(0,3).join(' / ')}`, headers, rows:rows.slice(0,5000),truncated:rows.length>5000};
}
export function visibleTables(root:ParentNode):TableSnapshot[] {
  return Array.from(root.querySelectorAll('table')).filter(table=>!table.closest('[hidden]') && getComputedStyle(table).display!=='none')
    .map((table,i)=>tableSnapshot(table,i)).filter(table=>table.headers.length && table.rows.length);
}
/** Tab-separated text: pastes into Excel or Sheets as columns. */
/** Rows for a CSV of a snapshot, ending with a "# " note when the 5,000-row cap cut it short. */
export function snapshotRows(s:TableSnapshot, rows:string[][]=s.rows):string[][] {
  return s.truncated?[...rows,[`# Truncated: only the first 5,000 rows of this table were exported`]]:rows;
}
export function tableTSV(headers:string[],rows:string[][]) {
  return [headers,...rows].map(row=>row.map(v=>v.replace(/[\t\r\n]+/g,' ')).join('\t')).join('\n');
}

/** The table the "Export" soft key writes. A view can declare its main table (`data-export-primary`), label columns
 *  (`data-export-label`), skip decorative ones (`data-export-skip`), give a cell its underlying value
 *  (`data-export-value`, so a missing quote is empty rather than "…") and attach limits (`data-export-notes`, joined
 *  by "|", appended as "# " rows). Without a declared table the largest visible table is used, as before. */
export function exportMainTable(root: ParentNode = document): { headers: string[]; rows: string[][]; notes: string[] } | null {
  const tables = [...root.querySelectorAll<HTMLTableElement>('#mkt-fn-body table')].filter((t) => !t.closest('[hidden]'));
  const table = tables.find((t) => t.hasAttribute('data-export-primary'))
    ?? tables.sort((a, b) => b.querySelectorAll('tr').length - a.querySelectorAll('tr').length)[0];
  if (!table) return null;
  const head = table.tHead?.rows[0] ?? table.rows[0];
  const cells = head ? [...head.cells] : [];
  const keep = cells.map((c, i) => (c.hasAttribute('data-export-skip') ? -1 : i)).filter((i) => i >= 0);
  const text = (c: Element) => ((c as HTMLElement).innerText || c.textContent || '').replace(/\s+/g, ' ').trim();
  const headers = keep.map((i) => cells[i].getAttribute('data-export-label') ?? text(cells[i]));
  const body = [...table.rows].filter((r) => r !== head && !r.hidden && r.parentElement?.tagName !== 'THEAD');
  const rows = body.map((r) => keep.map((i) => { const c = r.cells[i]; return c ? (c.getAttribute('data-export-value') ?? text(c)) : ''; }));
  const notes = (table.getAttribute('data-export-notes') ?? '').split('|').map((x) => x.trim()).filter(Boolean);
  return { headers, rows, notes };
}

