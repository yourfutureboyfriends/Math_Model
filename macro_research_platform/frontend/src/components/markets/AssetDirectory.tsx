import { useState } from 'react';
import { openOrderTicket } from '@/lib/openOrderTicket';
import { ErrorBox, Loading, Panel } from './shared';
import { useJSON } from './shared.lib';

interface Basket {
  key: string;
  label: string;
  note: string;
  instruments: { symbol: string; asset_class: string; simulation: boolean; broker_paper: boolean }[];
}

export default function AssetDirectory({ onOpen }: { onOpen: (symbol: string) => void }) {
  const [key, setKey] = useState('CROSS_ASSET');
  const { data, error } = useJSON<{ groups: Basket[] }>('/api/v1/mkt/coverage');
  if (!data) return error ? <ErrorBox msg={error} /> : <Loading />;
  const group = data.groups.find(g => g.key === key) ?? data.groups[0];
  if (!group) return <p>Asset directory unavailable.</p>;
  return <Panel title="Asset directory">
    <label className="text-xs">Universe <select className="border border-border bg-surface-1 p-1" value={group.key} onChange={e => setKey(e.target.value)}>
      {data.groups.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}
    </select></label>
    <p className="my-2 text-xs">{group.note} Quant Lab universe <code>{group.key}</code>.</p>
    <div className="mkt-table-scroll"><table className="w-full text-left text-xs">
      <thead><tr>{['Instrument', 'Type', 'Local simulation', 'Broker paper', ''].map(h => <th key={h} className="p-2">{h}</th>)}</tr></thead>
      <tbody>{group.instruments.map(i => <tr key={i.symbol} className="border-t border-border-subtle">
        <td className="p-2"><button className="text-bloomberg underline" onClick={() => onOpen(i.symbol)}>{i.symbol}</button></td>
        <td>{i.asset_class === 'etf' ? 'Listed fund / ETP' : i.asset_class.toUpperCase()}</td><td>{i.simulation ? 'Supported' : 'Unavailable'}</td>
        <td>{i.broker_paper ? 'Subject to broker checks' : 'Unavailable'}</td>
        <td>{i.simulation && <button className="text-bloomberg underline" onClick={() => openOrderTicket(i.symbol)}>Open ticket</button>}</td>
      </tr>)}</tbody>
    </table></div>
  </Panel>;
}
