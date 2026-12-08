// Comparison point for the What-changed view: 'previous', 'snapshot:<id>', or a relative time as ISO.
export function comparePoint(choice: string, now = Date.now()): string {
  if (choice === '24h') return new Date(now - 864e5).toISOString();
  if (choice === '7d') return new Date(now - 7 * 864e5).toISOString();
  return choice;            // 'previous' or 'snapshot:<id>'
}
