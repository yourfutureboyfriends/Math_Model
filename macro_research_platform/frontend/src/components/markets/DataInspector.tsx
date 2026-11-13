import type { SourceMeta } from './dataEvidence';
export function DataInspector({ datasets }: { datasets: SourceMeta[] }) {
  return <details className="w-full border border-border rounded-lg p-2" aria-label="Inspect dataset definitions">
    <summary className="cursor-pointer text-text-secondary">Inspect values & definitions</summary>
    <p className="my-2">Definitions follow the provider response. Missing units, accounting bases or formulas remain unknown; a recent retrieval does not establish fresh observations.</p>
    {datasets.map((dataset, index) => <details key={index} className="border-t border-border-subtle py-2">
      <summary className="cursor-pointer">{dataset.source} · {dataset.asOf ?? 'Observation date unknown'}</summary>
      {dataset.inspection && <><dl className="grid grid-cols-2 md:grid-cols-4 gap-2 my-2">
        {Object.entries({Currency: dataset.inspection.currency, Units: dataset.inspection.units,
          Published: dataset.inspection.publishedAt, Transformation: dataset.inspection.transformation,
          'Accounting basis': dataset.inspection.accountingBasis, 'Value type': dataset.inspection.valueType}).map(([key, value]) =>
          <div key={key}><dt className="text-text-tertiary">{key}</dt><dd>{value}</dd></div>)}
      </dl><p className="text-amber">{dataset.inspection.flags.join(' · ')}</p>
      <div className="overflow-x-auto max-h-72"><table className="workspace-data-table w-full text-left">
        <thead><tr><th>Field</th><th>Value</th><th>Definition</th><th>Units / currency</th></tr></thead>
        <tbody>{dataset.inspection.fields.map(field => <tr key={field.path}><td>{field.path}</td><td className="font-mono">{String(field.value)}</td><td>{field.definition}</td><td>{field.units} · {field.currency}</td></tr>)}</tbody>
      </table></div><p>Up to 100 numeric fields, four levels deep. Dataset-level units and currency may not apply to every field; inspect the original response where field definitions are missing.</p></>}
    </details>)}
  </details>;
}
