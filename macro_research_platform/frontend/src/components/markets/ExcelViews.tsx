// XL — the Excel connection: personal read-only API keys for the Excel add-in (excel-addin/), shown once, revocable,
// each reading the fund it was created in; and the one-time setup. API: /api/v1/xl-keys (api/xl_keys.py, routers/xl.py).
import { useCallback, useEffect, useState } from 'react';
import { Copy, KeyRound, Trash2 } from 'lucide-react';
import { call } from './MyTools.lib';
import { ErrorBox, Panel } from './shared';

interface XlKey { id: number; fund: string; name: string; shown: string; created_at: string; last_used_at: string | null; revoked_at: string | null }
const inp = 'bg-surface-2 border border-border px-2 py-1 text-xs text-text-primary outline-none focus:border-bloomberg';
const STEPS = [
  ['Trust a localhost certificate (once; asks for your Mac password)', 'cd frontend && npx --yes office-addin-dev-certs install && cd ..'],
  ['Start the add-in server (with the platform running)', 'sh scripts/py.sh scripts/excel_addin_server.py'],
  ['Install the add-in in Excel for Mac (once)', 'mkdir -p ~/Library/Containers/com.microsoft.Excel/Data/Documents/wef && cp excel-addin/manifest.xml ~/Library/Containers/com.microsoft.Excel/Data/Documents/wef/'],
];

export function ExcelView() {
  const [keys, setKeys] = useState<XlKey[] | null>(null);
  const [name, setName] = useState('Excel on my Mac');
  const [fresh, setFresh] = useState<{ key: string; fund: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => call('/api/v1/xl-keys').then((j) => { setKeys(j.keys as XlKey[]); setErr(null); }).catch((e: Error) => setErr(e.message)), []);
  useEffect(() => { void load(); }, [load]);
  const create = async () => {
    try { const j = await call('/api/v1/xl-keys', 'POST', { name }); setFresh({ key: j.key, fund: j.fund }); await load(); } catch (e) { setErr((e as Error).message); }
  };
  const revoke = async (k: XlKey) => {
    if (!window.confirm(`Revoke "${k.name}"? Excel using it stops getting data at once.`)) return;
    try { await call(`/api/v1/xl-keys/${k.id}`, 'DELETE'); await load(); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="space-y-3">
      <Panel title="Your Excel keys">
        <div className="space-y-2 text-xs">
          <div className="text-2xs text-text-tertiary">A key lets the Excel add-in read data as you, in the fund you are in now — read only. It is shown once; revoke it here at any time.</div>
          <div className="flex gap-1"><input aria-label="Key name" value={name} onChange={(e) => setName(e.target.value)} className={`${inp} w-56`} maxLength={60} />
            <button type="button" onClick={() => void create()} className="px-2 py-1 border border-bloomberg text-bloomberg"><KeyRound className="inline w-3 h-3 mr-1" />Create key</button></div>
          {fresh && <div className="border border-amber/50 bg-amber/5 p-2">
            <div className="text-2xs text-amber mb-1">Copy this key now — it can&apos;t be shown again. It reads fund <b>{fresh.fund}</b>.</div>
            <div className="flex gap-1 items-center"><code className="font-mono text-text-primary break-all">{fresh.key}</code>
              <button type="button" aria-label="Copy key" onClick={() => void navigator.clipboard?.writeText(fresh.key)} className="text-text-tertiary hover:text-bloomberg"><Copy className="w-3 h-3" /></button></div>
            <button type="button" onClick={() => setFresh(null)} className="text-2xs text-text-tertiary mt-1">I&apos;ve copied it</button>
          </div>}
          <ErrorBox msg={err} />
          {keys && (keys.length ? <table className="w-full text-xs"><thead className="text-2xs text-text-tertiary"><tr><th className="text-left font-normal">Name</th><th className="text-left font-normal">Fund</th>
            <th className="text-left font-normal">Key</th><th className="text-left font-normal">Created</th><th className="text-left font-normal">Last used</th><th /></tr></thead>
            <tbody>{keys.map((k) => <tr key={k.id} className={`border-t border-border/50 ${k.revoked_at ? 'opacity-50' : ''}`}>
              <td className="py-1">{k.name}</td><td>{k.fund}</td><td className="font-mono">{k.shown}</td><td>{k.created_at.slice(0, 10)}</td>
              <td>{k.revoked_at ? `revoked ${k.revoked_at.slice(0, 10)}` : k.last_used_at ? k.last_used_at.slice(0, 16).replace('T', ' ') : 'never'}</td>
              <td className="text-right">{!k.revoked_at && <button type="button" aria-label={`Revoke ${k.name}`} onClick={() => void revoke(k)} className="text-text-tertiary hover:text-down"><Trash2 className="w-3 h-3" /></button>}</td>
            </tr>)}</tbody></table> : <div className="text-2xs text-text-tertiary">No keys yet.</div>)}
        </div>
      </Panel>
      <Panel title="Set up Excel (once)">
        <ol className="list-decimal pl-4 space-y-2 text-xs">
          {STEPS.map(([t, cmd]) => <li key={t}><div className="text-text-primary">{t}</div><code className="block font-mono text-2xs bg-surface-2 border border-border px-2 py-1 mt-0.5 break-all">{cmd}</code></li>)}
          <li><div className="text-text-primary">Restart Excel, then Home › Macro Terminal › Connect, and paste your key.</div></li>
        </ol>
        <div className="text-2xs text-text-tertiary mt-2">Functions: <code>=MT.PRICE(&quot;AAPL&quot;)</code>, <code>=MT.FIELD(&quot;AAPL,MSFT&quot;,&quot;price,pe&quot;)</code>,
          <code> =MT.HISTORY(&quot;AAPL&quot;,&quot;2025-01-01&quot;)</code>, <code>=MT.SERIES(&quot;CPIAUCSL&quot;)</code>, <code>=MT.POSITIONS()</code>, <code>=MT.PNL()</code>, <code>=MT.RISK()</code>, <code>=MT.BASKET(3)</code>. Full guide: excel-addin/README.md.</div>
      </Panel>
    </div>
  );
}
