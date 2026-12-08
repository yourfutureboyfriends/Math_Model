import { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { MARKET_AREAS, marketAreaFor, marketAreaFunctions } from './MarketNavigation.lib';
import { useReadingMode } from '@/lib/readingMode';
import type { MktFunction } from './functions';

/** Area → related pages → analysis. Codes remain visible as quick shortcuts with instant filtering inside More. */
export function MarketNavigation({ current, onGo }: { current: MktFunction; onGo: (code: string) => void }) {
  const [filter, setFilter] = useState('');
  const { readingMode, setReadingMode } = useReadingMode();
  const areaId = marketAreaFor(current);
  const area = MARKET_AREAS.find(item => item.id === areaId)!;
  const pages = marketAreaFunctions(areaId);
  const primary = pages.slice(0, 5);
  if (!primary.some(page => page.code === current.code)) primary.push(current);
  const remaining = pages.filter(page => !primary.some(item => item.code === page.code));
  const q = filter.trim().toLowerCase();
  const filteredRemaining = q
    ? remaining.filter(p => `${p.name} ${p.code} ${p.desc}`.toLowerCase().includes(q))
    : remaining;

  return (
    <nav className="market-page-navigation" aria-label="Market research navigation">
      <div className="market-area-tabs" aria-label="Market research areas">
        {MARKET_AREAS.map(item => (
          <button key={item.id} type="button" aria-current={item.id === areaId ? 'true' : undefined}
            title={item.description} onClick={() => { setFilter(''); onGo(item.home); }}>{item.label}</button>
        ))}
        <div className="ml-auto flex items-center pl-2 shrink-0">
          <div className="workspace-reading-toggle" role="group" aria-label="Markets text detail level">
            {(['brief', 'detailed'] as const).map(m => (
              <button key={m} type="button" aria-pressed={m === readingMode} onClick={() => setReadingMode(m)}>
                {m === 'brief' ? 'Brief' : 'Detailed'}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className="market-related-pages">
        <span className="market-area-label">{area.label}</span>
        <div className="market-page-links" aria-label={`${area.label} pages`}>
          {primary.map(page => (
            <button key={page.code} type="button" aria-current={page.code === current.code ? 'page' : undefined}
              title={`${page.code} · ${page.desc}`} onClick={() => onGo(page.code)}>
              <span>{page.name}</span>
              <span className="market-page-code-tag">{page.code}</span>
            </button>
          ))}
        </div>
        {remaining.length > 0 && <details className="market-more-pages" key={areaId}>
          <summary>More <span>{remaining.length}</span><ChevronDown size={12} aria-hidden="true" /></summary>
          <div className="market-more-menu">
            {remaining.length > 4 && (
              <input
                type="search"
                className="market-more-search"
                aria-label={`Filter ${area.label} pages`}
                placeholder={`Filter ${remaining.length} ${area.label.toLowerCase()} pages…`}
                value={filter}
                onChange={e => setFilter(e.target.value)}
              />
            )}
            {filteredRemaining.map(page => <button key={page.code} type="button" aria-label={page.name} title={page.desc}
              onClick={event => { setFilter(''); onGo(page.code); event.currentTarget.closest('details')?.removeAttribute('open'); }}>
              <span>{page.name}</span><small>{page.code}</small>
            </button>)}
            {filteredRemaining.length === 0 && <div className="px-2 py-2 text-[11px] text-text-tertiary">No matching page in {area.label}.</div>}
          </div>
        </details>}
      </div>
    </nav>
  );
}
