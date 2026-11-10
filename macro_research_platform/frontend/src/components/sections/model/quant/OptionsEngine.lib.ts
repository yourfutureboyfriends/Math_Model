/** The raw JSON text of a top-level key, byte for byte. A configuration id is the SHA-256 of its canonical JSON, and
 *  JSON.parse → JSON.stringify rewrites 1.0 as 1, so an export must reach the server exactly as the server wrote it. */

export function rawField(text: string, key: string): string | null {
  const at = text.indexOf(`"${key}":`);
  if (at < 0) return null;
  let i = at + key.length + 3;
  while (/\s/.test(text[i] ?? '')) i++;
  const open = text[i];
  if (open !== '{' && open !== '[') return null;
  let depth = 0, inStr = false;
  for (let j = i; j < text.length; j++) {
    const ch = text[j];
    if (inStr) { if (ch === '\\') j++; else if (ch === '"') inStr = false; continue; }
    if (ch === '"') inStr = true;
    else if (ch === '{' || ch === '[') depth++;
    else if ((ch === '}' || ch === ']') && --depth === 0) return text.slice(i, j + 1);
  }
  return null;
}
