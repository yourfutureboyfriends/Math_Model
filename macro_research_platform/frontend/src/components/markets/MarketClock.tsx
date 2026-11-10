// World market hours: each major exchange's session in its own time zone — open / lunch break /
// closed, the local time there, and the time to the next open or close. Regular sessions only;
// exchange holidays are not modelled (the status says "closed" only on weekends).
import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { EXCHANGES, sessionState } from '@/components/markets/MarketClock.lib';

export function MarketClock({ region = 'global', compact = false }: { region?: string; compact?: boolean }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 30_000); return () => clearInterval(t); }, []);
  const list = EXCHANGES.filter((e) => region === 'global' || e.region === region);
  return (
    <div className="mkt-table-scroll" tabIndex={0} role="group" aria-label="Scrollable market data table"><table className="w-full text-[11px] leading-[18px]">
      {!compact && <thead><tr className="text-text-tertiary"><th className="px-1.5 font-normal text-left">Exchange</th><th className="px-1.5 font-normal text-right">Local</th>
        <th className="px-1.5 font-normal text-left">Status</th><th className="px-1.5 font-normal text-right hidden sm:table-cell">Next</th></tr></thead>}
      <tbody>{list.map((e) => { const s = sessionState(e, now); return (
        <tr key={e.code} className="odd:bg-surface-2/40" title={`${e.name}: ${e.sessions.map(([a, b]) => `${a}–${b}`).join(', ')} local time${e.days ? ' (Sun–Thu)' : ''}. Holidays not shown.`}>
          <td className="px-1.5 whitespace-nowrap"><span className="font-mono text-text-primary">{e.code}</span> <span className="text-text-tertiary">{e.name}</span></td>
          <td className="px-1.5 text-right font-mono text-text-secondary">{s.local}</td>
          <td className="px-1.5"><span className={cn('px-1 text-[10px] border', s.state === 'open' ? 'border-green/50 text-green' : s.state === 'lunch' ? 'border-amber/50 text-amber' : 'border-border text-text-tertiary')}>
            {s.state === 'open' ? 'OPEN' : s.state === 'lunch' ? 'LUNCH' : 'CLOSED'}</span></td>
          <td className="px-1.5 text-right text-text-tertiary whitespace-nowrap hidden sm:table-cell">{s.next}</td>
        </tr>); })}</tbody>
    </table></div>
  );
}
