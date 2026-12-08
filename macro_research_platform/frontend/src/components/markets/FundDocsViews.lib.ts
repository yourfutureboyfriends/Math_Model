// Shapes of /api/v1/fund-docs (api/fund_docs.py) and small formatters for FundDocsViews.tsx.

export interface FundDoc { id: number; name: string; kind: string; bytes: number; pages: number | null; words: number; uploaded_by: string;
  uploaded_at: string; note: string; empty_pages: number; passages: number }
export interface DocsResponse { documents: FundDoc[]; max_mb: number; types: string[] }
export interface DocHit { document: string; doc_id: number; page: number | null; uploaded_by: string; uploaded: string; text: string }

export function sizeText(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${Math.round((bytes / (1024 * 1024)) * 10) / 10} MB`;
}

/** Why a picked file can't be uploaded, before sending it (the server checks again). */
export function fileProblem(f: { name: string; size: number }, types: string[], maxMb: number): string | null {
  const ext = f.name.includes('.') ? `.${f.name.split('.').pop()!.toLowerCase()}` : '';
  if (!types.includes(ext)) return `Upload ${types.join(', ')} files — not ${ext || 'this kind of file'}.`;
  if (f.size > maxMb * 1024 * 1024) return `Files are limited to ${maxMb} MB.`;
  if (!f.size) return 'The file is empty.';
  return null;
}
