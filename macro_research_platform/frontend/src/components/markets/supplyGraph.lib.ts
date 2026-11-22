import type {Network, RecordRow} from './IssuerDisclosures';

export interface Edge {
  key: string; name: string; target: string; upstream: boolean; records: RecordRow[];
}

export type MapData = Pick<Network, 'company' | 'rows' | 'memberships'>;

export function connections(data: MapData, group = false): Edge[] {
  const edges = new Map<string, Edge>();
  const members = new Set([data.company, ...(group ? data.memberships ?? [] : []).map(m=>m.member)]);
  for (const row of data.rows) {
    const upstream = !!row.buyer && members.has(row.buyer);
    if (!upstream && (!row.supplier || !members.has(row.supplier))) continue;
    const name = upstream ? row.supplier : row.buyer;
    if (!name || members.has(name)) continue;
    const target = (upstream ? row.supplier_id : row.buyer_id) || name;
    const key = JSON.stringify([upstream,target]);
    const edge = edges.get(key) ?? {key,name,target,upstream,records:[]};
    edge.records.push(row);
    edges.set(key,edge);
  }
  return [...edges.values()].sort((a,b)=>a.name.localeCompare(b.name));
}
