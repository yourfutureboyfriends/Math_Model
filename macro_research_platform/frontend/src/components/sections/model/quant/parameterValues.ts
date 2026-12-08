/** Comma-separated categories or a numeric start..end:step sweep for a LEAN job. */
export function parameterValues(input: string): (number | string)[] {
  if (!input.trim()) return [];
  if (!input.includes('..')) {
    const values = input.split(',').map(s => s.trim()).filter(Boolean)
      .map(s => Number.isFinite(Number(s)) ? Number(s) : s);
    const distinct = [...new Set(values)];
    if (distinct.length > 20) throw new Error('Each parameter supports up to 20 values.');
    return distinct;
  }
  const match = /^\s*(-?\d+(?:\.\d+)?)\s*\.\.\s*(-?\d+(?:\.\d+)?)\s*:\s*(-?\d+(?:\.\d+)?)\s*$/.exec(input);
  if (!match) throw new Error('Use start..end:step, for example 5..15:5.');
  const [start, end, step] = match.slice(1).map(Number);
  const intervals = (end - start) / step;
  if (!step || !Number.isFinite(intervals) || intervals < 0)
    throw new Error('Choose a nonzero step directed toward the end value.');
  const count = Math.floor(intervals + 1e-10) + 1;
  if (count > 20) throw new Error('Each parameter supports up to 20 values.');
  return Array.from({length:count}, (_,i) => Number((start + i * step).toPrecision(15)));
}
