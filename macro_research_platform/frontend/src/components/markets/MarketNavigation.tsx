import { ChevronDown } from 'lucide-react';
import { MARKET_AREAS, marketAreaFor, marketAreaFunctions } from './MarketNavigation.lib';
import type { MktFunction } from './functions';

/** Area → related pages → analysis. Codes remain visible as shortcuts, not the primary navigation. */
export function MarketNavigation({ current, onGo }: { current: MktFunction; onGo: (code: string) => void }) {
  const areaId = marketAreaFor(current);
  const area = MARKET_AREAS.find(item => item.id === areaId)!;
  const pages = marketAreaFunctions(areaId);
  const primary = pages.slice(0, 5);
  if (!primary.some(page => page.code === current.code)) primary.push(current);
  const remaining = pages.filter(page => !primary.some(item => item.code === page.code));
  return (
    <nav className="market-page-navigation" aria-label="Market research navigation">
      <div className="market-area-tabs" aria-label="Market research areas">
        {MARKET_AREAS.map(item => (
          <button key={item.id} type="button" aria-current={item.id === areaId ? 'true' : undefined}
            title={item.description} onClick={() => onGo(item.home)}>{item.label}</button>
        ))}
      </div>
      <div className="market-related-pages">
        <span className="market-area-label">{area.label}</span>
        <div className="market-page-links" aria-label={`${area.label} pages`}>
          {primary.map(page => (
            <button key={page.code} type="button" aria-current={page.code === current.code ? 'page' : undefined}
              title={`${page.code} · ${page.desc}`} onClick={() => onGo(page.code)}>{page.name}</button>
          ))}
        </div>
        {remaining.length > 0 && <details className="market-more-pages" key={areaId}>
          <summary>More <span>{remaining.length}</span><ChevronDown size={12} aria-hidden="true" /></summary>
          <div className="market-more-menu">
            {remaining.map(page => <button key={page.code} type="button" aria-label={page.name} title={page.desc}
              onClick={event => { onGo(page.code); event.currentTarget.closest('details')?.removeAttribute('open'); }}>
              <span>{page.name}</span><small>{page.code}</small>
            </button>)}
          </div>
        </details>}
      </div>
    </nav>
  );
}
